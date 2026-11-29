"""GPU05 core-song MIDI experiments: onset/harmony additions and cross-label repair."""

from __future__ import annotations

import argparse
import bisect
import copy
import csv
import json
import math
import traceback
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

import pretty_midi

import core_base as core
import melody_motifs
import riff_base as riff

base = core.base
bar_base = core.bar_base
SOURCE = Path('/work/drum_sync_priority_20261125/transcription')
R_SOURCE = Path('/work/core_riff_continuity_20261126')
OUT = Path('/work/core_onset_harmony_20261127')
MANIFEST = Path('/experiment/core_manifest.tsv')
VARIANTS = ('same_onset_harmony', 'harmony_only', 'cross_label_then_R')
CHORDS = tuple(sorted({frozenset(chord) for chord in core.CHORDS},
                      key=lambda chord: (len(chord), tuple(sorted(chord)))))
REMAP_MAX_COVERAGE = 0.20
REMAP_MAX_RATIO = 0.40
REMAP_MIN_HARMONY = 0.60


@dataclass
class PriorityNote:
    note: pretty_midi.Note
    program: int
    rank: int
    main: bool
    active: bool = False

    @property
    def score(self) -> float:
        if self.main:
            return 1e12 + 0.01 * self.note.velocity + 0.005 * self.active
        # A higher ranked instrument outweighs all lower ranked candidates.
        return 20.0 ** (5 - min(self.rank, 5)) + 0.01 * self.note.velocity + 0.005 * self.active


def bar_number(bounds: list[float], time: float) -> int:
    return max(0, min(len(bounds) - 2, bisect.bisect_right(bounds, time) - 1))


def note_events(notes: list, midi: pretty_midi.PrettyMIDI) -> set:
    return {(item.note.pitch, midi.time_to_tick(item.note.start),
             midi.time_to_tick(item.note.end), item.note.velocity) for item in notes}


def reference_events(midi: pretty_midi.PrettyMIDI) -> set:
    return {(note.pitch, midi.time_to_tick(note.start), midi.time_to_tick(note.end), note.velocity)
            for inst in midi.instruments for note in inst.notes}


def load_r_parts(folder: str, song: str) -> dict:
    source = SOURCE / folder / song
    source_status = json.loads((source / 'status.json').read_text(encoding='utf-8'))
    if source_status.get('status') != 'complete':
        raise ValueError('Incomplete aligned transcription')
    raw = core.piano_group(pretty_midi.PrettyMIDI(str(source / 'raw.mid')))
    aligned = core.piano_group(pretty_midi.PrettyMIDI(str(source / 'aligned.mid')))
    coverage, coverage_stats = base.raw_coverage(raw, float(source_status['duration_sec']))
    beat = 60.0 / float(aligned.get_tempo_changes()[1][0])
    isolated = core.isolated_short_bursts(aligned, beat)
    premerged = riff.premerged_notes(aligned, coverage)
    cleaned, cleaning = bar_base.clean_by_program(aligned, coverage)
    bounds, old_bars = bar_base.segment_bars(aligned, cleaned)
    r_status_path = R_SOURCE / folder / song / 'status.json'
    r_status = json.loads(r_status_path.read_text(encoding='utf-8'))
    if r_status.get('status') != 'complete':
        raise ValueError('Incomplete R reference')
    inverse = {label: program for program, label in core.LABEL.items()}
    choice = {int(number) - 1: inverse[label]
              for number, label in r_status['variants']['R']['main_by_bar'].items()}
    gate = {int(number) - 1: {inverse[label] for label in labels}
            for number, labels in r_status['riff_candidates_by_bar'].items()}
    if set(choice) != set(old_bars):
        raise ValueError('R main bars differ from aligned input bars')
    exact_cleaned = copy.deepcopy(cleaned)
    melody_motifs.mark_motifs(exact_cleaned, aligned, beat, 'exact_pitch')
    _, exact_bars = bar_base.segment_bars(aligned, exact_cleaned)
    exact_premerged = copy.deepcopy(premerged)
    melody_motifs.mark_motifs(exact_premerged, aligned, beat, 'exact_pitch')
    _, pre_bars = bar_base.segment_bars(aligned, exact_premerged)
    mixed_bars = {bar: (exact_bars[bar] if bar in gate else old_bars[bar])
                  for bar in old_bars}
    selected = riff.select_notes(choice, mixed_bars, pre_bars, gate)
    main_notes, reduction = base.reduce_notes(selected)
    labels = {str(bar + 1): core.LABEL[program] for bar, program in choice.items()}
    reconstructed, _ = core.with_partners(main_notes, labels, bounds, mixed_bars,
                                           coverage, aligned, 1, 1, False)
    reference_path = R_SOURCE / folder / song / 'R.mid'
    reference = pretty_midi.PrettyMIDI(str(reference_path))
    if base.sha256(reference_path) != r_status['variants']['R']['sha256']:
        raise ValueError('R reference hash mismatch')
    if note_events(reconstructed, aligned) != reference_events(reference):
        raise ValueError('Reconstructed R notes differ from saved reference')
    features = riff.collect_features(aligned, premerged, bounds, beat, 'exact_pitch')['features']
    local_scores = riff.local_scores(old_bars, coverage, features, True)
    global_scores = riff.baseline_scores(old_bars, coverage)
    priority_scores = {bar: (local_scores[bar] if bar in gate else global_scores[bar])
                       for bar in old_bars}
    return dict(source=source, source_status=source_status, raw=raw, aligned=aligned,
                coverage=coverage, coverage_stats=coverage_stats, beat=beat,
                isolated=isolated, cleaning=cleaning, bounds=bounds, old_bars=old_bars,
                mixed_bars=mixed_bars, main_notes=main_notes, main_reduction=reduction,
                choice=choice, gate=gate, priority_scores=priority_scores,
                r_status_path=r_status_path, reference_path=reference_path,
                reference=reference)


