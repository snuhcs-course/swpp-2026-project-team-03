"""Prune generated piano across the song using the original WAV and backing MIDI."""

from __future__ import annotations

import copy
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pretty_midi
import soundfile as sf


QUALITIES = {
    "": (0, 4, 7), "m": (0, 3, 7), "5": (0, 7),
    "7": (0, 4, 7, 10), "maj7": (0, 4, 7, 11), "m7": (0, 3, 7, 10),
}
NAMES = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")
TEMPLATES = []
for root in range(12):
    for suffix, intervals in QUALITIES.items():
        vector = np.zeros(12)
        for i, step in enumerate(intervals):
            vector[(root + step) % 12] = (1.0, 0.85, 0.7, 0.55)[i]
        vector /= np.linalg.norm(vector)
        TEMPLATES.append((root, suffix, frozenset((root + x) % 12 for x in intervals), vector))


def classify(profile: np.ndarray, *, allow_power: bool = False):
    if not np.any(profile) or np.count_nonzero(profile >= profile.max() * 0.18) < (2 if allow_power else 3):
        return None
    unit = profile / np.linalg.norm(profile)
    ranked = sorted(
        ((float(unit @ vector) - (0.025 if "7" in suffix else 0.0),
          float(unit @ vector), root, suffix, pcs)
         for root, suffix, pcs, vector in TEMPLATES), reverse=True)
    score, similarity, root, suffix, _ = ranked[0]
    if suffix == "5" and not allow_power:
        return None  # power chords do not establish the third a generated piano may rightly add
    rival = next((item[0] for item in ranked[1:] if item[2] != root), -1.0)
    margin = score - rival
    if similarity < 0.70 or margin < 0.045:
        return None
    plausible = [item[4] for item in ranked if item[2] == root and item[0] >= score - 0.06][:3]
    return {"symbol": NAMES[root] + suffix, "root": root, "similarity": round(similarity, 4),
            "root_margin": round(margin, 4), "pitch_classes": plausible}


def infer_bars(accompaniment, bar_count: int, bar_sec: float, beat_sec: float):
    chords = {}
    chart = []
    profiles = {}
    for bar in range(bar_count):
        start, end = bar * bar_sec, (bar + 1) * bar_sec
        profile = np.zeros(12)
        contributors = []
        for inst in accompaniment:
            track = np.zeros(12)
            for note in inst.notes:
                overlap = min(note.end, end) - max(note.start, start)
                if overlap > 0:
                    track[note.pitch % 12] += overlap / beat_sec
            if track.sum() < 0.5:  # at least half a beat from this independent part
                continue
            weight = 0.7 if "lead" in inst.name.lower() else 1.0
            profile += weight * track / np.linalg.norm(track)
            contributors.append(inst.name)
        chord = classify(profile) if len(contributors) >= 2 else None
        if len(contributors) >= 2:
            profiles[bar] = profile
        if chord is not None:
            chords[bar] = chord
        chart.append({"bar": bar + 1, "chord": chord["symbol"] if chord else None,
                      "similarity": chord["similarity"] if chord else None,
                      "root_margin": chord["root_margin"] if chord else None,
                      "source_tracks": contributors})
    return chords, chart, profiles


