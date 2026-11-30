"""Small MIDI and WAV contract checks for the selected keyboard arrangement."""

from pathlib import Path
import sys

import numpy as np
import pretty_midi
import soundfile as sf

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(PIPELINE / "keyboard_arrangement"))

from soft_chord import arrange  # noqa: E402
from note_limits import ALLOWED  # noqa: E402
from unified import (KEYBOARD_PROGRAMS, keyboard_only, merge_stem_midis,
                     mix_keyboard_stem, replace_keyboard, transcription_family)  # noqa: E402


def test_all_requested_labels_reach_the_arranger(tmp_path):
    assert KEYBOARD_PROGRAMS == frozenset(ALLOWED)
    labeled = pretty_midi.PrettyMIDI()
    for program in KEYBOARD_PROGRAMS:
        track = pretty_midi.Instrument(program)
        track.notes = [pretty_midi.Note(90, 60, 0.0, 1.0)]
        labeled.instruments.append(track)
        assert transcription_family(track) == "piano"
    source = tmp_path / "piano.mid"
    labeled.write(str(source))
    merged = merge_stem_midis({"piano": source}, tmp_path / "merged.mid",
                              ("piano",), keyboard_labels=True)
    assert {track.program for track in merged.instruments} == KEYBOARD_PROGRAMS


def test_other_gm_keyboard_programs_are_arranged_and_replaced(tmp_path):
    labeled = pretty_midi.PrettyMIDI()
    for program in (0, 4, 17, 50):
        track = pretty_midi.Instrument(program)
        track.notes.append(pretty_midi.Note(90, 60 + program % 12, 0.0, 1.0))
        labeled.instruments.append(track)
        assert transcription_family(track) == "piano"
    source = tmp_path / "source.mid"
    labeled.write(str(source))
    merged = merge_stem_midis({"piano": source}, tmp_path / "merged.mid",
                              ("piano",), keyboard_labels=True)
    assert {track.program for track in merged.instruments} == {0, 16, 50}
    arrange(tmp_path / "merged.mid", tmp_path / "merged.mid", 2.0,
            tmp_path / "reduced.mid")
    raw = tmp_path / "keyboard.mid"
    keyboard_only(source, raw)
    assert {track.program for track in pretty_midi.PrettyMIDI(str(raw)).instruments} == {0, 16, 50}
    arranged = pretty_midi.PrettyMIDI()
    arranged.instruments.append(pretty_midi.Instrument(0))
    arranged.instruments[0].notes.append(pretty_midi.Note(90, 64, 0.0, 1.0))
    arranged_path = tmp_path / "arranged.mid"
    arranged.write(str(arranged_path))
    output = tmp_path / "output.mid"
    replace_keyboard(source, arranged_path, output)
    assert [track.program for track in pretty_midi.PrettyMIDI(str(output)).instruments] == [0]


def test_keyboard_mix_and_selected_reduction(tmp_path):
    piano_wav, other_wav = tmp_path / "piano.wav", tmp_path / "other.wav"
    sf.write(str(piano_wav), np.full((8000, 2), 0.25, dtype="float32"), 8000, subtype="FLOAT")
    sf.write(str(other_wav), np.full((8000, 2), 0.5, dtype="float32"), 8000, subtype="FLOAT")
    combined = tmp_path / "combined.wav"
    mix_keyboard_stem(piano_wav, other_wav, combined)
    audio, rate = sf.read(str(combined), dtype="float32", always_2d=True)
    assert rate == 8000 and audio.shape == (8000, 2)
    assert np.allclose(audio, 0.75)

    band = pretty_midi.PrettyMIDI(initial_tempo=120)
    for program, pitch in ((0, 60), (80, 72), (88, 67), (33, 40)):
        track = pretty_midi.Instrument(program, name=str(program))
        track.notes = [pretty_midi.Note(90, pitch, start, start + 0.75)
                       for start in (0.0, 1.0, 2.0, 3.0)]
        band.instruments.append(track)
    raw, aligned = tmp_path / "band_raw.mid", tmp_path / "band_aligned.mid"
    band.write(str(raw))
    band.write(str(aligned))
    keyboard_raw, keyboard_aligned = tmp_path / "keyboard_raw.mid", tmp_path / "keyboard_aligned.mid"
    keyboard_only(raw, keyboard_raw)
    keyboard_only(aligned, keyboard_aligned)
    assert {track.program for track in pretty_midi.PrettyMIDI(str(keyboard_raw)).instruments} == {0, 80, 88}

    arranged = tmp_path / "arranged.mid"
    report = arrange(keyboard_raw, keyboard_aligned, 4.0, arranged)
    notes = pretty_midi.PrettyMIDI(str(arranged)).instruments
    assert len(notes) == 1 and notes[0].program == 0 and notes[0].notes
    assert report["output"]["max_simultaneous_notes"] <= 10

    final = tmp_path / "with_strings.mid"
    replace_keyboard(aligned, arranged, final)
    tracks = pretty_midi.PrettyMIDI(str(final)).instruments
    assert sorted(track.program for track in tracks) == [0, 33]


def test_empty_keyboard_allows_generation(tmp_path):
    empty = pretty_midi.PrettyMIDI()
    source = tmp_path / "empty.mid"
    empty.write(str(source))
    arranged = tmp_path / "arranged.mid"
    report = arrange(source, source, 10.0, arranged)
    assert report["candidate_notes"] == 0
    assert not pretty_midi.PrettyMIDI(str(arranged)).instruments