def infer_chords(main_notes: list, bounds: list[float], beat: float) -> tuple[dict, dict]:
    """Rank triad/seventh templates by main-note sounding time in each bar."""
    chords = {}
    evidence = {}
    for bar in range(len(bounds) - 1):
        weights = Counter()
        for item in main_notes:
            note = item.note
            left, right = max(bounds[bar], note.start), min(bounds[bar + 1], note.end)
            if right > left:
                weights[note.pitch % 12] += min((right - left) / beat, 2.0)
        if len(weights) < 2:
            for neighbor in (bar - 1, bar + 1):
                if not 0 <= neighbor < len(bounds) - 1:
                    continue
                for item in main_notes:
                    note = item.note
                    left, right = max(bounds[neighbor], note.start), min(bounds[neighbor + 1], note.end)
                    if right > left:
                        weights[note.pitch % 12] += 0.4 * min((right - left) / beat, 2.0)
        if not weights:
            chords[bar] = ()
            evidence[bar] = {'pitch_classes': [], 'chords': []}
            continue
        ranked = []
        for chord in CHORDS:
            inside = sum(weight for pc, weight in weights.items() if pc in chord)
            outside = sum(weight for pc, weight in weights.items() if pc not in chord)
            value = inside - 0.8 * outside - 0.05 * (len(chord) - 3)
            ranked.append((value, chord))
        ranked.sort(key=lambda item: (-item[0], len(item[1]), tuple(sorted(item[1]))))
        best = ranked[0][0]
        plausible = tuple(chord for value, chord in ranked if value >= best - 0.10)[:3]
        chords[bar] = plausible
        evidence[bar] = {'pitch_classes': sorted(weights),
                         'chords': [sorted(chord) for chord in plausible],
                         'score': round(best, 4)}
    return chords, evidence


