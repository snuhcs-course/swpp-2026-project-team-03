from pathlib import Path
import sys

import pretty_midi
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from generated_rests import apply  # noqa: E402
from unified import rest_generated, transcribed_instruments  # noqa: E402

BAR = 2.0  # 120 bpm, 4/4


def track(program, bars, *, drum=False, name=""):
    """One note at the start of each listed bar (0-based)."""
    inst = pretty_midi.Instrument(program, is_drum=drum, name=name)
    inst.notes = [pretty_midi.Note(100, 36 if drum else 60, b * BAR, b * BAR + 0.5) for b in bars]
    return inst


def reference(tracks, bars=4):
    midi = pretty_midi.PrettyMIDI(initial_tempo=120)
    midi.time_signature_changes = [pretty_midi.TimeSignature(4, 4, 0)]
    midi.instruments = list(tracks)
    # keep the song length at `bars` bars even when the last bars are silent
    midi.instruments.append(pretty_midi.Instrument(0, name="end"))
    midi.instruments[-1].notes = [pretty_midi.Note(1, 21, bars * BAR - 0.01, bars * BAR)]
    return midi


def generated_piano(tmp_path, notes):
    midi = pretty_midi.PrettyMIDI(initial_tempo=120)
    inst = pretty_midi.Instrument(0, name="generated piano")
    inst.notes = [pretty_midi.Note(90, 64, s, e) for s, e in notes]
    midi.instruments.append(inst)
    path = tmp_path / "piano.mid"
    midi.write(str(path))
    return path


def notes_of(path):
    return [(round(n.start, 3), round(n.end, 3)) for i in pretty_midi.PrettyMIDI(str(path)).instruments
            for n in i.notes]


def test_three_instruments_rest_bars_with_one_or_no_player(tmp_path):
    band = [track(25, [0, 1, 2]), track(33, [0, 2]), track(0, [0, 1], drum=True)]
    # bar 1: three play, bar 2: guitar+drums, bar 3: guitar+bass, bar 4: nobody
    ref = reference(band)
    source = generated_piano(tmp_path, [(b * BAR, b * BAR + 1) for b in range(4)])
    out = tmp_path / "out.mid"
    report = apply(band, ref, source, out)
    assert report["status"] == "applied"
    assert report["rest_bars"] == [4]
    assert notes_of(out) == [(0, 1), (2, 3), (4, 5)]


def test_one_player_bar_rests_and_held_note_is_cut_at_the_barline(tmp_path):
    band = [track(25, [0, 1, 2]), track(33, [0, 2]), track(0, [0, 2], drum=True)]
    # bar 2: guitar only
    ref = reference(band, bars=3)
    source = generated_piano(tmp_path, [(0, 3.5), (2.5, 3.0), (4, 5)])
    out = tmp_path / "out.mid"
    report = apply(band, ref, source, out)
    assert report["rest_bars"] == [2]
    assert report["dropped_notes"] == 1 and report["cut_notes"] == 1
    assert notes_of(out) == [(0, 2), (4, 5)]


def test_held_transcribed_note_counts_as_playing():
    band = [track(25, [0, 1]), track(33, [0]), track(0, [0, 1], drum=True)]
    band[1].notes[0].end = 2 * BAR  # bass holds through bar 2
    from generated_rests import bar_starts, rest_bars
    assert rest_bars(band, bar_starts(reference(list(band), bars=2), 2 * BAR)) == []


def test_fewer_than_three_instruments_leaves_the_part_unchanged(tmp_path):
    band = [track(25, [1, 2]), track(33, [2])]
    # bar 1 and bar 4 are silent, but with two instruments the rule is off
    ref = reference(band)
    source = generated_piano(tmp_path, [(b * BAR, b * BAR + 1) for b in range(4)])
    out = tmp_path / "out.mid"
    report = apply(band, ref, source, out)
    assert report["status"] == "not_applied" and report["rest_bars"] == []
    assert len(notes_of(out)) == 4


def test_part_is_kept_when_every_note_would_be_removed(tmp_path):
    band = [track(25, [0, 1]), track(33, [0, 1]), track(0, [0, 1], drum=True)]
    ref = reference(band)
    source = generated_piano(tmp_path, [(6.2, 7)])  # only in the silent bar 4
    out = tmp_path / "out.mid"
    report = apply(band, ref, source, out)
    assert report["status"] == "kept_all_rest"
    assert notes_of(out) == [(6.2, 7)]


def test_two_split_guitars_count_as_two_instruments(tmp_path):
    aligned = pretty_midi.PrettyMIDI()
    aligned.instruments = [track(25, [0], name="guitar"), track(0, [0], drum=True)]
    split = pretty_midi.PrettyMIDI()
    split.instruments = [track(29, [0], name="lead"), track(25, [0], name="rhythm")]
    path = tmp_path / "skyline_lead_rhythm.mid"
    split.write(str(path))
    assert len(transcribed_instruments(aligned, tmp_path / "missing.mid")) == 2
    assert [i.name for i in transcribed_instruments(aligned, path)] == ["", "lead", "rhythm"]


def test_every_transcribed_part_counts_even_if_not_in_the_score():
    aligned = pretty_midi.PrettyMIDI()
    aligned.instruments = [track(25, [0], name="guitar"), track(33, [0], name="bass"),
                           track(0, [0], drum=True, name="drums"), pretty_midi.Instrument(0, name="empty")]
    names = [i.name for i in transcribed_instruments(aligned, Path("none.mid"))]
    assert names == ["guitar", "bass", "drums"]


def test_duplicate_last_downbeat_does_not_loop_forever(monkeypatch):
    from generated_rests import bar_starts
    ref = pretty_midi.PrettyMIDI()
    monkeypatch.setattr(ref, "get_downbeats", lambda: [0.0, 2.0, 2.0])
    starts = bar_starts(ref, 9.0)
    assert starts[0] == 0.0 and starts[-1] >= 9.0 and len(starts) < 10


@pytest.mark.parametrize("failure", ("raises", "invalid_output"))
def test_rest_error_keeps_the_normalized_part(tmp_path, monkeypatch, failure):
    import generated_rests

    band = [track(25, [0]), track(33, [0]), track(0, [0], drum=True)]
    source = generated_piano(tmp_path, [(0, 1), (6.2, 7)])
    out = tmp_path / "rests" / "piano.mid"

    def broken(_band, _ref, _source, output):
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"partial MIDI")
        if failure == "raises":
            raise ValueError("bad bars")
        return {"status": "applied"}

    monkeypatch.setattr(generated_rests, "apply", broken)
    report = rest_generated(band, reference(band), source, out)
    assert report["status"] == "error"
    assert out.read_bytes() == source.read_bytes()
