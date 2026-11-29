"""GPU05 core-song ablation with recurring melodic-phrase bonuses."""

from __future__ import annotations

import argparse
import bisect
import copy
import csv
import json
import os
import sys
import traceback
from collections import Counter, defaultdict
from pathlib import Path

import pretty_midi

SOURCE = Path('/work/drum_sync_priority_20261125/transcription')
OUT = Path('/work/core_melody_motif_20261126')
MANIFEST = Path('/experiment/core_manifest.tsv')
sys.path.insert(0, '/experiment')
import piano_other_duration_priority_20261125 as base
import bar_base
import melody_motifs

BEFORE_AFTER_BARS = 2
RHYTHM_BONUS = 0.35
LABEL = {0: 'piano_merged', 16: 'organ', 50: 'synth_strings',
         80: 'synth_lead', 88: 'synth_pad', 61: 'brass_section'}
CHORD_SHAPES = (
    (0, 4, 7), (0, 3, 7), (0, 3, 6), (0, 4, 8),
    (0, 2, 7), (0, 5, 7), (0, 4, 7, 10), (0, 4, 7, 11),
    (0, 3, 7, 10), (0, 3, 7, 11), (0, 3, 6, 10), (0, 3, 6, 9),
)
CHORDS = tuple({(root + interval) % 12 for interval in shape}
               for shape in CHORD_SHAPES for root in range(12))


def piano_group(pm: pretty_midi.PrettyMIDI) -> pretty_midi.PrettyMIDI:
    grouped = copy.deepcopy(pm)
    piano_notes = []
    others = []
    for inst in grouped.instruments:
        if inst.is_drum:
            raise ValueError('Unexpected drum track in seven-label input')
        if inst.program in (0, 2):
            piano_notes.extend(inst.notes)
        elif inst.program in LABEL:
            others.append(inst)
        else:
            raise ValueError(f'Unexpected program {inst.program}')
    piano = pretty_midi.Instrument(program=0, name='piano_merged')
    piano.notes = piano_notes
    grouped.instruments = [piano] + others
    return grouped


def boundaries(pm: pretty_midi.PrettyMIDI) -> list[float]:
    end = pm.get_end_time()
    downbeats = [float(t) for t in pm.get_downbeats() if 0 < t < end]
    return [0.0] + sorted(set(downbeats)) + [max(end + 1e-6, 1e-6)]


def isolated_short_bursts(pm: pretty_midi.PrettyMIDI, beat: float) -> dict:
    """Drop one-onset <=1-beat islands unsupported within +/-2 bars or elsewhere."""
    bounds = boundaries(pm)
    removed = Counter()
    removed_onsets = Counter()
    for inst in pm.instruments:
        if not inst.notes:
            continue
        by_tick = defaultdict(list)
        for note in inst.notes:
            by_tick[pm.time_to_tick(note.start)].append(note)
        signatures = defaultdict(set)
        bar_by_tick = {}
        for tick, notes in by_tick.items():
            start = min(note.start for note in notes)
            bar = min(len(bounds) - 2, max(0, bisect.bisect_right(bounds, start) - 1))
            bar_by_tick[tick] = bar
            slot = round((start - bounds[bar]) / beat * 12)
            signature = (tuple(sorted({n.pitch for n in notes})), slot)
            signatures[signature].add(bar)
        kept = []
        for tick, notes in by_tick.items():
            bar = bar_by_tick[tick]
            first, last = max(0, bar - BEFORE_AFTER_BARS), min(len(bounds) - 1, bar + BEFORE_AFTER_BARS + 1)
            local_onsets = sum(bounds[first] <= group[0].start < bounds[last]
                               for group in by_tick.values())
            sounding_beats = base.union_seconds(notes) / beat
            slot = round((notes[0].start - bounds[bar]) / beat * 12)
            signature = (tuple(sorted({n.pitch for n in notes})), slot)
            repeated_elsewhere = len(signatures[signature]) > 1
            if local_onsets == 1 and sounding_beats <= 1.0 + 1e-6 and not repeated_elsewhere:
                removed[LABEL[inst.program]] += len(notes)
                removed_onsets[LABEL[inst.program]] += 1
            else:
                kept.extend(notes)
        inst.notes = kept
    return {'notes_removed_by_label': dict(removed),
            'onsets_removed_by_label': dict(removed_onsets)}


def rhythm(entries: list[tuple[base.Tagged, bool]], pm: pretty_midi.PrettyMIDI) -> set[tuple[int, int]]:
    return {(pm.time_to_tick(item.note.start), pm.time_to_tick(item.note.end))
            for item, _ in entries}


