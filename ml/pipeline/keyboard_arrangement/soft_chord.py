"""Merge all keyboard labels and reduce the result to one playable piano part."""
from __future__ import annotations

import copy
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

import pretty_midi

import core_base as core
import melody_motifs
import onset_base as onset
import riff_base as riff

base = core.base
bar_base = core.bar_base


@dataclass
class Ranked:
    note: pretty_midi.Note
    program: int
    track: int
    repeated: bool
    coverage: float
    weight: float
    active: bool = False

    @property
    def score(self) -> float:
        return self.weight + 0.005 * self.active


def riff_cells(features: dict) -> set[tuple[int, int]]:
    return {(bar, program) for (bar, program), info in features.items()
            if (info['onsets'] >= 4 and info['motif'] > 0
                and (info['density_raw'] >= 1 or info['moves'] >= 2))
            or (info['onsets'] >= 8 and info['moves'] >= 2)}


def arrange(raw_path: Path, aligned_path: Path, duration_sec: float, output: Path,
            preserve_when_empty: bool = False) -> dict:
    """Use the selected soft-chord variant; inputs contain only the seven keyboard labels."""
    if duration_sec <= 0:
        raise ValueError('Expected a positive song duration')
    record = {'raw_sha256': base.sha256(raw_path),
              'aligned_sha256': base.sha256(aligned_path)}
    raw = core.piano_group(pretty_midi.PrettyMIDI(str(raw_path)))
    aligned = core.piano_group(pretty_midi.PrettyMIDI(str(aligned_path)))
    if not any(inst.notes for inst in aligned.instruments):
        empty = copy.deepcopy(aligned)
        empty.instruments = []
        output.parent.mkdir(parents=True, exist_ok=True)
        empty.write(str(output))
        record['output'] = {'output': str(output), 'sha256': base.sha256(output),
                            'notes_out': 0, 'max_simultaneous_notes': 0}
        record['candidate_notes'] = 0
        return record
    coverage, coverage_stats = base.raw_coverage(raw, duration_sec)
    beat = 60.0 / float(aligned.get_tempo_changes()[1][0])
    unfiltered = copy.deepcopy(aligned) if preserve_when_empty else None
    isolated = core.isolated_short_bursts(aligned, beat)
    if (unfiltered is not None and not any(inst.notes for inst in aligned.instruments)
            and any(inst.notes for inst in unfiltered.instruments)):
        aligned = unfiltered
        isolated['preserved_declared_part'] = True
    premerged = riff.premerged_notes(aligned, coverage)
    cleaned, cleaning = bar_base.clean_by_program(aligned, coverage)
    bounds, clean_bars = bar_base.segment_bars(aligned, cleaned)
    features = riff.collect_features(aligned, premerged, bounds, beat,
                                     'exact_pitch')['features']
    melody_motifs.mark_motifs(premerged, aligned, beat, 'exact_pitch')
    melody_motifs.mark_motifs(cleaned, aligned, beat, 'exact_pitch')
    _, pre_bars = bar_base.segment_bars(aligned, premerged)
    _, clean_bars = bar_base.segment_bars(aligned, cleaned)
    protected = riff_cells(features)
    selected = []
    note_counts = Counter()
    for bar, by_program in clean_bars.items():
        for program, entries in by_program.items():
            chosen = pre_bars.get(bar, {}).get(program, entries) if (bar, program) in protected else entries
            selected.extend((bar, program, item) for item, _ in chosen)
            note_counts[core.LABEL[program]] += len(chosen)

    # Deduplicate only for chord inference; every source label remains a reduction candidate.
    chord_input, _ = base.merge_tracks([copy.deepcopy(item) for _, _, item in selected])
    chords, chord_evidence = onset.infer_chords(chord_input, bounds, beat)
    by_cell = defaultdict(set)
    for bar, program, item in selected:
        by_cell[(bar, aligned.time_to_tick(item.note.start), item.note.pitch)].add(program)
    bar_fraction = {}
    for bar, program in {(bar, program) for bar, program, _ in selected}:
        entries = (pre_bars if (bar, program) in protected else clean_bars)[bar][program]
        bar_fraction[(bar, program)] = min(
            1.0, base.union_seconds([item.note for item, _ in entries]) /
            max(bounds[bar + 1] - bounds[bar], 1e-9))

    ranked = []
    for bar, program, item in selected:
        info = features.get((bar, program), {})
        local = info.get('local', 0.0)
        note = item.note
        supported = len(by_cell[(bar, aligned.time_to_tick(note.start), note.pitch)]) > 1
        templates = chords.get(bar, ())
        in_chord = not templates or any(note.pitch % 12 in chord for chord in templates)
        weight = (0.20 + 0.25 * coverage[program] + 0.22 * local
                  + 0.18 * bar_fraction[(bar, program)] + 0.22 * item.repeated
                  + 0.15 * ((bar, program) in protected) + 0.08 * supported
                  + (0.10 if in_chord else -0.12)
                  + 0.02 * note.velocity / 127)
        ranked.append(Ranked(copy.deepcopy(note), program, item.track,
                             item.repeated, coverage[program], weight))
    reduced, reduction = base.reduce_notes(ranked)
    result = core.write_midi(aligned, reduced, output,
                             track_name='Seven instrument candidates, playable piano')
    record.update(output=result, candidate_notes=len(ranked),
                  kept_by_label=dict(Counter(core.LABEL[item.program]
                                           for item in reduced)),
                  reduction=reduction,
                  coverage=coverage_stats, isolated_filter=isolated,
                  per_instrument_cleaning=cleaning,
                  selected_source_notes=dict(note_counts),
                  riff_cells_by_label=dict(Counter(core.LABEL[p] for _, p in protected)),
                  chord_bars_with_evidence=sum(bool(c) for c in chords.values()),
                  chord_evidence_by_bar={str(bar + 1): evidence
                                         for bar, evidence in chord_evidence.items()})
    return record
