"""GPU05 core songs: merge every seven-label part, then prune for one pianist."""
from __future__ import annotations

import argparse
import copy
import csv
import json
import traceback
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
SOURCE = Path('/work/drum_sync_priority_20261125/transcription')
OUT = Path('/work/core_all_merge_prune_20261129')
MANIFEST = Path('/experiment/core_manifest.tsv')
VARIANTS = ('soft_chord', 'weak_off_chord')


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


def process(index: int, folder: str, song: str, title: str) -> dict:
    target = OUT / folder / song
    record = {'index': index, 'folder': folder, 'song': song, 'title': title,
              'status': 'started'}
    try:
        source = SOURCE / folder / song
        source_status_path = source / 'status.json'
        source_status = json.loads(source_status_path.read_text(encoding='utf-8'))
        if source_status.get('status') != 'complete':
            raise ValueError('Incomplete drum-aligned source')
        raw_path, aligned_path = source / 'raw.mid', source / 'aligned.mid'
        raw = core.piano_group(pretty_midi.PrettyMIDI(str(raw_path)))
        aligned = core.piano_group(pretty_midi.PrettyMIDI(str(aligned_path)))
        coverage, coverage_stats = base.raw_coverage(raw, float(source_status['duration_sec']))
        beat = 60.0 / float(aligned.get_tempo_changes()[1][0])
        isolated = core.isolated_short_bursts(aligned, beat)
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

        variants = {}
        for name in VARIANTS:
            ranked = []
            weak_removed = Counter()
            for bar, program, item in selected:
                info = features.get((bar, program), {})
                local = info.get('local', 0.0)
                note = item.note
                supported = len(by_cell[(bar, aligned.time_to_tick(note.start), note.pitch)]) > 1
                templates = chords.get(bar, ())
                in_chord = not templates or any(note.pitch % 12 in chord for chord in templates)
                if (name == 'weak_off_chord' and templates and not in_chord
                        and note.end - note.start <= beat + 1e-6
                        and not item.repeated and local < 0.25 and not supported):
                    weak_removed[core.LABEL[program]] += 1
                    continue
                weight = (0.20 + 0.25 * coverage[program] + 0.22 * local
                          + 0.18 * bar_fraction[(bar, program)] + 0.22 * item.repeated
                          + 0.15 * ((bar, program) in protected) + 0.08 * supported
                          + (0.10 if in_chord else -0.12)
                          + 0.02 * note.velocity / 127)
                ranked.append(Ranked(copy.deepcopy(note), program, item.track,
                                     item.repeated, coverage[program], weight))
            reduced, reduction = base.reduce_notes(ranked)
            output = target / f'{name}.mid'
            result = core.write_midi(aligned, reduced, output,
                                     track_name='Seven instrument candidates, playable piano')
            variants[name] = {**result, 'candidate_notes': len(ranked),
                              'weak_off_chord_removed': dict(weak_removed),
                              'kept_by_label': dict(Counter(core.LABEL[item.program]
                                                           for item in reduced)),
                              'reduction': reduction}
        record.update(status='complete', raw_sha256=base.sha256(raw_path),
                      aligned_sha256=base.sha256(aligned_path),
                      source_status_sha256=base.sha256(source_status_path),
                      coverage=coverage_stats, isolated_filter=isolated,
                      per_instrument_cleaning=cleaning,
                      selected_source_notes=dict(note_counts),
                      riff_cells_by_label=dict(Counter(core.LABEL[p] for _, p in protected)),
                      chord_bars_with_evidence=sum(bool(c) for c in chords.values()),
                      chord_evidence_by_bar={str(bar + 1): evidence
                                             for bar, evidence in chord_evidence.items()},
                      variants=variants)
    except Exception as exc:
        record.update(status='error', error=f'{type(exc).__name__}: {exc}',
                      traceback=traceback.format_exc())
    base.atomic_json(target / 'status.json', record)
    return record


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--start', type=int, required=True)
    parser.add_argument('--end', type=int, required=True)
    args = parser.parse_args()
    with MANIFEST.open(encoding='utf-8-sig', newline='') as stream:
        songs = list(csv.reader(stream, delimiter='\t'))
    if len(songs) != 24 or not 1 <= args.start <= args.end <= 24:
        raise ValueError('Expected 24 core songs and valid shard range')
    failed = 0
    for index in range(args.start, args.end + 1):
        folder, song, title = songs[index - 1]
        status_path = OUT / folder / song / 'status.json'
        if status_path.is_file() and json.loads(status_path.read_text(encoding='utf-8')).get('status') == 'complete':
            print(f'{index}/24 {title}: already complete', flush=True)
            continue
        result = process(index, folder, song, title)
        print(f"{index}/24 {title}: {result['status']}", flush=True)
        failed += result['status'] != 'complete'
    if failed:
        raise SystemExit(f'{failed} song(s) failed')


if __name__ == '__main__':
    main()