def main_selection(bounds: list[float], bars: dict, coverage: dict) -> tuple[list[base.Tagged], dict]:
    selected = []
    chosen = {}
    for bar, by_program in sorted(bars.items()):
        ranking = []
        for program, entries in by_program.items():
            onsets = [item for item, starts_here in entries if starts_here]
            repetition = sum(item.repeated for item in onsets) / max(len(onsets), 1)
            score = coverage[program] + RHYTHM_BONUS * repetition
            ranking.append((round(score, 9), -program, program))
        winner = max(ranking)[-1]
        chosen[str(bar + 1)] = LABEL[winner]
        selected.extend(copy.deepcopy(item) for item, _ in by_program[winner])
    return selected, chosen


def valid_timeline(existing: list[pretty_midi.Note], proposed: list[pretty_midi.Note]) -> bool:
    first = min(n.start for n in proposed)
    last = max(n.end for n in proposed)
    relevant = [n for n in existing + proposed if n.start < last and n.end > first]
    times = sorted({first} | {t for n in relevant for t in (n.start, n.end) if first <= t < last})
    for time in times:
        active = [n.pitch for n in relevant if n.start <= time + 1e-9 < n.end - 1e-9]
        if not base.feasible(active):
            return False
    return True


def harmony_ok(existing: list[base.Tagged], additions: list[base.Tagged]) -> bool:
    combined = existing + additions
    for time in {item.note.start for item in additions}:
        sounding = [item for item in combined
                    if item.note.start <= time + 1e-9 < item.note.end - 1e-9]
        piano_pcs = {item.note.pitch % 12 for item in sounding if item.program == 0}
        if not piano_pcs:
            continue
        full_pcs = {item.note.pitch % 12 for item in sounding}
        if not any(full_pcs <= chord for chord in CHORDS):
            return False
    return True


def partner_ranking(bar: int, main_program: int, bars: dict, coverage: dict,
                    pm: pretty_midi.PrettyMIDI) -> list[int]:
    main_pattern = rhythm(bars[bar][main_program], pm)
    if not main_pattern:
        return []
    ranked = []
    for program, entries in bars[bar].items():
        if program == main_program:
            continue
        candidate_pattern = rhythm(entries, pm)
        if not candidate_pattern or not candidate_pattern <= main_pattern:
            continue
        onsets = [item for item, starts_here in entries if starts_here]
        repetition = sum(item.repeated for item in onsets) / max(len(onsets), 1)
        score = coverage[program] + RHYTHM_BONUS * repetition
        ranked.append((round(score, 9), -program, program))
    return [entry[-1] for entry in sorted(ranked, reverse=True)]


def merge_partner(existing: list[base.Tagged], candidate: list[base.Tagged],
                  use_harmony: bool) -> tuple[list[base.Tagged] | None, str]:
    proposed = []
    for item in candidate:
        note = item.note
        if any(old.note.pitch == note.pitch and old.note.start < note.end - 1e-9
               and note.start < old.note.end - 1e-9 for old in existing):
            continue  # The main part already supplies this pitch.
        proposed.append(item)
    if not proposed:
        return None, 'all_notes_duplicate'
    if use_harmony and not harmony_ok(existing, proposed):
        return None, 'piano_harmony'
    if not valid_timeline([item.note for item in existing], [item.note for item in proposed]):
        return None, 'two_hands'
    return proposed, 'accepted'


def with_partners(main: list[base.Tagged], main_by_bar: dict, bounds: list[float],
                  bars: dict, coverage: dict, pm: pretty_midi.PrettyMIDI,
                  candidate_limit: int, addition_limit: int, use_harmony: bool) -> tuple[list[base.Tagged], dict]:
    kept = copy.deepcopy(main)
    report = {'partners_by_bar': {}, 'rejected': Counter(), 'added_by_label': Counter(),
              'candidate_limit': candidate_limit, 'addition_limit': addition_limit}
    program_by_label = {v: k for k, v in LABEL.items()}
    for bar in sorted(bars):
        main_program = program_by_label[main_by_bar[str(bar + 1)]]
        ranked = partner_ranking(bar, main_program, bars, coverage, pm)[:candidate_limit]
        added = []
        for program in ranked:
            if len(added) >= addition_limit:
                break
            candidate = [copy.deepcopy(item) for item, _ in bars[bar][program]]
            proposed, reason = merge_partner(kept, candidate, use_harmony)
            if proposed is None:
                report['rejected'][reason] += 1
                continue
            kept.extend(proposed)
            added.append(LABEL[program])
            report['added_by_label'][LABEL[program]] += len(proposed)
        report['partners_by_bar'][str(bar + 1)] = added
    report['rejected'] = dict(report['rejected'])
    report['added_by_label'] = dict(report['added_by_label'])
    return kept, report


