"""GPU05: repair MuScriptor label switching one bar at a time, then rerun R."""

from __future__ import annotations

import argparse
import bisect
import copy
import csv
import json
import math
import traceback
from collections import Counter, defaultdict
from pathlib import Path

import pretty_midi

import core_base as core
import melody_motifs
import onset_base as onset
import riff_base as riff

base = core.base
bar_base = core.bar_base
OUT = Path('/work/core_bar_label_repair_20261127')
MANIFEST = Path('/experiment/core_manifest.tsv')
MIN_SUPPORT_ONSETS = 3
MIN_HARMONY = 0.60
MAX_LOW_COVERAGE = 0.20
MAX_LOW_TO_HIGH_RATIO = 0.40


def occurrences(notes: list, aligned: pretty_midi.PrettyMIDI,
                beat: float, bounds: list[float]) -> dict:
    """Five-onset exact-pitch phrases with their onsets' original bars."""
    by_tick = defaultdict(list)
    for note in notes:
        by_tick[aligned.time_to_tick(note.start)].append(note)
    result = defaultdict(list)
    for voice in ('upper', 'lower'):
        line = [(tick, max(group, key=lambda note: (note.pitch, note.end))
                 if voice == 'upper' else min(group, key=lambda note: (note.pitch, note.end)))
                for tick, group in sorted(by_tick.items())]
        for start in range(len(line) - 4):
            phrase = line[start:start + 5]
            pitches = tuple(note.pitch for _, note in phrase)
            gaps = tuple(round((phrase[i + 1][1].start - phrase[i][1].start)
                               / beat * 12) for i in range(4))
            if (len(set(pitches)) < 2 or min(gaps) <= 0 or max(gaps) > 24
                    or sum(gaps) < 12):
                continue
            signature = (pitches, gaps)
            anchors = tuple((tick, onset.bar_number(bounds, note.start))
                            for tick, note in phrase)
            result[signature].append((phrase[0][0], anchors))
    return result


def shared_support(low_phrases: dict, high_phrases: dict,
                   bar: int, resolution: int) -> tuple[int, int]:
    supported_onsets = set()
    matching_phrases = set()
    for signature, low_occurrences in low_phrases.items():
        high_occurrences = high_phrases.get(signature, ())
        if not high_occurrences:
            continue
        for start, anchors in low_occurrences:
            current = {tick for tick, onset_bar in anchors if onset_bar == bar}
            if len(current) < MIN_SUPPORT_ONSETS:
                continue
            if any(abs(start - other_start) >= 4 * resolution
                   for other_start, _ in high_occurrences):
                supported_onsets.update(current)
                matching_phrases.add((signature, start))
    return len(supported_onsets), len(matching_phrases)


def decide_by_bar(parts: dict) -> tuple[dict[tuple[int, int], int], list[dict]]:
    aligned, coverage, beat, bounds = (parts['aligned'], parts['coverage'],
                                       parts['beat'], parts['bounds'])
    by_program_bar = defaultdict(lambda: defaultdict(list))
    by_program = defaultdict(list)
    for inst in aligned.instruments:
        for note in inst.notes:
            bar = onset.bar_number(bounds, note.start)
            by_program_bar[inst.program][bar].append(note)
            by_program[inst.program].append(note)
    phrases = {program: occurrences(notes, aligned, beat, bounds)
               for program, notes in by_program.items() if notes}
    chords, _ = onset.infer_chords(parts['main_notes'], bounds, beat)
    mapping = {}
    decisions = []
    for low in sorted(by_program):
        if coverage[low] > MAX_LOW_COVERAGE or len({n.pitch for n in by_program[low]}) < 3:
            continue
        high_programs = [high for high in by_program if high != low
                         and coverage[high] >= 0.20
                         and coverage[low] <= MAX_LOW_TO_HIGH_RATIO * coverage[high]]
        for bar, notes in sorted(by_program_bar[low].items()):
            result = {'bar': bar + 1, 'source': core.LABEL[low],
                      'source_notes': len(notes), 'target': None,
                      'candidates': [], 'reason': 'kept_no_match'}
            if len(notes) < MIN_SUPPORT_ONSETS:
                result['reason'] = 'kept_too_few_onsets'
                decisions.append(result)
                continue
            candidates = []
            for high in high_programs:
                support, phrase_count = shared_support(
                    phrases.get(low, {}), phrases.get(high, {}),
                    bar, aligned.resolution)
                if support < MIN_SUPPORT_ONSETS:
                    continue
                if not chords.get(bar):
                    result['candidates'].append({'target': core.LABEL[high],
                                                  'supported_onsets': support,
                                                  'reason': 'no_harmony_reference'})
                    continue
                compatible = sum(any(note.pitch % 12 in chord for chord in chords[bar])
                                 for note in notes)
                harmonic_fraction = compatible / len(notes)
                candidate = {'target': core.LABEL[high],
                             'supported_onsets': support,
                             'matching_phrases': phrase_count,
                             'harmonic_fraction': round(harmonic_fraction, 4),
                             'coverage': round(coverage[high], 6)}
                result['candidates'].append(candidate)
                if harmonic_fraction >= MIN_HARMONY:
                    candidates.append((support, phrase_count, harmonic_fraction,
                                       coverage[high], high))
            if not candidates:
                if result['candidates']:
                    result['reason'] = 'kept_harmony_or_context'
                decisions.append(result)
                continue
            candidates.sort(reverse=True)
            winner = candidates[0]
            if len(candidates) > 1:
                second = candidates[1]
                if (winner[0] == second[0] and winner[1] == second[1]
                        and winner[2] - second[2] < 0.10
                        and winner[3] < 1.5 * second[3]):
                    result['reason'] = 'kept_ambiguous_targets'
                    decisions.append(result)
                    continue
            mapping[(low, bar)] = winner[-1]
            result['target'] = core.LABEL[winner[-1]]
            result['reason'] = 'relabelled'
            decisions.append(result)
    return mapping, decisions


