"""GPU05 core 24-song experiment: continuity and riff-aware main selection."""

from __future__ import annotations

import argparse
import bisect
import copy
import csv
import json
import math
import os
import traceback
from collections import Counter, defaultdict
from pathlib import Path

import pretty_midi

import core_base as core
import melody_motifs

base = core.base
bar_base = core.bar_base
SOURCE = Path('/work/drum_sync_priority_20261125/transcription')
BASELINE = Path('/work/core_one_group_harmony_20261126')
OUT = Path('/work/core_short_intro_riff_v2_20261129')
MANIFEST = Path('/experiment/core_manifest.tsv')
GRID = [(lam, mu) for lam in (0.05, 0.10, 0.20) for mu in (0.05, 0.10)]
CHOSEN = (0.10, 0.10)
VARIANTS = ('R',)


def json_safe(value):
    """Convert NumPy scalars and map keys before base.atomic_json."""
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [json_safe(item) for item in value]
    if hasattr(value, 'item'):
        return json_safe(value.item())
    return value


def old_repeat_fraction(entries: list[tuple]) -> float:
    onsets = [item for item, begins in entries if begins]
    return sum(item.repeated for item in onsets) / max(len(onsets), 1)


def baseline_scores(bars: dict, coverage: dict) -> dict:
    return {bar: {program: coverage[program] + 0.35 * old_repeat_fraction(entries)
                  for program, entries in by_program.items()}
            for bar, by_program in bars.items()}


def premerged_notes(aligned: pretty_midi.PrettyMIDI, coverage: dict) -> list:
    tagged = base.annotate_aligned(aligned, coverage)
    result = []
    for program in base.ALLOWED:
        group = [item for item in tagged if item.program == program]
        merged, _ = base.merge_tracks(group)
        result.extend(merged)
    return result


def collect_features(aligned: pretty_midi.PrettyMIDI, premerged: list,
                     bounds: list[float], beat: float, motif_mode: str | None) -> dict:
    work = copy.deepcopy(premerged)
    if motif_mode:
        motif_stats = melody_motifs.mark_motifs(work, aligned, beat, motif_mode)
    else:
        motif_stats = None
    by_program = defaultdict(list)
    by_bar = defaultdict(lambda: defaultdict(list))
    for item in work:
        by_program[item.program].append(item.note)
        bar = max(0, min(len(bounds) - 2, bisect.bisect_right(bounds, item.note.start + 1e-6) - 1))
        by_bar[bar][item.program].append(item)
    features = {}
    densities = []
    for bar, by_prog in by_bar.items():
        for program, items in by_prog.items():
            by_tick = defaultdict(list)
            for item in items:
                by_tick[aligned.time_to_tick(item.note.start)].append(item)
            line = [max(group, key=lambda x: x.note.pitch)
                    for _, group in sorted(by_tick.items())]
            onsets = len(line)
            moves = sum(a.note.pitch != b.note.pitch for a, b in zip(line, line[1:]))
            density = onsets / max((bounds[bar + 1] - bounds[bar]) / beat, 1e-9)
            densities.append(density)
            features[(bar, program)] = {
                'onsets': onsets, 'moves': moves, 'density_raw': density,
                'contour': moves / max(onsets - 1, 1),
                'motif': sum(any(item.repeated for item in group)
                             for group in by_tick.values()) / max(onsets, 1),
            }
    ordered = sorted(densities)
    p90 = max(ordered[min(len(ordered) - 1, math.floor(0.9 * (len(ordered) - 1)))], 1e-6) if ordered else 1.0
    n_bars = len(bounds) - 1
    for (bar, program), info in features.items():
        info['density'] = min(1.0, math.log1p(info['density_raw']) / math.log1p(p90))
        left, right = max(0, bar - 2), min(n_bars, bar + 3)
        window_start, window_end = bounds[left], bounds[right]
        clipped = [pretty_midi.Note(n.velocity, n.pitch, max(window_start, n.start),
                                    min(window_end, n.end))
                   for n in by_program[program]
                   if n.start < window_end and n.end > window_start]
        info['local'] = min(1.0, base.union_seconds(clipped) / max(window_end - window_start, 1e-9))
    return {'features': features, 'p90_density': p90, 'motif_stats': motif_stats}


