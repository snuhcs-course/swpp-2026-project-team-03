"""Riff features used to protect dense or repeated keyboard phrases."""

from __future__ import annotations

import bisect
import copy
import math
from collections import defaultdict

import pretty_midi

import core_base as core
import melody_motifs

base = core.base
bar_base = core.bar_base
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