def write_midi(template: pretty_midi.PrettyMIDI, notes: list[base.Tagged], output: Path) -> dict:
    result = copy.deepcopy(template)
    track = pretty_midi.Instrument(program=0, name='One main group with optional exact-rhythm harmony')
    track.notes = sorted((copy.deepcopy(item.note) for item in notes), key=lambda n: (n.start, n.pitch))
    result.instruments = [track]
    output.parent.mkdir(parents=True, exist_ok=True)
    temp = output.with_suffix('.tmp.mid')
    result.write(str(temp))
    reread = pretty_midi.PrettyMIDI(str(temp))
    if notes:
        if len(reread.instruments) != 1 or reread.instruments[0].program != 0:
            raise ValueError('Expected one GM0 track')
        audit = base.audit(reread.instruments[0])
    elif reread.instruments:
        raise ValueError('Unexpected track in empty MIDI')
    else:
        audit = {'notes_out': 0, 'max_simultaneous_notes': 0}
    os.replace(temp, output)
    return {**audit, 'sha256': base.sha256(output), 'output': str(output)}


def process(index: int, folder: str, song: str, title: str) -> dict:
    source = SOURCE / folder / song
    target = OUT / folder / song
    record = {'index': index, 'folder': folder, 'song': song, 'title': title, 'status': 'started'}
    try:
        source_status = json.loads((source / 'status.json').read_text(encoding='utf-8'))
        if source_status.get('status') != 'complete':
            raise ValueError('Incomplete source transcription')
        raw_path, aligned_path = source / 'raw.mid', source / 'aligned.mid'
        raw, aligned = piano_group(pretty_midi.PrettyMIDI(str(raw_path))), piano_group(pretty_midi.PrettyMIDI(str(aligned_path)))
        coverage, coverage_stats = base.raw_coverage(raw, float(source_status['duration_sec']))
        beat = 60.0 / float(aligned.get_tempo_changes()[1][0])
        isolation = isolated_short_bursts(aligned, beat)
        cleaned, cleaning = bar_base.clean_by_program(aligned, coverage)
        cleaning.pop('repeated_by_label', None)  # The old same-pitch marker is replaced below.
        record.update(raw_sha256=base.sha256(raw_path), aligned_sha256=base.sha256(aligned_path),
                      source_status_sha256=base.sha256(source / 'status.json'),
                      coverage=coverage_stats, isolated_filter=isolation,
                      per_group_cleaning=cleaning, modes={})
        for mode in ('exact_pitch', 'transposed'):
            motif_stats = melody_motifs.mark_motifs(cleaned, aligned, beat, mode)
            bounds, bars = bar_base.segment_bars(aligned, cleaned)
            selected, main_by_bar = main_selection(bounds, bars, coverage)
            baseline, reduction = base.reduce_notes(selected)
            mode_record = {'motifs': motif_stats, 'main_by_bar': main_by_bar,
                           'baseline_reduction': reduction, 'variants': {}}
            mode_target = target / mode
            mode_record['variants']['baseline'] = write_midi(
                aligned, baseline, mode_target / 'baseline_one_group.mid')
            for name, candidate_limit, addition_limit, harmony in (
                ('exact_rhythm_top1', 1, 1, False),
                ('harmony_top2_max2', 2, 1, True),
                ('harmony_top2_max3', 2, 2, True),
            ):
                notes, stats = with_partners(baseline, main_by_bar, bounds, bars, coverage, aligned,
                                             candidate_limit, addition_limit, harmony)
                mode_record['variants'][name] = {
                    **stats, **write_midi(aligned, notes, mode_target / f'{name}.mid')}
            record['modes'][mode] = mode_record
        record['status'] = 'complete'
    except Exception as exc:
        record['status'] = 'error'
        record['error'] = f'{type(exc).__name__}: {exc}'
        record['traceback'] = traceback.format_exc()
    base.atomic_json(target / 'status.json', record)
    return record


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--start', type=int, required=True)
    parser.add_argument('--end', type=int, required=True)
    args = parser.parse_args()
    with MANIFEST.open(encoding='utf-8-sig', newline='') as stream:
        manifest = list(csv.reader(stream, delimiter='\t'))
    if not manifest or not (1 <= args.start <= args.end <= len(manifest)):
        raise ValueError('Expected a nonempty manifest and valid range')
    failed = 0
    for index in range(args.start, args.end + 1):
        folder, song, title = manifest[index - 1]
        status = OUT / folder / song / 'status.json'
        if status.is_file() and json.loads(status.read_text(encoding='utf-8')).get('status') == 'complete':
            print(f'{index}: already complete', flush=True)
            continue
        result = process(index, folder, song, title)
        failed += result['status'] != 'complete'
        print(f"{index} {folder}/{song}: {result['status']}", flush=True)
    if failed:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
