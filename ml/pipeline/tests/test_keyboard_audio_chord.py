"""Small MIDI and WAV contract checks for the selected keyboard arrangement."""

from pathlib import Path
import sys

import numpy as np
import pretty_midi
import soundfile as sf

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(PIPELINE / "keyboard_arrangement"))

from audio_chord import arrange  # noqa: E402
import audio_chord  # noqa: E402
from audio_chords import audio_bounds, classify  # noqa: E402
from note_limits import ALLOWED  # noqa: E402
from unified import (KEYBOARD_PROGRAMS, keyboard_only, merge_stem_midis,
                     mix_keyboard_stem, replace_keyboard, transcription_family)  # noqa: E402

ALIGNMENT = {"bpm": 120, "beat_times": [i * 0.5 for i in range(40)],
             "beat_period": 0.5, "beat_offset": 0}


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
    audio = tmp_path / "keyboard.wav"
    sf.write(str(audio), np.zeros((22050, 2), dtype="float32"), 11025)
    arrange(tmp_path / "merged.mid", tmp_path / "merged.mid", audio, 2.0,
            tmp_path / "reduced.mid", ALIGNMENT)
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
    arrangement_audio = tmp_path / "arrangement.wav"
    sf.write(str(arrangement_audio), np.zeros((4 * 11025, 2), dtype="float32"), 11025)
    report = arrange(keyboard_raw, keyboard_aligned, arrangement_audio, 4.0, arranged,
                     ALIGNMENT)
    notes = pretty_midi.PrettyMIDI(str(arranged)).instruments
    assert len(notes) == 1 and notes[0].program == 0 and notes[0].notes
    assert report["output"]["max_simultaneous_notes"] <= 10
    assert report["audio_sha256"] and report["audio_chord_chart"]

    final = tmp_path / "with_strings.mid"
    replace_keyboard(aligned, arranged, final)
    tracks = pretty_midi.PrettyMIDI(str(final)).instruments
    assert sorted(track.program for track in tracks) == [0, 33]


def test_empty_keyboard_allows_generation(tmp_path):
    empty = pretty_midi.PrettyMIDI()
    source = tmp_path / "empty.mid"
    empty.write(str(source))
    audio = tmp_path / "empty.wav"
    sf.write(str(audio), np.zeros((11025, 2), dtype="float32"), 11025)
    arranged = tmp_path / "arranged.mid"
    report = arrange(source, source, audio, 10.0, arranged, ALIGNMENT)
    assert report["candidate_notes"] == 0
    assert report["audio_chord_chart"] == []
    assert not pretty_midi.PrettyMIDI(str(arranged)).instruments


def test_audio_chord_classifier_requires_a_clear_root():
    triad = np.zeros(12, dtype="float32")
    triad[[0, 4, 7]] = [1.0, 0.8, 0.7]
    candidates, symbol, similarity, margin = classify(triad)
    assert symbol == "C"
    assert {0, 4, 7} <= candidates[0]
    assert similarity >= 0.70 and margin >= 0.045
    assert classify(np.zeros(12, dtype="float32"))[1] is None


def test_audio_prior_removes_only_unsupported_short_nonchord_notes(tmp_path, monkeypatch):
    real_infer = audio_chord.audio_chords.infer
    midi = pretty_midi.PrettyMIDI(initial_tempo=120)
    piano = pretty_midi.Instrument(0)
    piano.notes = [pretty_midi.Note(90, pitch, start, start + 0.8)
                   for start in (0.0, 2.0, 4.0, 6.0) for pitch in (60, 64, 67)]
    pad = pretty_midi.Instrument(88)
    pad.notes = [pretty_midi.Note(70, pitch, start, start + 0.1)
                 for start, pitch in ((0.3, 66), (4.3, 68))]
    midi.instruments = [piano, pad]
    source = tmp_path / "source.mid"
    midi.write(str(source))
    audio = tmp_path / "audio.wav"
    sf.write(str(audio), np.zeros((8 * 11025, 2), dtype="float32"), 11025)

    seen_bounds = []
    def c_major(_path, bounds):
        seen_bounds.extend(bounds)
        return ({bar: (frozenset((0, 4, 7)),) for bar in range(len(bounds) - 1)},
                [{"bar": bar + 1, "symbol": "C"} for bar in range(len(bounds) - 1)])

    monkeypatch.setattr(audio_chord.audio_chords, "infer", c_major)
    shifted = {"bpm": 120, "beat_times": [0.5 + i * 0.5 for i in range(40)],
               "beat_period": 0.5, "beat_offset": 0}
    guided = arrange(source, source, audio, 8.0, tmp_path / "guided.mid", shifted)
    assert np.isclose(seen_bounds[0], 0.5)
    assert np.isclose(seen_bounds[1], 2.5)
    assert guided["weak_audio_off_chord_removed"] == {"synth_pad": 2}
    assert guided["audio_chord_bars"] > 0

    monkeypatch.setattr(audio_chord.audio_chords, "infer", lambda _p, _b: ({}, []))
    fallback = arrange(source, source, audio, 8.0, tmp_path / "fallback.mid", ALIGNMENT)
    assert fallback["weak_audio_off_chord_removed"] == {}

    def unavailable(_path, _bounds):
        raise ValueError("Audio is too short for chord estimation")

    monkeypatch.setattr(audio_chord.audio_chords, "infer", unavailable)
    unavailable_report = arrange(source, source, audio, 8.0,
                                 tmp_path / "unavailable.mid", ALIGNMENT)
    assert unavailable_report["audio_chord_bars"] == 0
    assert unavailable_report["midi_fallback_bars"] > 0
    assert unavailable_report["audio_chord_error"].startswith("ValueError:")
    assert unavailable_report["weak_audio_off_chord_removed"] == {}
    assert pretty_midi.PrettyMIDI(str(tmp_path / "unavailable.mid")).instruments

    monkeypatch.setattr(audio_chord.audio_chords, "infer", real_infer)
    missing_report = arrange(source, source, tmp_path / "missing.wav", 8.0,
                             tmp_path / "missing_audio.mid", ALIGNMENT)
    assert missing_report["audio_sha256"] is None
    assert missing_report["audio_chord_bars"] == 0
    assert pretty_midi.PrettyMIDI(str(tmp_path / "missing_audio.mid")).instruments

    no_map_report = arrange(source, source, audio, 8.0,
                            tmp_path / "no_map.mid", {})
    assert no_map_report["audio_chord_bars"] == 0
    assert "beat map" in no_map_report["audio_chord_error"]


def test_audio_bar_bounds_follow_original_beat_times():
    alignment = {"bpm": 120, "beat_times": [0.4, 0.9, 1.41, 1.93, 2.46, 3.0],
                 "beat_period": 0.5, "beat_offset": 1,
                 "intro_bars": [3]}
    assert np.allclose(audio_bounds([0, 0.5, 1, 2, 3], alignment),
                       [-0.1, 0.4, 0.9, 1.93, 3.0])
    assert np.allclose(audio_bounds([0, 1.5, 3],
                                    {**alignment, "beat_offset": 0}),
                       [0.4, 1.93, 3.5])


def test_audio_bar_bounds_use_dotted_quarter_beats_in_compound_meter():
    alignment = {"bpm": 60, "meter": "12/8", "beat_times": [0.5 + i for i in range(12)],
                 "beat_period": 1.0, "beat_offset": 0}
    # The aligned MIDI tempo is 90 quarter notes/minute, but Beat This! has
    # four dotted-quarter beats per bar at 60 beats/minute.
    assert np.allclose(audio_bounds([0, 4, 8], alignment), [0.5, 4.5, 8.5])
