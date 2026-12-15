from pathlib import Path
import sys

import pretty_midi
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from chord_symbols import estimate_chords, printed_symbol
from publish_scores import gp5_score


def song(bars, bpm=120):
    """Each bar is 4/4 (2 s at 120 BPM) and lists (pitches, start beat, beats)."""
    midi = pretty_midi.PrettyMIDI(initial_tempo=bpm)
    midi.time_signature_changes.append(pretty_midi.TimeSignature(4, 4, 0))
    track = pretty_midi.Instrument(29)
    beat = 60 / bpm
    for index, events in enumerate(bars):
        for pitches, at, length in events:
            start = (index * 4 + at) * beat
            track.notes.extend(pretty_midi.Note(90, p, start, start + length * beat) for p in pitches)
    midi.instruments.append(track)
    return midi


def whole(*pitches):
    return [(pitches, 0, 4)]


def names(chords):
    return {bar: [name for _, name in found] for bar, found in chords.items()}


def test_common_chords_are_named():
    midi = song([whole(48, 60, 64, 67), whole(45, 60, 64, 69), whole(43, 59, 62, 65, 67),
                 whole(40, 47, 52)])
    assert names(estimate_chords(midi)) == {0: ["C"], 1: ["Am"], 2: ["G7"], 3: ["E"]}


@pytest.mark.parametrize("root,suffix,expected", [
    ("F", "5", "F"), ("Gb", "5", "Gb"), ("Db", "5", "Db"), ("F#", "5", "F#"),
    ("B", "m7b5", "Bm7b5"), ("F", "7", "F7"), ("Bb", "m7", "Bbm7"),
])
def test_only_bare_fifths_are_shortened(root, suffix, expected):
    assert printed_symbol(root, suffix) == expected


def test_two_chords_in_one_bar_are_placed_on_each_half():
    midi = song([[((48, 60, 64, 67), 0, 2), ((43, 59, 62, 67), 2, 2)]])
    assert estimate_chords(midi) == {0: [(0.0, "C"), (0.5, "G")]}


def test_halves_on_the_same_root_get_one_name():
    # C5 power chord, then a C major triad: one chord to a player
    midi = song([[((48, 55, 60), 0, 2), ((48, 60, 64, 67), 2, 2)]])
    found = names(estimate_chords(midi))
    assert list(found) == [0] and len(found[0]) == 1 and found[0][0].startswith("C")


def test_unclear_bar_stays_blank():
    midi = song([whole(*range(60, 72)), whole(60), whole(48, 60, 64, 67)])
    assert names(estimate_chords(midi)) == {2: ["C"]}


def test_flat_key_uses_flat_names():
    midi = song([whole(46, 58, 62, 65), whole(51, 58, 63, 67)])
    assert names(estimate_chords(midi)) == {0: ["Bb"], 1: ["Eb"]}




def test_gp5_keeps_chord_names(tmp_path):
    guitarpro = pytest.importorskip("guitarpro")
    source, target = tmp_path / "in.gp5", tmp_path / "out.gp5"
    from guitarpro import models
    tune = models.Song()
    measure = tune.tracks[0].measures[0]
    measure.voices[0].beats.append(models.Beat(measure.voices[0], start=measure.start))
    guitarpro.write(tune, str(source))
    gp5_score(source, target, [("Guitar", 29)], chords={0: [(0.0, "Am7")]}, score_bars=1)
    beat = guitarpro.parse(str(target)).tracks[0].measures[0].voices[0].beats[0]
    assert beat.effect.chord.name == "Am7"


def test_gp5_with_other_bar_count_gets_no_chords(tmp_path):
    guitarpro = pytest.importorskip("guitarpro")
    source, target = tmp_path / "in.gp5", tmp_path / "out.gp5"
    from guitarpro import models
    tune = models.Song()
    measure = tune.tracks[0].measures[0]
    measure.voices[0].beats.append(models.Beat(measure.voices[0], start=measure.start))
    guitarpro.write(tune, str(source))
    gp5_score(source, target, [("Guitar", 29)], chords={0: [(0.0, "C")]}, score_bars=9)
    beat = guitarpro.parse(str(target)).tracks[0].measures[0].voices[0].beats[0]
    assert beat.effect.chord is None


def tab(tmp_path, bars, meters=None):
    """A one-track GP5 with `bars` bars (meters: per-bar (numerator, denominator))."""
    guitarpro = pytest.importorskip("guitarpro")
    from guitarpro import models
    tune = models.Song()
    track = tune.tracks[0]
    for _ in range(bars - 1):
        header = models.MeasureHeader()
        tune.addMeasureHeader(header)
        track.measures.append(models.Measure(track, header))
    for index, (header, measure) in enumerate(zip(tune.measureHeaders, track.measures)):
        header.number = index + 1
        header.start = 960 + index * 3840
        if meters:
            header.timeSignature.numerator = meters[index][0]
            header.timeSignature.denominator = models.Duration(meters[index][1])
        measure.voices[0].beats.append(models.Beat(measure.voices[0], start=header.start))
    source = tmp_path / "in.gp5"
    guitarpro.write(tune, str(source))
    return guitarpro, source


def chord_names(guitarpro, path):
    return [beat.effect.chord.name if beat.effect.chord else None
            for measure in guitarpro.parse(str(path)).tracks[0].measures for beat in measure.voices[0].beats]


def test_tab_that_ends_before_the_score_keeps_its_chords(tmp_path):
    # the guitar stops 3 bars before the drums: its bars are still the score's first bars
    guitarpro, source = tab(tmp_path, 4)
    target = tmp_path / "out.gp5"
    gp5_score(source, target, [("Guitar", 29)], chords={0: [(0.0, "C")], 3: [(0.0, "G")], 5: [(0.0, "F")]},
              score_bars=7, score_meters=[(4, 4)] * 7)
    assert chord_names(guitarpro, target) == ["C", None, None, "G"]


def test_tab_with_other_meters_gets_no_chords(tmp_path):
    guitarpro, source = tab(tmp_path, 3, meters=[(4, 4), (3, 4), (4, 4)])
    target = tmp_path / "out.gp5"
    gp5_score(source, target, [("Guitar", 29)], chords={0: [(0.0, "C")]}, score_bars=3, score_meters=[(4, 4)] * 3)
    assert chord_names(guitarpro, target) == [None] * 3


def test_tab_longer_than_the_score_gets_no_chords(tmp_path):
    guitarpro, source = tab(tmp_path, 4)
    target = tmp_path / "out.gp5"
    gp5_score(source, target, [("Guitar", 29)], chords={0: [(0.0, "C")]}, score_bars=2, score_meters=[(4, 4)] * 2)
    assert chord_names(guitarpro, target) == [None] * 4


def test_score_bar_meters_follow_meter_changes():
    import pretty_midi
    from publish_scores import score_bar_meters
    score = pretty_midi.PrettyMIDI(initial_tempo=120.0)  # one beat = 0.5 s
    score.time_signature_changes = [pretty_midi.TimeSignature(3, 4, 0.0), pretty_midi.TimeSignature(4, 4, 3.0)]
    track = pretty_midi.Instrument(0)
    track.notes.append(pretty_midi.Note(90, 60, 0.0, 6.9))
    score.instruments.append(track)
    assert score_bar_meters(score) == [(3, 4), (3, 4), (4, 4), (4, 4)]