def relabel_aligned(aligned: pretty_midi.PrettyMIDI, bounds: list[float],
                    mapping: dict[tuple[int, int], int]) -> pretty_midi.PrettyMIDI:
    changed = copy.deepcopy(aligned)
    by_program = defaultdict(list)
    for inst in changed.instruments:
        for note in inst.notes:
            bar = onset.bar_number(bounds, note.start)
            target = mapping.get((inst.program, bar), inst.program)
            by_program[target].append(note)
    changed.instruments = []
    for program in sorted(by_program):
        track = pretty_midi.Instrument(program=program, name=core.LABEL[program])
        track.notes = by_program[program]
        changed.instruments.append(track)
    return changed


def rerun_r(parts: dict, aligned: pretty_midi.PrettyMIDI) -> tuple[list, dict]:
    """R formula unchanged; raw-song coverage remains the original R input."""
    coverage, beat = parts['coverage'], parts['beat']
    premerged = riff.premerged_notes(aligned, coverage)
    cleaned, cleaning = bar_base.clean_by_program(aligned, coverage)
    bounds, old_bars = bar_base.segment_bars(aligned, cleaned)
    _, baseline_labels = core.main_selection(bounds, old_bars, coverage)
    inverse = {label: program for program, label in core.LABEL.items()}
    baseline_choice = {int(number) - 1: inverse[label]
                       for number, label in baseline_labels.items()}
    features_trans = riff.collect_features(aligned, premerged, bounds,
                                            beat, 'transposed')['features']
    features_exact = riff.collect_features(aligned, premerged, bounds,
                                            beat, 'exact_pitch')['features']
    gate = riff.riff_candidates(features_trans, baseline_choice, old_bars)
    old_scores = riff.baseline_scores(old_bars, coverage)
    available = {bar: set(programs) for bar, programs in old_bars.items()}
    continuity = riff.select_sequence(old_scores, available, *riff.CHOSEN)
    gated_available = {bar: {continuity[bar]} | gate.get(bar, set())
                       for bar in old_bars}
    local_scores = riff.local_scores(old_bars, coverage, features_exact, True)
    choice = riff.select_sequence(local_scores, gated_available, *riff.CHOSEN)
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
    merged, partner_stats = core.with_partners(main_notes, labels, bounds,
                                               mixed_bars, coverage, aligned, 1, 1, False)
    stats = {'main_by_bar': labels, 'cleaning': cleaning,
             'main_reduction': reduction, 'partners': partner_stats,
             'bars_changed_vs_R': sum(labels.get(str(bar + 1)) != core.LABEL[program]
                                      for bar, program in parts['choice'].items()),
             'switches': riff.count_switches(choice)[0],
             'one_bar_islands': riff.count_switches(choice)[1]}
    return merged, stats


def process(index: int, folder: str, song: str, title: str) -> dict:
    target = OUT / folder / song
    record = {'index': index, 'folder': folder, 'song': song,
              'title': title, 'status': 'started'}
    try:
        parts = onset.load_r_parts(folder, song)
        mapping, decisions = decide_by_bar(parts)
        record.update(source_status_sha256=base.sha256(parts['source'] / 'status.json'),
                      raw_sha256=base.sha256(parts['source'] / 'raw.mid'),
                      aligned_sha256=base.sha256(parts['source'] / 'aligned.mid'),
                      r_status_sha256=base.sha256(parts['r_status_path']),
                      r_midi_sha256=base.sha256(parts['reference_path']),
                      original_coverage=parts['coverage_stats'],
                      isolated_filter=parts['isolated'],
                      bar_decisions=decisions,
                      mapped_bars=len(mapping),
                      mapped_notes=sum(item['source_notes'] for item in decisions
                                       if item['reason'] == 'relabelled'))
        if mapping:
            aligned = relabel_aligned(parts['aligned'], parts['bounds'], mapping)
            notes, stats = rerun_r(parts, aligned)
        else:
            aligned = parts['aligned']
            notes = [onset.PriorityNote(copy.deepcopy(note), 0, 0, True)
                     for inst in parts['reference'].instruments for note in inst.notes]
            stats = {'main_by_bar': {str(bar + 1): core.LABEL[program]
                                     for bar, program in parts['choice'].items()},
                     'bars_changed_vs_R': 0, 'same_as_R': True}
        output = core.write_midi(aligned, notes, target / 'bar_label_then_R.mid')
        record.update(result=stats, **output, status='complete')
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
        raise ValueError('Expected a nonempty core manifest')
    failures = 0
    for index in range(args.start, args.end + 1):
        folder, song, title = manifest[index - 1]
        status_path = OUT / folder / song / 'status.json'
        if status_path.is_file() and json.loads(status_path.read_text(encoding='utf-8')).get('status') == 'complete':
            print(f'{index} already complete', flush=True)
            continue
        result = process(index, folder, song, title)
        failures += result['status'] != 'complete'
        print(f"{index} {folder}/{song}: {result['status']}", flush=True)
    if failures:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