def riff_candidates(features: dict, baseline: dict[int, int], available: dict) -> dict[int, set[int]]:
    by_program = defaultdict(set)
    for (bar, program), info in features.items():
        main = baseline.get(bar)
        if main is None or main == program or program not in available[bar]:
            continue
        ref = features.get((bar, main), {})
        if (info['onsets'] >= 4
                and info['density_raw'] >= 1.5 * max(ref.get('density_raw', 0.0), 0.25)
                and info['moves'] >= max(2, 1.5 * ref.get('moves', 0))):
            by_program[program].add(bar)
    approved = defaultdict(set)
    for program, high in by_program.items():
        if not high:
            continue
        filled = set(high)
        low, high_end = min(high), max(high)
        for bar in range(low + 1, high_end):
            if bar not in filled and any(bar - offset in high for offset in (1, 2)) \
                    and any(bar + offset in high for offset in (1, 2)):
                filled.add(bar)
        runs = []
        for bar in sorted(filled):
            if not runs or bar > runs[-1][-1] + 1:
                runs.append([bar])
            else:
                runs[-1].append(bar)
        for run in runs:
            if len(run) < 4:
                continue
            motif_bars = sum(features.get((bar, program), {}).get('motif', 0) > 0 for bar in run)
            if motif_bars < 2 and len(run) < 8:
                continue
            for bar in range(max(0, run[0] - 1), run[-1] + 2):
                if program in available.get(bar, {}) and features.get((bar, program), {}).get('onsets', 0) > 0:
                    approved[bar].add(program)
    return dict(approved)


def short_intro_candidates(features: dict, baseline: dict[int, int], available: dict,
                           pm: pretty_midi.PrettyMIDI) -> tuple[dict[int, set[int]], list[dict]]:
    """Admit a short opening phrase only with motif or cross-label note evidence."""
    if not available:
        return {}, []
    first = min(available)
    high_by_program = defaultdict(list)
    for (bar, program), info in features.items():
        if (not first <= bar < first + 8 or bar not in baseline
                or program in (0, baseline[bar])):
            continue
        ref = features.get((bar, baseline[bar]), {})
        if (info['onsets'] >= 4
                and info['density_raw'] >= 1.5 * max(ref.get('density_raw', 0.0), 0.25)
                and info['moves'] >= max(2, 1.5 * ref.get('moves', 0))):
            high_by_program[program].append(bar)

    approved = defaultdict(set)
    evidence = []
    for program, high in high_by_program.items():
        runs = []
        for bar in sorted(high):
            if not runs or bar - runs[-1][-1] > 3:
                runs.append([bar])
            else:
                runs[-1].append(bar)
        for run in runs:
            if len(run) < 2 or sum(features[(bar, program)]['onsets'] for bar in run) < 8:
                continue
            motif = any(features[(bar, program)]['motif'] > 0 for bar in run)
            matched = []
            for bar in range(run[0], run[-1] + 1):
                if program not in available.get(bar, {}):
                    continue
                target = {(pm.time_to_tick(item.note.start), item.note.pitch)
                          for item, begins in available[bar][program] if begins}
                for other, entries in available[bar].items():
                    if other in (program, baseline.get(bar)):
                        continue
                    source = {(pm.time_to_tick(item.note.start), item.note.pitch)
                              for item, begins in entries if begins}
                    if len(target & source) >= 3:
                        matched.append((bar + 1, core.LABEL[other]))
            if not motif and not matched:
                continue
            added = []
            for bar in range(max(first, run[0] - 2), run[-1] + 3):
                if program in available.get(bar, {}) and features.get((bar, program), {}).get('onsets', 0) > 0:
                    approved[bar].add(program)
                    added.append(bar + 1)
            evidence.append({'label': core.LABEL[program], 'strong_bars': [bar + 1 for bar in run],
                             'motif': motif, 'cross_label_matches': matched,
                             'candidate_bars': added})
    return dict(approved), evidence


def local_scores(available: dict, coverage: dict, features: dict,
                 with_motif: bool) -> dict:
    scores = {}
    for bar, by_program in available.items():
        scores[bar] = {}
        for program in by_program:
            info = features.get((bar, program), {})
            g = coverage[program]
            local = info.get('local', 0.0)
            density = info.get('density', 0.0)
            contour = info.get('contour', 0.0)
            if with_motif:
                score = 0.20*g + 0.25*local + 0.25*density + 0.10*contour + 0.20*info.get('motif', 0.0)
            else:
                score = 0.20*g + 0.35*local + 0.35*density + 0.10*contour
            scores[bar][program] = score
    return scores