def audio_chroma(path: Path):
    """PR #83's weighted STFT chroma at the WAV's native rate, in bounded batches."""
    samples, rate = sf.read(path, dtype="float32", always_2d=True)
    audio = samples.mean(axis=1)
    del samples
    fft_size = round(4096 * rate / 11025)
    hop = round(1024 * rate / 11025)
    if len(audio) < fft_size:
        raise ValueError("Audio is too short for chord estimation")
    starts = np.arange(0, len(audio) - fft_size + 1, hop)
    times = (starts + fft_size / 2) / rate
    frequencies = np.fft.rfftfreq(fft_size, 1 / rate)
    selected = (frequencies >= 75) & (frequencies <= 1600)
    freq = frequencies[selected]
    pcs = np.rint(69 + 12 * np.log2(freq / 440)).astype(int) % 12
    bins = [np.flatnonzero(pcs == pc) for pc in range(12)]
    chroma = np.empty((12, len(starts)), dtype=np.float32)
    window = np.hanning(fft_size).astype(np.float32)
    for first in range(0, len(starts), 64):
        batch = starts[first:first + 64, None] + np.arange(fft_size)
        magnitude = np.abs(np.fft.rfft(audio[batch] * window, axis=1)[:, selected]) / np.sqrt(freq)
        for pc, indexes in enumerate(bins):
            chroma[pc, first:first + len(batch)] = magnitude[:, indexes].sum(axis=1)
    energy = chroma.sum(axis=0)
    nonzero = energy[energy > 0]
    floor = float(np.percentile(nonzero, 15)) if len(nonzero) else 0
    chroma *= np.where(energy > floor * 0.6, 1 / np.sqrt(np.maximum(energy, 1e-12)), 0)
    cumulative = np.pad(np.cumsum(chroma, axis=1), ((0, 0), (1, 0)))
    return times, cumulative, float(len(audio) / rate)


def audio_vector(times, cumulative, start: float, end: float):
    lo, hi = np.searchsorted(times, (start, end))
    return cumulative[:, hi] - cumulative[:, lo] if hi > lo else np.zeros(12)