def harmony_ok(candidate: pretty_midi.Note, main: list, accepted: list,
               chords: dict, bounds: list[float]) -> bool:
    """All sounding notes must fit one inferred chord throughout candidate duration."""
    relevant = [item.note for item in main + accepted
                if item.note.start < candidate.end and item.note.end > candidate.start]
    relevant.append(candidate)
    times = {candidate.start}
    for note in relevant:
        if candidate.start < note.start < candidate.end:
            times.add(note.start)
        if candidate.start < note.end < candidate.end:
            times.add(note.end)
    for boundary in bounds:
        if candidate.start < boundary < candidate.end:
            times.add(boundary)
    for time in sorted(times):
        if not candidate.start <= time < candidate.end:
            continue
        pcs = {note.pitch % 12 for note in relevant
               if note.start <= time + 1e-9 < note.end - 1e-9}
        if not pcs:
            continue
        bar = bar_number(bounds, time)
        if not any(pcs <= chord for chord in chords.get(bar, ())):
            return False
    return True


def priority_rankings(parts: dict) -> dict[int, dict[int, int]]:
    return {bar: {program: rank for rank, program in enumerate(
                sorted(scores, key=lambda p: (-scores[p], p)))}
            for bar, scores in parts['priority_scores'].items()}


def run_addition(parts: dict, require_same_onset: bool) -> tuple[list, dict]:
    aligned, bounds = parts['aligned'], parts['bounds']
    main = [PriorityNote(copy.deepcopy(item.note), item.program, 0, True)
            for item in parts['main_notes']]
    main_ticks = {aligned.time_to_tick(item.note.start) for item in main}
    chords, chord_evidence = infer_chords(main, bounds, parts['beat'])
    ranks = priority_rankings(parts)
    candidates = []
    for bar, by_program in parts['mixed_bars'].items():
        for program, entries in by_program.items():
            if program == parts['choice'][bar]:
                continue
            for item, begins in entries:
                if not begins:
                    continue
                note = copy.deepcopy(item.note)
                tick = aligned.time_to_tick(note.start)
                if require_same_onset and tick not in main_ticks:
                    continue
                candidates.append((tick, ranks[bar][program], -note.velocity, program, note))
    candidates.sort(key=lambda item: (item[0], item[1], item[2], item[3], item[4].pitch))
    accepted = []
    rejected = Counter()
    accepted_by_label = Counter()
    for tick, rank, _, program, note in candidates:
        if any(old.note.pitch == note.pitch and old.note.start < note.end - 1e-9
               and note.start < old.note.end - 1e-9 for old in main + accepted):
            rejected['duplicate_pitch'] += 1
            continue
        if not harmony_ok(note, main, accepted, chords, bounds):
            rejected['harmony'] += 1
            continue
        item = PriorityNote(note, program, rank, False)
        accepted.append(item)
        accepted_by_label[core.LABEL[program]] += 1
    reduced, reduction = base.reduce_notes(main + accepted)
    kept_by_label = Counter(core.LABEL[item.program] for item in reduced if not item.main)
    stats = {'candidate_notes': len(candidates), 'accepted_notes': len(accepted),
             'rejected': dict(rejected), 'accepted_by_label': dict(accepted_by_label),
             'kept_by_label': dict(kept_by_label), 'main_notes_before': len(main),
             'main_notes_after': sum(item.main for item in reduced),
             'reduction': reduction,
             'chord_evidence_by_bar': {str(bar + 1): value
                                       for bar, value in chord_evidence.items()}}
    return reduced, stats


def phrase_signatures(notes: list, aligned: pretty_midi.PrettyMIDI,
                      beat: float) -> dict[tuple, set[int]]:
    by_tick = defaultdict(list)
    for note in notes:
        by_tick[aligned.time_to_tick(note.start)].append(note)
    signatures = defaultdict(set)
    for voice in ('upper', 'lower'):
        line = [(tick, max(group, key=lambda n: n.pitch) if voice == 'upper'
                 else min(group, key=lambda n: n.pitch))
                for tick, group in sorted(by_tick.items())]
        for i in range(len(line) - 4):
            phrase = line[i:i + 5]
            pitches = tuple(note.pitch for _, note in phrase)
            gaps = tuple(round((phrase[j + 1][1].start - phrase[j][1].start)
                               / beat * 12) for j in range(4))
            if (len(set(pitches)) < 2 or min(gaps) <= 0 or max(gaps) > 24
                    or sum(gaps) < 12):
                continue
            signatures[(pitches, gaps)].add(phrase[0][0])
    return signatures