def select_sequence(scores: dict, allowed: dict[int, set[int]], lam: float, mu: float) -> dict[int, int]:
    """DP with a short-run penalty, resetting at bars that have no input notes."""
    result = {}
    sequence = []

    def solve(bars: list[int]) -> None:
        if not bars:
            return
        states = {}
        first = bars[0]
        for program in sorted(allowed[first]):
            states[(program, 1)] = (scores[first][program], (program,))
        for bar in bars[1:]:
            next_states = {}
            for (previous, run), (value, path) in states.items():
                for program in sorted(allowed[bar]):
                    changed = program != previous
                    penalty = lam + mu * (3 - run) / 2 if changed and run < 3 else (lam if changed else 0.0)
                    key = (program, 1 if changed else min(3, run + 1))
                    candidate = (value + scores[bar][program] - penalty, path + (program,))
                    old = next_states.get(key)
                    if old is None or candidate[0] > old[0] + 1e-9 or (abs(candidate[0] - old[0]) <= 1e-9 and candidate[1] < old[1]):
                        next_states[key] = candidate
            states = next_states
        winner = max(states.values(), key=lambda value: (round(value[0], 9), tuple(-p for p in value[1])))
        result.update(zip(bars, winner[1]))

    for bar in sorted(allowed):
        if sequence and bar > sequence[-1] + 1:
            solve(sequence)
            sequence = []
        sequence.append(bar)
    solve(sequence)
    return result


def count_switches(choice: dict[int, int]) -> tuple[int, int]:
    transitions = sum(choice[bar] != choice[bar + 1] for bar in choice if bar + 1 in choice)
    islands = sum(choice[bar - 1] == choice[bar + 1] != choice[bar]
                  for bar in choice if bar - 1 in choice and bar + 1 in choice)
    return transitions, islands


def select_notes(choice: dict[int, int], bars: dict,
                 pre_bars: dict | None = None, riff_gate: dict | None = None) -> list:
    chosen = []
    for bar, program in sorted(choice.items()):
        entries = (pre_bars[bar][program] if pre_bars is not None and
                   program in (riff_gate or {}).get(bar, set()) and
                   program in pre_bars.get(bar, {}) else bars[bar][program])
        chosen.extend(copy.deepcopy(item) for item, _ in entries)
    return chosen


def event_set(pm: pretty_midi.PrettyMIDI) -> set[tuple[int, int, int]]:
    return {(pm.time_to_tick(n.start), pm.time_to_tick(n.end), n.pitch)
            for inst in pm.instruments for n in inst.notes}


def outside_changes(reference: pretty_midi.PrettyMIDI, output: pretty_midi.PrettyMIDI,
                    changed_bars: set[int], bounds: list[float]) -> int:
    allowed = set()
    for bar in changed_bars:
        allowed.update((bar - 1, bar, bar + 1))  # Include notes tied across a boundary.
    diff = event_set(reference) ^ event_set(output)
    return sum(max(0, bisect.bisect_right(bounds, reference.tick_to_time(int(start)) + 1e-6) - 1) not in allowed
               for start, _, _ in diff)