def fit_audio_time(times, cumulative, profiles, bar_sec: float):
    """Find a small affine time correction using only the independent accompaniment."""
    usable = {bar: profile / np.linalg.norm(profile) for bar, profile in profiles.items()}
    if not usable:
        return {"mean_chroma_agreement": 0.0, "offset_sec": 0.0, "scale": 1.0,
                "matched_bars": 0, "warning": "no two-track accompaniment evidence"}
    def compare(offset, scale):
        scores = {}
        for bar, profile in usable.items():
            vector = audio_vector(times, cumulative, offset + scale * bar * bar_sec,
                                  offset + scale * (bar + 1) * bar_sec)
            if np.any(vector):
                scores[bar] = float(profile @ (vector / np.linalg.norm(vector)))
        return scores
    best = (-1.0, 0.0, 1.0)
    for scale in np.arange(0.98, 1.0301, 0.0025):
        for offset in np.arange(-2.0, 2.001, 0.2):
            scores = compare(offset, scale)
            score = float(np.mean(list(scores.values()))) if scores else 0.0
            if score > best[0]:
                best = score, float(offset), float(scale)
    baseline = compare(0, 1)
    fitted = compare(best[1], best[2])
    thirds = [float(np.mean([value for bar, value in fitted.items() if (bar * 3) // max(max(usable) + 1, 1) == part]))
              if any((bar * 3) // max(max(usable) + 1, 1) == part for bar in fitted) else None
              for part in range(3)]
    return {"mean_chroma_agreement": round(best[0], 4), "offset_sec": round(best[1], 4),
            "scale": round(best[2], 5), "matched_bars": len(usable),
            "unaligned_agreement": round(float(np.mean(list(baseline.values()))), 4),
            "agreement_by_song_third": [round(value, 4) if value is not None else None for value in thirds]}


def infer_audio_bars(path: Path, bar_count: int, bar_sec: float, profiles):
    times, cumulative, duration = audio_chroma(path)
    alignment = fit_audio_time(times, cumulative, profiles, bar_sec)
    accepted, chart, vectors = {}, [], {}
    if alignment["mean_chroma_agreement"] < 0.55:
        return accepted, chart, vectors, alignment | {"audio_duration_sec": round(duration, 3),
                                                       "warning": "audio/MIDI alignment is too weak"}
    for bar in range(bar_count):
        start = alignment["offset_sec"] + alignment["scale"] * bar * bar_sec
        end = alignment["offset_sec"] + alignment["scale"] * (bar + 1) * bar_sec
        vector = audio_vector(times, cumulative, start, end)
        candidate = classify(vector)
        hint = classify(profiles[bar], allow_power=True) if bar in profiles else None
        local_agreement = (float(profiles[bar] @ vector /
                                 (np.linalg.norm(profiles[bar]) * np.linalg.norm(vector)))
                           if bar in profiles and np.any(vector) else 0.0)
        agreed = (candidate is not None and hint is not None and candidate["root"] == hint["root"]
                  and local_agreement >= 0.58)
        if local_agreement >= 0.58 and np.any(vector):
            vectors[bar] = vector / vector.max()
        if agreed:
            accepted[bar] = candidate
        chart.append({"bar": bar + 1, "audio_chord": candidate["symbol"] if candidate else None,
                      "audio_similarity": candidate["similarity"] if candidate else None,
                      "audio_root_margin": candidate["root_margin"] if candidate else None,
                      "audio_midi_agreement": round(local_agreement, 4),
                      "midi_root_hint": NAMES[hint["root"]] if hint else None,
                      "audio_accepted": bool(agreed)})
    return accepted, chart, vectors, alignment | {"audio_duration_sec": round(duration, 3)}


def strict_harmony_prune(notes, beat_sec, bar_sec, profiles, audio_vectors, chords,
                         whole_song=False):
    """Reduce chromatic conflicts using harmony outside the generated piano.

    Repetition and velocity are tie breakers. Neither can keep an unsupported semitone.
    The run detector avoids applying a strict triad limit to isolated color chords.
    """
    groups = defaultdict(lambda: defaultdict(list))
    for index, note in enumerate(notes):
        bar = int(note.start / bar_sec)
        groups[bar][round(note.start / (beat_sec / 8))].append(index)

    def clashes(indexes):
        return sum(abs(notes[i].pitch - notes[j].pitch) == 1
                   for pos, i in enumerate(indexes) for j in indexes[pos + 1:])

    dense_bars = sorted(bar for bar, onsets in groups.items()
                        if sum(len(ix) >= 5 and clashes(ix) > 0 for ix in onsets.values()) >= 2)
    runs = []
    for bar in dense_bars:
        if not runs or bar > runs[-1][-1] + 1:
            runs.append([bar])
        else:
            runs[-1].append(bar)
    if whole_song:
        target_bars = set(groups)
        active_runs = [{"first_bar": min(groups) + 1, "last_bar": max(groups) + 1}]
    else:
        target_bars = {bar for run in runs if len(run) >= 2 for bar in run}
        active_runs = [{"first_bar": run[0] + 1, "last_bar": run[-1] + 1}
                       for run in runs if len(run) >= 2]
    skipped_bars = sorted(bar + 1 for bar in target_bars
                          if bar not in profiles and bar not in audio_vectors and bar not in chords)
    target_bars.difference_update(bar - 1 for bar in skipped_bars)

    def score(index):
        note = notes[index]
        bar = int(note.start / bar_sec)
        pc = note.pitch % 12
        profile = profiles.get(bar)
        midi_support = float(profile[pc] / profile.max()) if profile is not None and profile.max() else 0.0
        audio = audio_vectors.get(bar)
        audio_support = float(audio[pc]) if audio is not None else 0.0
        support = 0.65 * midi_support + (0.35 * audio_support if audio is not None else 0.0)
        if audio is None:
            support = midi_support
        chord = chords.get(bar)
        primary = chord["pitch_classes"][0] if chord else frozenset()
        chord_bonus = (1.0 if pc in primary else -0.55) if chord else 0.0
        # The retained melodic top and dynamics have small influence, never vetoing harmony.
        return 0.15 + 2.0 * support + chord_bonus + 0.12 * (note.velocity / 127)

    removed = set()
    decisions = []
    scores = {i: score(i) for bar in target_bars for ix in groups[bar].values() for i in ix}
    for bar in sorted(target_bars):
        for onset in groups[bar].values():
            if clashes(onset) == 0:
                continue
            if len(onset) < 5:
                if not whole_song:
                    continue
                # A small chord can contain an intentional chromatic color.
                # Remove only a sustained semitone whose external support is clearly weaker.
                for pos, i in enumerate(onset):
                    for j in onset[pos + 1:]:
                        if i in removed or j in removed or abs(notes[i].pitch - notes[j].pitch) != 1:
                            continue
                        if min(notes[i].end, notes[j].end) - notes[i].start < beat_sec / 4:
                            continue
                        loser = i if scores[i] < scores[j] else j
                        winner = j if loser == i else i
                        if scores[winner] - scores[loser] >= 0.35 and scores[loser] < 0.8:
                            removed.add(loser)
                continue
            # Chord-note selection is independent of the piano's own inferred chord.
            # Greedily prefer externally supported notes, rejecting semitone neighbors.
            ranked = sorted(onset, key=lambda i: (-scores[i], -notes[i].pitch, i))
            chosen = []
            for index in ranked:
                if len(chosen) >= 3:
                    break
                if chosen and scores[index] < 0.5:
                    continue  # an uncorroborated note need not fill a triad
                if all(abs(notes[index].pitch - notes[other].pitch) != 1 for other in chosen):
                    chosen.append(index)
            removed.update(set(onset) - set(chosen))
            decisions.append({"bar": bar + 1, "onset_sec": round(notes[onset[0]].start, 4),
                              "pitches_before": sorted(notes[i].pitch for i in onset),
                              "pitches_after": sorted(notes[i].pitch for i in chosen)})

    # A note held over the following chord may still clash with the next onset.
    # Resolve only pairs that overlap for a meaningful fraction of a beat.
    for bar in sorted(target_bars):
        active = sorted((i for ix in groups[bar].values() for i in ix if i not in removed),
                        key=lambda i: notes[i].start)
        for pos, i in enumerate(active):
            if i in removed:
                continue
            for j in active[pos + 1:]:
                if j in removed or abs(notes[i].pitch - notes[j].pitch) != 1:
                    continue
                overlap = min(notes[i].end, notes[j].end) - max(notes[i].start, notes[j].start)
                if overlap >= beat_sec / 4:
                    loser = i if scores[i] < scores[j] else j
                    winner = j if loser == i else i
                    if not whole_song or (scores[winner] - scores[loser] >= 0.35
                                          and scores[loser] < 0.8):
                        removed.add(loser)

    overlap_runs = [sorted(target_bars)] if whole_song else [run for run in runs if len(run) >= 2]
    for run in overlap_runs:
        active = sorted((i for bar in run if bar in target_bars for ix in groups[bar].values()
                         for i in ix if i not in removed), key=lambda i: notes[i].start)
        for pos, i in enumerate(active):
            if i in removed:
                continue
            for j in active[pos + 1:]:
                if notes[j].start >= notes[i].end:
                    break
                if j in removed or abs(notes[i].pitch - notes[j].pitch) != 1:
                    continue
                if min(notes[i].end, notes[j].end) - notes[j].start >= beat_sec / 4:
                    loser = i if scores[i] <= scores[j] else j
                    winner = j if loser == i else i
                    if not whole_song or (scores[winner] - scores[loser] >= 0.35
                                          and scores[loser] < 0.8):
                        removed.add(loser)
                        if loser == i:
                            break

    details = [{"bar": int(notes[i].start / bar_sec) + 1, "pitch": notes[i].pitch,
                "start_sec": round(notes[i].start, 4),
                "duration_sec": round(notes[i].end - notes[i].start, 4),
                "velocity": notes[i].velocity,
                "reason": "whole_song_harmony" if whole_song else "dense_chromatic_harmony",
                "external_support_score": round(scores[i], 4)} for i in sorted(removed)]
    return removed, details, active_runs, decisions, skipped_bars


def repeated_onsets(piano, beat_sec: float, bar_sec: float):
    """Protect onsets belonging to an exact four-onset melody repeated in another bar."""
    groups = defaultdict(list)
    for index, note in enumerate(piano.notes):
        groups[round(note.start / (beat_sec / 4))].append((index, note))
    cells = sorted(groups)
    motifs = defaultdict(list)
    for pos in range(len(cells) - 3):
        segment = cells[pos:pos + 4]
        if segment[-1] - segment[0] > round(4 * bar_sec / (beat_sec / 4)):
            continue
        pitches = tuple(max(note.pitch for _, note in groups[cell]) for cell in segment)
        rhythm = tuple(segment[i + 1] - segment[i] for i in range(3))
        motifs[(pitches, rhythm)].append(pos)
    protected = set()
    for positions in motifs.values():
        bars = {int(cells[pos] * (beat_sec / 4) / bar_sec) for pos in positions}
        if len(bars) < 2:
            continue
        for pos in positions:
            for cell in cells[pos:pos + 4]:
                top = max(note.pitch for _, note in groups[cell])
                protected.update(index for index, note in groups[cell] if note.pitch == top)
    return protected, groups


def has_accompaniment_support(note, accompaniment, beat_sec: float):
    left, right = note.start - beat_sec / 4, note.start + beat_sec / 4
    return any(other.pitch % 12 == note.pitch % 12 and other.start < right and other.end > left
               for inst in accompaniment for other in inst.notes)


def process(source: Path, backing_path: Path, audio_path: Path, output: Path,
            audit_path: Path, chart_path: Path, fallback_audio_path: Path | None = None):
    """Return piano-only MIDI; leave the normalized generator output untouched."""
    midi = pretty_midi.PrettyMIDI(str(source))
    backing = pretty_midi.PrettyMIDI(str(backing_path))
    accompaniment = [i for i in backing.instruments if not i.is_drum and
                     (24 <= i.program <= 31 or 32 <= i.program <= 39) and i.notes]
    piano_tracks = [i for i in midi.instruments if not i.is_drum and
                    (i.program in range(8) or i.program in range(16, 24))]
    if len(piano_tracks) != 1 or len(midi.instruments) != 1:
        raise ValueError(f"Expected one generated piano track, found {len(midi.instruments)}")
    times, tempos = midi.get_tempo_changes()
    backing_times, backing_tempos = backing.get_tempo_changes()
    meter = midi.time_signature_changes[0] if len(midi.time_signature_changes) == 1 else None
    backing_meter = (backing.time_signature_changes[0]
                     if len(backing.time_signature_changes) == 1 else None)
    grid_ok = (len(tempos) == len(backing_tempos) == 1 and meter is not None
               and backing_meter is not None and meter.time == backing_meter.time == 0
               and (meter.numerator, meter.denominator) ==
                   (backing_meter.numerator, backing_meter.denominator)
               and np.allclose(times, backing_times, atol=0.002)
               and np.allclose(tempos, backing_tempos, atol=0.002))
    if grid_ok:
        bar_duration = 60 / float(tempos[0]) * meter.numerator * 4 / meter.denominator
        downbeats = backing.get_downbeats()
        grid_ok = (len(downbeats) > 0 and abs(downbeats[0]) < 0.002
                   and np.allclose(np.diff(downbeats), bar_duration, atol=0.005))
    if len(accompaniment) < 2 or not grid_ok:
        # Without independent chord evidence or a stable bar grid, preserve generation.
        output.parent.mkdir(parents=True, exist_ok=True)
        midi.write(str(output))
        reason = "insufficient_original_backing" if len(accompaniment) < 2 else "unsupported_bar_grid"
        report = {"status": "skipped", "reason": reason,
                  "input_sha256": sha256(source), "backing_sha256": sha256(backing_path),
                  "output_sha256": sha256(output), "generated_piano_notes_in": len(piano_tracks[0].notes),
                  "generated_piano_notes_out": len(piano_tracks[0].notes), "removed_notes": []}
        audit_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        chart_path.write_text("No independent chord evidence\n", encoding="utf-8")
        return report
    beat_sec = 60 / float(tempos[0])
    bar_sec = beat_sec * meter.numerator * 4 / meter.denominator
    piano = piano_tracks[0]
    velocities = {note.velocity for note in piano.notes}
    quiet_velocity = min(velocities) if len(velocities) > 1 else None
    bar_count = int(np.ceil(max(midi.get_end_time(), backing.get_end_time()) / bar_sec))
    midi_chords, chart, profiles = infer_bars(accompaniment, bar_count, bar_sec, beat_sec)
    audio_chords, audio_chart, audio_vectors, alignment = {}, [], {}, None
    audio_source, audio_error, selected_audio = "original", None, audio_path
    try:
        audio_chords, audio_chart, audio_vectors, alignment = infer_audio_bars(
            audio_path, bar_count, bar_sec, profiles)
    except (OSError, RuntimeError, ValueError) as exc:
        audio_error = type(exc).__name__
        if fallback_audio_path is not None:
            try:
                audio_chords, audio_chart, audio_vectors, alignment = infer_audio_bars(
                    fallback_audio_path, bar_count, bar_sec, profiles)
                audio_source, selected_audio = "no_vocals", fallback_audio_path
            except (OSError, RuntimeError, ValueError) as fallback_exc:
                audio_error += f"; fallback {type(fallback_exc).__name__}"
                audio_source, selected_audio = "midi_only", None
        else:
            audio_source, selected_audio = "midi_only", None
    chords = midi_chords | audio_chords  # audio prior takes precedence only when its root matches the backing MIDI
    for row in chart:
        bar = row["bar"] - 1
        row.update(audio_chord=audio_chart[bar]["audio_chord"] if audio_chart else None,
                   audio_accepted=audio_chart[bar]["audio_accepted"] if audio_chart else False,
                   audio_similarity=audio_chart[bar]["audio_similarity"] if audio_chart else None,
                   audio_root_margin=audio_chart[bar]["audio_root_margin"] if audio_chart else None,
                   audio_midi_agreement=audio_chart[bar]["audio_midi_agreement"] if audio_chart else None,
                   selected_chord=chords[bar]["symbol"] if bar in chords else None,
                   source="audio" if bar in audio_chords else ("midi" if bar in midi_chords else "none"))
    protected, groups = repeated_onsets(piano, beat_sec, bar_sec)
    onset_members = {index: group for group in groups.values() for index, _ in group}
    candidates = defaultdict(list)
    reason_counts = Counter()
    for index, note in enumerate(piano.notes):
        bar = min(int(note.start / bar_sec), bar_count - 1)
        chord = chords.get(bar)
        if chord is None:
            reason_counts["no_confident_chord"] += 1
            continue
        if (any(note.pitch % 12 in pcs for pcs in chord["pitch_classes"])
                or note.pitch % 12 in {(chord["root"] + step) % 12 for step in (2, 5)}):
            # Ninths and elevenths can be intentional color tones, not transcription errors.
            continue
        group = onset_members[index]
        if (note.end - note.start > beat_sec * 1.05 or quiet_velocity is None
                or note.velocity > quiet_velocity
                or len(group) < 3 or note.pitch == max(n.pitch for _, n in group)
                or index in protected or has_accompaniment_support(note, accompaniment, beat_sec)):
            reason_counts["protected_off_chord"] += 1
            continue
        # Weak generated chord note: short, quiet, inside a chord, unsupported by accompaniment.
        candidates[bar].append((index, note, chord))
    removed = []
    removed_indices = set()
    for bar, notes in candidates.items():
        # Keep the effect conservative even when one bar's chord estimate is imperfect.
        for index, note, chord in sorted(notes, key=lambda item: item[1].velocity)[:2]:
            removed_indices.add(index)
            removed.append({"bar": bar + 1, "pitch": note.pitch,
                            "start_sec": round(note.start, 4), "duration_sec": round(note.end - note.start, 4),
                            "velocity": note.velocity, "inferred_chord": chord["symbol"],
                            "chord_source": "audio" if bar in audio_chords else "midi"})
    result = copy.deepcopy(midi)
    result_piano = result.instruments[midi.instruments.index(piano)]
    result_piano.notes = [note for index, note in enumerate(result_piano.notes)
                          if index not in removed_indices]
    baseline_removed, baseline_details, dense_runs, baseline_decisions, baseline_skipped = strict_harmony_prune(
        result_piano.notes, beat_sec, bar_sec, profiles, audio_vectors, chords)
    result_piano.notes = [note for index, note in enumerate(result_piano.notes)
                          if index not in baseline_removed]
    removed.extend(baseline_details)
    strict_removed, strict_details, strict_runs, new_decisions, new_skipped = strict_harmony_prune(
        result_piano.notes, beat_sec, bar_sec, profiles, audio_vectors, chords,
        whole_song=True)
    result_piano.notes = [note for index, note in enumerate(result_piano.notes)
                          if index not in strict_removed]
    removed.extend(strict_details)
    strict_decisions = baseline_decisions + new_decisions
    strict_skipped_bars = sorted(set(baseline_skipped + new_skipped))
    output.parent.mkdir(parents=True, exist_ok=True)
    result.write(str(output))
    check = pretty_midi.PrettyMIDI(str(output))
    assert len(check.instruments) == len(midi.instruments)
    assert len(piano.notes) - len(result_piano.notes) == len(removed)
    audit = {"status": "complete", "input_sha256": sha256(source),
             "backing_sha256": sha256(backing_path),
             "input_audio_sha256": sha256(audio_path),
             "harmony_audio_source": audio_source,
             "harmony_audio_sha256": sha256(selected_audio) if selected_audio else None,
             "audio_read_error": audio_error,
             "output": str(output), "output_sha256": sha256(output),
             "basis": "audio plus guitar/bass MIDI" if selected_audio else "guitar/bass MIDI only",
             "generated_piano_notes_in": len(piano.notes), "generated_piano_notes_out": len(result_piano.notes),
             "chord_bars": len(chords), "audio_chord_bars": len(audio_chords),
             "midi_fallback_bars": len(set(midi_chords) - set(audio_chords)),
             "audio_alignment": alignment, "total_bars": bar_count,
             "quiet_velocity": quiet_velocity,
             "whole_song_harmony": True,
             "strict_runs": strict_runs, "dense_runs": dense_runs,
             "strict_skipped_bars_no_external_harmony": strict_skipped_bars,
             "strict_onset_decisions": strict_decisions,
             "protected_motif_notes": len(protected), "candidate_notes": sum(map(len, candidates.values())),
             "reason_counts": dict(reason_counts), "removed_notes": sorted(removed, key=lambda x: x["start_sec"]),
             "piano_only_output_verified": len(check.instruments) == 1}
    audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    chart_path.write_text("bar\tselected\tsource\taudio_chord\taudio_accepted\taudio_similarity\taudio_root_margin\taudio_midi_agreement\tmidi_chord\tmidi_similarity\tsource_tracks\n" + "\n".join(
        f"{row['bar']}\t{row['selected_chord'] or '-'}\t{row['source']}\t"
        f"{row['audio_chord'] or '-'}\t{int(row['audio_accepted'])}\t"
        f"{row['audio_similarity'] or '-'}\t{row['audio_root_margin'] or '-'}\t"
        f"{row['audio_midi_agreement'] or '-'}\t{row['chord'] or '-'}\t"
        f"{row['similarity'] or '-'}\t{','.join(row['source_tracks'])}" for row in chart) + "\n", encoding="utf-8")
    return audit


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()