def find_relabels(parts: dict) -> tuple[dict[int, int], list[dict]]:
    aligned, coverage, beat = parts['aligned'], parts['coverage'], parts['beat']
    by_program = defaultdict(list)
    for inst in aligned.instruments:
        by_program[inst.program].extend(inst.notes)
    signatures = {p: phrase_signatures(notes, aligned, beat)
                  for p, notes in by_program.items() if notes}
    chords, _ = infer_chords(parts['main_notes'], parts['bounds'], beat)
    mapping = {}
    evidence = []
    for low, notes in sorted(by_program.items()):
        if (not notes or coverage[low] > REMAP_MAX_COVERAGE
                or len({note.pitch for note in notes}) < 3):
            continue
        possible = []
        for high, high_notes in by_program.items():
            if (high == low or not high_notes or coverage[high] < 0.20
                    or coverage[low] > REMAP_MAX_RATIO * coverage[high]):
                continue
            shared = 0
            for signature, low_starts in signatures.get(low, {}).items():
                for high_start in signatures.get(high, {}).get(signature, ()):
                    if any(abs(low_start - high_start) >= 4 * aligned.resolution
                           for low_start in low_starts):
                        shared += 1
                        break
            if not shared:
                continue
            evaluable = compatible = 0
            for note in notes:
                bar = bar_number(parts['bounds'], note.start)
                if chords.get(bar):
                    evaluable += 1
                    compatible += any(note.pitch % 12 in chord for chord in chords[bar])
            fraction = compatible / max(evaluable, 1)
            if evaluable < max(5, math.ceil(0.20 * len(notes))) or fraction < REMAP_MIN_HARMONY:
                continue
            possible.append((shared, fraction, coverage[high], high, evaluable))
        if possible:
            shared, fraction, _, high, evaluable = max(possible)
            mapping[low] = high
            evidence.append({'from': core.LABEL[low], 'to': core.LABEL[high],
                             'shared_five_note_phrases': shared,
                             'harmonic_compatible_fraction': round(fraction, 4),
                             'harmonic_evaluable_notes': evaluable,
                             'source_notes': len(notes)})
    return mapping, evidence


def run_relabel_then_r(parts: dict) -> tuple[list, dict]:
    mapping, evidence = find_relabels(parts)
    if not mapping:
        reference = [PriorityNote(copy.deepcopy(note), 0, 0, True)
                     for inst in parts['reference'].instruments for note in inst.notes]
        return reference, {'relabels': [], 'same_as_R': True}
    raw, aligned = copy.deepcopy(parts['raw']), copy.deepcopy(parts['aligned'])
    for pm in (raw, aligned):
        for inst in pm.instruments:
            if inst.program in mapping:
                inst.program = mapping[inst.program]
    coverage, coverage_stats = base.raw_coverage(raw, float(parts['source_status']['duration_sec']))
    premerged = riff.premerged_notes(aligned, coverage)
    cleaned, cleaning = bar_base.clean_by_program(aligned, coverage)
    bounds, old_bars = bar_base.segment_bars(aligned, cleaned)
    _, baseline_labels = core.main_selection(bounds, old_bars, coverage)
    inverse = {label: program for program, label in core.LABEL.items()}
    baseline_choice = {int(number) - 1: inverse[label]
                       for number, label in baseline_labels.items()}
    features_trans = riff.collect_features(aligned, premerged, bounds,
                                            parts['beat'], 'transposed')['features']
    features_exact = riff.collect_features(aligned, premerged, bounds,
                                            parts['beat'], 'exact_pitch')['features']
    gate = riff.riff_candidates(features_trans, baseline_choice, old_bars)
    old_scores = riff.baseline_scores(old_bars, coverage)
    allowed = {bar: set(programs) for bar, programs in old_bars.items()}
    continuity = riff.select_sequence(old_scores, allowed, *riff.CHOSEN)
    gated_allowed = {bar: {continuity[bar]} | gate.get(bar, set()) for bar in old_bars}
    local_scores = riff.local_scores(old_bars, coverage, features_exact, True)
    choice = riff.select_sequence(local_scores, gated_allowed, *riff.CHOSEN)
    exact_cleaned = copy.deepcopy(cleaned)
    melody_motifs.mark_motifs(exact_cleaned, aligned, parts['beat'], 'exact_pitch')
    _, exact_bars = bar_base.segment_bars(aligned, exact_cleaned)
    exact_premerged = copy.deepcopy(premerged)
    melody_motifs.mark_motifs(exact_premerged, aligned, parts['beat'], 'exact_pitch')
    _, pre_bars = bar_base.segment_bars(aligned, exact_premerged)
    mixed_bars = {bar: (exact_bars[bar] if bar in gate else old_bars[bar])
                  for bar in old_bars}
    selected = riff.select_notes(choice, mixed_bars, pre_bars, gate)
    main_notes, reduction = base.reduce_notes(selected)
    labels = {str(bar + 1): core.LABEL[program] for bar, program in choice.items()}
    merged, partner_stats = core.with_partners(main_notes, labels, bounds,
                                               mixed_bars, coverage, aligned, 1, 1, False)
    stats = {'relabels': evidence, 'same_as_R': False,
             'coverage_after': coverage_stats, 'cleaning_after': cleaning,
             'isolated_filter_before': parts['isolated'],
             'main_by_bar': labels, 'main_reduction': reduction,
             'partners': partner_stats,
             'bars_changed_vs_R': sum(labels.get(str(bar + 1)) != core.LABEL[p]
                                      for bar, p in parts['choice'].items())}
    return merged, stats


