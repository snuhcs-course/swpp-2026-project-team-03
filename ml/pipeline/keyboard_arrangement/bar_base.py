"""Clean each keyboard label and divide aligned notes at bar boundaries."""
from __future__ import annotations

import bisect
import copy
from collections import defaultdict

import pretty_midi

import note_limits as base

def clean_by_program(aligned: pretty_midi.PrettyMIDI, coverage: dict[int, float]) -> tuple[list[base.Tagged], dict]:
    tagged = base.annotate_aligned(aligned, coverage)
    beat = 60.0 / float(aligned.get_tempo_changes()[1][0])
    cleaned = []
    duplicate_count = reattack_count = 0
    for program in base.ALLOWED:
        group = [item for item in tagged if item.program == program]
        merged, duplicates = base.merge_tracks(group)
        trimmed, reattacks = base.merge_reattacks_tagged(merged, beat / 4)
        cleaned.extend(trimmed)
        duplicate_count += duplicates
        reattack_count += reattacks
    repetitions = base.mark_repetitions(cleaned, beat)
    return cleaned, {'source_notes': len(tagged), 'duplicates_merged': duplicate_count,
                     'reattacks_merged': reattack_count,
                     'repeated_by_label': repetitions}


def segment_bars(aligned: pretty_midi.PrettyMIDI, tagged: list[base.Tagged]) -> tuple[list[float], dict]:
    end = aligned.get_end_time()
    downbeats = [float(t) for t in aligned.get_downbeats() if 0 < t < end]
    bounds = [0.0] + sorted(set(downbeats)) + [max(end + 1e-6, 1e-6)]
    bars: dict[int, dict[int, list[tuple[base.Tagged, bool]]]] = defaultdict(lambda: defaultdict(list))
    for item in tagged:
        # Beat-grid rounding can put a downbeat note ~1e-13 s before the
        # computed boundary. Treat such starts as on the new bar; otherwise
        # the near-zero piece is discarded and the full note is marked held.
        start_bar = max(0, bisect.bisect_right(bounds, item.note.start + 1e-6) - 1)
        bar = start_bar
        while bar < len(bounds) - 1 and bounds[bar] < item.note.end:
            left = max(item.note.start, bounds[bar])
            right = min(item.note.end, bounds[bar + 1])
            if right > left + 1e-9:
                piece = copy.copy(item)
                piece.note = copy.copy(item.note)
                piece.note.start, piece.note.end = left, right
                bars[bar][item.program].append((piece, bar == start_bar))
            bar += 1
    return bounds, bars
