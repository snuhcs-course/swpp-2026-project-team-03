"""Keyboard label grouping, isolated-note filtering, and MIDI output."""

from __future__ import annotations

import bisect
import copy
import os
from collections import Counter, defaultdict
from pathlib import Path

import pretty_midi

import note_limits as base
import bar_base

BEFORE_AFTER_BARS = 2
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
            bar = min(len(bounds) - 2, max(0, bisect.bisect_right(bounds, start + 1e-6) - 1))
            bar_by_tick[tick] = bar
            slot = round((start - bounds[bar]) / beat * 12)
            signature = (tuple(sorted({n.pitch for n in notes})), slot)
            signatures[signature].add(bar)
        kept = []
        for tick, notes in by_tick.items():
            bar = bar_by_tick[tick]
            first, last = max(0, bar - BEFORE_AFTER_BARS), min(len(bounds) - 1, bar + BEFORE_AFTER_BARS + 1)
            local_onsets = sum(bounds[first] <= group[0].start + 1e-6 < bounds[last]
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


def write_midi(template: pretty_midi.PrettyMIDI, notes: list[base.Tagged], output: Path,
               track_name: str = 'One main group with optional exact-rhythm harmony') -> dict:
    result = copy.deepcopy(template)
    track = pretty_midi.Instrument(program=0, name=track_name)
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