def process(index: int, folder: str, song: str, title: str) -> dict:
    target = OUT / folder / song
    record = {'index': index, 'folder': folder, 'song': song, 'title': title,
              'status': 'started'}
    try:
        parts = load_r_parts(folder, song)
        record.update(source_status_sha256=base.sha256(parts['source'] / 'status.json'),
                      raw_sha256=base.sha256(parts['source'] / 'raw.mid'),
                      aligned_sha256=base.sha256(parts['source'] / 'aligned.mid'),
                      r_status_sha256=base.sha256(parts['r_status_path']),
                      r_midi_sha256=base.sha256(parts['reference_path']),
                      isolated_filter=parts['isolated'],
                      coverage=parts['coverage_stats'], variants={})
        for name, same_onset in (('same_onset_harmony', True),
                                 ('harmony_only', False)):
            notes, stats = run_addition(parts, same_onset)
            output = core.write_midi(parts['aligned'], notes, target / f'{name}.mid')
            record['variants'][name] = {**stats, **output}
        notes, stats = run_relabel_then_r(parts)
        output = core.write_midi(parts['aligned'], notes, target / 'cross_label_then_R.mid')
        record['variants']['cross_label_then_R'] = {**stats, **output}
        record['status'] = 'complete'
    except Exception as exc:
        record['status'] = 'error'
        record['error'] = f'{type(exc).__name__}: {exc}'
        record['traceback'] = traceback.format_exc()
    base.atomic_json(target / 'status.json', riff.json_safe(record))
    return record


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--start', type=int, required=True)
    parser.add_argument('--end', type=int, required=True)
    args = parser.parse_args()
    with MANIFEST.open(encoding='utf-8-sig', newline='') as stream:
        manifest = list(csv.reader(stream, delimiter='\t'))
    if not manifest or not (1 <= args.start <= args.end <= len(manifest)):
        raise ValueError('Expected a nonempty core manifest and valid range')
    failed = 0
    for index in range(args.start, args.end + 1):
        folder, song, title = manifest[index - 1]
        status = OUT / folder / song / 'status.json'
        if status.is_file() and json.loads(status.read_text(encoding='utf-8')).get('status') == 'complete':
            print(f'{index} already complete', flush=True)
            continue
        result = process(index, folder, song, title)
        failed += result['status'] != 'complete'
        print(f"{index} {folder}/{song}: {result['status']}", flush=True)
    if failed:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
