"""Generated piano is pruned from independent harmony and remains usable without it."""
import sys
from pathlib import Path

import numpy as np
import pretty_midi
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import generated_piano_harmony as harmony  # noqa: E402


def midi_with(*tracks):
    score = pretty_midi.PrettyMIDI(initial_tempo=120)
    score.time_signature_changes.append(pretty_midi.TimeSignature(4, 4, 0))
    score.instruments.extend(tracks)
    return score


def note(pitch, start, duration=0.8, velocity=90):
    return pretty_midi.Note(velocity, pitch, start, start + duration)


def test_whole_song_removes_loud_repeated_chromatic_piano_notes(tmp_path, monkeypatch):
    piano = pretty_midi.Instrument(0, name="Piano")
    for start in (0, 1, 2, 3):
        piano.notes.extend(note(pitch, start, velocity=127 if pitch == 65 else 90)
                           for pitch in (59, 61, 63, 65, 66))
    guitar = pretty_midi.Instrument(26, name="original guitar")
    bass = pretty_midi.Instrument(33, name="original bass")
    for start in (0, 1, 2, 3):
        guitar.notes.extend((note(59, start), note(63, start), note(66, start)))
        bass.notes.append(note(47, start))
    source, backing, output = (tmp_path / name for name in ("generated.mid", "backing.mid", "guided.mid"))
    midi_with(piano).write(str(source))
    midi_with(guitar, bass).write(str(backing))
    audio = tmp_path / "audio.wav"
    audio.write_bytes(b"audio is mocked")
    chord = {"symbol": "B", "root": 11, "similarity": 1.0, "root_margin": 1.0,
             "pitch_classes": [frozenset((11, 3, 6))]}

    def audio_prior(_path, bars, _bar_sec, _profiles):
        chart = [{"bar": bar + 1, "audio_chord": "B", "audio_accepted": True,
                  "audio_similarity": 1.0, "audio_root_margin": 1.0,
                  "audio_midi_agreement": 1.0} for bar in range(bars)]
        vector = np.zeros(12)
        vector[list(chord["pitch_classes"][0])] = 1.0
        return ({bar: chord for bar in range(bars)}, chart,
                {bar: vector for bar in range(bars)}, {"mean_chroma_agreement": 1.0})

    monkeypatch.setattr(harmony, "infer_audio_bars", audio_prior)
    original_hash = harmony.sha256(source)
    report = harmony.process(source, backing, audio, output,
                             tmp_path / "guided.json", tmp_path / "guided.chords.tsv")
    kept = pretty_midi.PrettyMIDI(str(output)).instruments[0].notes
    assert report["status"] == "complete"
    assert report["generated_piano_notes_out"] < len(piano.notes)
    assert all(item.pitch in (59, 63, 66) for item in kept)
    assert len(kept) == 12
    assert harmony.sha256(source) == original_hash


def test_missing_independent_backing_preserves_generated_piano(tmp_path):
    piano = pretty_midi.Instrument(0, name="Piano")
    piano.notes = [note(59, 0), note(60, 0), note(63, 0)]
    guitar = pretty_midi.Instrument(26, name="original guitar")
    guitar.notes = [note(59, 0)]
    source, backing, output = (tmp_path / name for name in ("generated.mid", "backing.mid", "guided.mid"))
    midi_with(piano).write(str(source))
    midi_with(guitar).write(str(backing))
    report = harmony.process(source, backing, tmp_path / "unused.wav", output,
                             tmp_path / "guided.json", tmp_path / "guided.chords.tsv")
    assert report["status"] == "skipped"
    assert [(n.pitch, n.start, n.end) for n in pretty_midi.PrettyMIDI(str(output)).instruments[0].notes] == [
        (n.pitch, n.start, n.end) for n in pretty_midi.PrettyMIDI(str(source)).instruments[0].notes]


def test_unreadable_upload_uses_separated_wav_then_midi_only(tmp_path, monkeypatch):
    piano = pretty_midi.Instrument(0, name="Piano")
    piano.notes = [note(pitch, 0) for pitch in (59, 63, 65, 66)]
    guitar = pretty_midi.Instrument(26, name="guitar")
    guitar.notes = [note(59, 0), note(63, 0), note(66, 0)]
    bass = pretty_midi.Instrument(33, name="bass")
    bass.notes = [note(47, 0)]
    source, backing, output = (tmp_path / name for name in ("generated.mid", "backing.mid", "guided.mid"))
    midi_with(piano).write(str(source))
    midi_with(guitar, bass).write(str(backing))
    original, separated = tmp_path / "upload.mp3", tmp_path / "no_vocals.wav"
    original.write_bytes(b"unreadable audio fixture")
    separated.write_bytes(b"wav fixture")
    calls = []

    def infer(path, bars, _bar_sec, _profiles):
        calls.append(path)
        if path == original:
            raise OSError("unsupported audio")
        return {}, [], {}, {"mean_chroma_agreement": 0.4}

    monkeypatch.setattr(harmony, "infer_audio_bars", infer)
    report = harmony.process(source, backing, original, output,
                             tmp_path / "guided.json", tmp_path / "guided.tsv", separated)
    assert calls == [original, separated]
    assert report["harmony_audio_source"] == "no_vocals"
    assert report["audio_read_error"] == "OSError"
    assert output.is_file()

    def unreadable(*_args):
        raise OSError("unsupported audio")

    monkeypatch.setattr(harmony, "infer_audio_bars", unreadable)
    report = harmony.process(source, backing, original, output,
                             tmp_path / "guided.json", tmp_path / "guided.tsv", separated)
    assert report["harmony_audio_source"] == "midi_only"
    assert report["status"] == "complete"
    assert output.is_file()


@pytest.mark.parametrize("mismatch", ("meter", "tempo"))
def test_mismatched_backing_bar_grid_preserves_generated_piano(tmp_path, mismatch):
    piano = pretty_midi.Instrument(0, name="Piano")
    piano.notes = [note(59, 0), note(65, 0)]
    guitar = pretty_midi.Instrument(26, name="guitar")
    guitar.notes = [note(59, 0)]
    bass = pretty_midi.Instrument(33, name="bass")
    bass.notes = [note(47, 0)]
    source, backing, output = (tmp_path / name for name in ("generated.mid", "backing.mid", "guided.mid"))
    midi_with(piano).write(str(source))
    inconsistent = midi_with(guitar, bass)
    if mismatch == "meter":
        inconsistent.time_signature_changes = [pretty_midi.TimeSignature(3, 4, 0)]
    else:
        inconsistent = pretty_midi.PrettyMIDI(initial_tempo=100)
        inconsistent.time_signature_changes = [pretty_midi.TimeSignature(4, 4, 0)]
        inconsistent.instruments.extend((guitar, bass))
    inconsistent.write(str(backing))
    report = harmony.process(source, backing, tmp_path / "unused.wav", output,
                             tmp_path / "guided.json", tmp_path / "guided.tsv")
    assert report["reason"] == "unsupported_bar_grid"
    assert len(pretty_midi.PrettyMIDI(str(output)).instruments[0].notes) == len(piano.notes)