def process(index: int, folder: str, song: str, title: str) -> dict:
    source = SOURCE / folder / song
    target = OUT / folder / song
    record = {'index': index, 'folder': folder, 'song': song, 'title': title, 'status': 'started'}
    try:
        source_status_path = source / 'status.json'
        source_status = json.loads(source_status_path.read_text(encoding='utf-8'))
        if source_status.get('status') != 'complete':
            raise ValueError('Incomplete source transcription')
        raw_path, aligned_path = source / 'raw.mid', source / 'aligned.mid'
        raw = core.piano_group(pretty_midi.PrettyMIDI(str(raw_path)))
        aligned = core.piano_group(pretty_midi.PrettyMIDI(str(aligned_path)))
        coverage, coverage_stats = base.raw_coverage(raw, float(source_status['duration_sec']))
        beat = 60.0 / float(aligned.get_tempo_changes()[1][0])
        isolation = core.isolated_short_bursts(aligned, beat)
        premerged = premerged_notes(aligned, coverage)
        cleaned, cleaning = bar_base.clean_by_program(aligned, coverage)
        bounds, old_bars = bar_base.segment_bars(aligned, cleaned)
        old_selected, old_labels = core.main_selection(bounds, old_bars, coverage)
        old_choice = {int(bar) - 1: {v: k for k, v in core.LABEL.items()}[label]
                      for bar, label in old_labels.items()}
        old_scores = baseline_scores(old_bars, coverage)
        reference_path = BASELINE / folder / song / 'exact_rhythm_top1.mid'
        reference = pretty_midi.PrettyMIDI(str(reference_path))
        previous = json.loads((BASELINE / folder / song / 'status.json').read_text(encoding='utf-8'))
        baseline_changed_bars = [int(bar) for bar, label in old_labels.items()
                                 if previous['main_by_bar'].get(bar) != label]
        if base.sha256(reference_path) != previous['variants']['exact_rhythm_top1']['sha256']:
            raise ValueError('Baseline MIDI hash differs from saved reference')
        if not old_selected and old_choice:
            raise ValueError('Missing old selection')
        features_none = collect_features(aligned, premerged, bounds, beat, None)
        features_exact = collect_features(aligned, premerged, bounds, beat, 'exact_pitch')
        features_trans = collect_features(aligned, premerged, bounds, beat, 'transposed')
        exact_cleaned = copy.deepcopy(cleaned)
        trans_cleaned = copy.deepcopy(cleaned)
        exact_motifs = melody_motifs.mark_motifs(exact_cleaned, aligned, beat, 'exact_pitch')
        trans_motifs = melody_motifs.mark_motifs(trans_cleaned, aligned, beat, 'transposed')
        _, exact_bars = bar_base.segment_bars(aligned, exact_cleaned)
        _, trans_bars = bar_base.segment_bars(aligned, trans_cleaned)
        pre_exact = copy.deepcopy(premerged)
        melody_motifs.mark_motifs(pre_exact, aligned, beat, 'exact_pitch')
        _, pre_exact_bars = bar_base.segment_bars(aligned, pre_exact)
        gate = riff_candidates(features_trans['features'], old_choice, old_bars)
        intro_gate, intro_evidence = short_intro_candidates(
            features_trans['features'], old_choice, old_bars, aligned)
        intro_added = {str(bar + 1): [core.LABEL[p] for p in sorted(programs - gate.get(bar, set()))]
                       for bar, programs in intro_gate.items() if programs - gate.get(bar, set())}
        for bar, programs in intro_gate.items():
            gate.setdefault(bar, set()).update(programs)
        candidate_count = {str(bar + 1): [core.LABEL[p] for p in sorted(programs)]
                           for bar, programs in sorted(gate.items())}
        default_allowed = {bar: set(by_program) for bar, by_program in old_bars.items()}
        local_scores_none = local_scores(old_bars, coverage, features_none['features'], False)
        local_scores_exact = local_scores(old_bars, coverage, features_exact['features'], True)
        local_scores_trans = local_scores(old_bars, coverage, features_trans['features'], True)
        choices = {}
        grids = {}
        for variant, score_map, allowed in (('S', old_scores, default_allowed),):
            grid = {}
            for lam, mu in GRID:
                selection = select_sequence(score_map, allowed, lam, mu)
                transitions, islands = count_switches(selection)
                grid[f'{lam:.2f}/{mu:.2f}'] = {
                    'switches': transitions, 'one_bar_islands': islands,
                    'bars_changed_vs_B0': sum(selection.get(bar) != old_choice[bar] for bar in old_choice)}
                if (lam, mu) == CHOSEN:
                    choices[variant] = selection
            grids[variant] = grid
        continuity_choice = choices['S']
        gated_allowed = {bar: {continuity_choice[bar]} | gate.get(bar, set())
                         for bar in default_allowed}
        for variant, score_map, allowed in (
            ('L', local_scores_none, gated_allowed),
            ('M1', local_scores_exact, gated_allowed),
            ('M2', local_scores_trans, gated_allowed),
        ):
            grid = {}
            for lam, mu in GRID:
                selection = select_sequence(score_map, allowed, lam, mu)
                transitions, islands = count_switches(selection)
                grid[f'{lam:.2f}/{mu:.2f}'] = {
                    'switches': transitions, 'one_bar_islands': islands,
                    'bars_changed_vs_B0': sum(selection.get(bar) != old_choice[bar] for bar in old_choice)}
                if (lam, mu) == CHOSEN:
                    choices[variant] = selection
            grids[variant] = grid
        choices['R'] = choices['M1']
        record.update(raw_sha256=base.sha256(raw_path), aligned_sha256=base.sha256(aligned_path),
                      source_status_sha256=base.sha256(source_status_path),
                      reference_sha256=base.sha256(reference_path), coverage=coverage_stats,
                      isolated_filter=isolation, cleaning=cleaning,
                      baseline_main_changed_by_boundary=baseline_changed_bars,
                      baseline_switches=count_switches(old_choice)[0],
                      baseline_one_bar_islands=count_switches(old_choice)[1],
                      riff_candidates_by_bar=candidate_count,
                      short_intro_evidence=intro_evidence,
                      short_intro_added_by_bar=intro_added,
                      premerge_motif_stats={'exact_pitch': features_exact['motif_stats'],
                                            'transposed': features_trans['motif_stats']},
                      postmerge_motif_stats={'exact_pitch': exact_motifs,
                                             'transposed': trans_motifs},
                      score_grid=grids, selected_parameters={'lambda': CHOSEN[0], 'mu': CHOSEN[1]},
                      variants={})
        for variant in VARIANTS:
            choice = choices[variant]
            original_bars = old_bars
            if variant in ('M1', 'R'):
                motif_bars = exact_bars
            elif variant == 'M2':
                motif_bars = trans_bars
            else:
                motif_bars = old_bars
            mixed_bars = {bar: (motif_bars[bar] if bar in gate else original_bars[bar])
                          for bar in old_bars}
            selected = select_notes(choice, mixed_bars,
                                    pre_exact_bars if variant == 'R' else None,
                                    gate if variant == 'R' else None)
            reduced, reduction = base.reduce_notes(selected)
            labels = {str(bar + 1): core.LABEL[program] for bar, program in choice.items()}
            merged, partner_stats = core.with_partners(
                reduced, labels, bounds, mixed_bars, coverage, aligned, 1, 1, False)
            output = target / f'{variant}.mid'
            output_info = core.write_midi(aligned, merged, output)
            result = pretty_midi.PrettyMIDI(str(output))
            changed_main = {bar for bar in choice if choice[bar] != old_choice[bar]}
            changed = (set(gate) | {bar for bar in continuity_choice
                                    if continuity_choice[bar] != old_choice[bar]}
                       if variant != 'S' else changed_main)
            changed |= {bar - 1 for bar in baseline_changed_bars}
            outside = outside_changes(reference, result, changed, bounds)
            transitions, islands = count_switches(choice)
            record['variants'][variant] = {
                'main_by_bar': labels, 'switches': transitions, 'one_bar_islands': islands,
                'bars_changed_vs_B0': len(changed_main),
                'riff_main_by_bar': {str(bar + 1): core.LABEL[choice[bar]] for bar in gate},
                'reduction': reduction, 'partners': partner_stats,
                'outside_reference_note_event_differences': outside,
                **output_info,
            }
        record['status'] = 'complete'
    except Exception as exc:
        record['status'] = 'error'
        record['error'] = f'{type(exc).__name__}: {exc}'
        record['traceback'] = traceback.format_exc()
    base.atomic_json(target / 'status.json', json_safe(record))
    return record


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--start', type=int, required=True)
    parser.add_argument('--end', type=int, required=True)
    parser.add_argument('--force', action='store_true', help='Replace this experiment run after a local backup')
    args = parser.parse_args()
    with MANIFEST.open(encoding='utf-8-sig', newline='') as stream:
        manifest = list(csv.reader(stream, delimiter='\t'))
    if len(manifest) != 24 or not (1 <= args.start <= args.end <= 24):
        raise ValueError('Expected 24-song manifest and range 1..24')
    failed = 0
    for index in range(args.start, args.end + 1):
        folder, song, title = manifest[index - 1]
        status_path = OUT / folder / song / 'status.json'
        if (not args.force and status_path.is_file()
                and json.loads(status_path.read_text(encoding='utf-8')).get('status') == 'complete'):
            print(f'{index}/24 already complete', flush=True)
            continue
        record = process(index, folder, song, title)
        failed += record['status'] != 'complete'
        print(f"{index}/24 {folder}/{song}: {record['status']}", flush=True)
    if failed:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
