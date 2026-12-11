"""Rule-level tests for beat_fix.py: each beat fix and note fix on a small input built to need it (or not), plus
one end-to-end run of beat_fix.py with every option on a synthetic song with planted Beat This! errors.

    python -m pytest experiments/beat-fix/tests
"""
import json
import sys
from pathlib import Path

import mido
import numpy as np
import pretty_midi
import pytest

HERE = Path(__file__).resolve().parents[1]
ALIGN_DIR = HERE.parents[1] / "ml" / "beat_align"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ALIGN_DIR))
import beat_fix as BF  # noqa: E402

B = 0.5   # seconds per beat (120 bpm)


def even(n, period=B, start=0.0):
    return start + period * np.arange(n)


# ---------------------------------------------------------------- beat level

def test_fill_half_tempo_fills_a_run_of_double_intervals():
    beats = np.concatenate([even(20), 9.5 + 2 * B * np.arange(1, 6), 14.5 + B * np.arange(1, 20)])
    out, added = BF.fill_half_tempo(beats)
    assert added == 5
    assert np.allclose(np.diff(out), B)


def test_fill_half_tempo_leaves_a_single_long_interval():
    beats = np.concatenate([even(20), [9.5 + 2 * B], 10.5 + B * np.arange(1, 20)])
    out, added = BF.fill_half_tempo(beats)
    assert added == 0
    assert np.array_equal(out, beats)


def test_fill_half_intro_fills_an_intro_counted_at_half_tempo():
    intro = 2 * B * np.arange(6)                      # 5 intervals of 1.0 s
    body = intro[-1] + B * np.arange(1, 60)           # then 0.5 s
    out, filled = BF.fill_half_intro(np.concatenate([intro, body]))
    assert filled == 5
    assert np.allclose(np.diff(out), B)


def test_fill_half_intro_leaves_a_steady_song():
    beats = even(60)
    out, filled = BF.fill_half_intro(beats)
    assert filled == 0 and np.array_equal(out, beats)


def test_fix_fast_bursts_merges_a_double_speed_burst_in_a_slow_stretch():
    beats = list(even(10)) + [4.75] + list(even(10, start=5.0))      # one extra beat between 4.5 and 5.0
    out, fixes = BF.fix_fast_bursts(np.sort(beats))
    assert len(fixes) == 1 and fixes[0]["beats_before"] == 2 and fixes[0]["beats_after"] == 1
    assert np.allclose(np.diff(out), B)


def test_fix_fast_bursts_keeps_a_real_tempo_change():
    beats = np.concatenate([even(10), 4.5 + 0.25 * np.arange(1, 20)])   # stays fast: not a burst
    out, fixes = BF.fix_fast_bursts(beats)
    assert fixes == [] and np.array_equal(out, beats)


def test_fix_missed_beats_adds_the_skipped_beat():
    beats = np.delete(even(20), 10)
    out, fixes = BF.fix_missed_beats(beats)
    assert [f["beats_added"] for f in fixes] == [1]
    assert np.allclose(out, even(20))


def test_fix_missed_beats_needs_steady_beats_on_both_sides():
    beats = np.delete(even(20), 18)          # the gap is too close to the end
    out, fixes = BF.fix_missed_beats(beats)
    assert fixes == [] and len(out) == 19


def test_fix_short_beats_respaces_a_stray_beat():
    beats = np.sort(np.append(even(40), 10.06))
    out, fixes = BF.fix_short_beats(beats)
    assert len(fixes) == 1 and fixes[0]["beats_after"] == fixes[0]["beats_before"] - 1
    assert len(out) == 40
    assert np.all(np.diff(out) > 0.4)


def test_fix_short_beats_needs_enough_beats():
    beats = np.sort(np.append(even(10), 2.06))
    out, fixes = BF.fix_short_beats(beats)
    assert fixes == [] and np.array_equal(out, beats)


def test_fix_bar_counts_gives_an_odd_bar_four_beats():
    beats = np.sort(np.append(even(64), 16.25))            # bar 8 (16.0-18.0 s) holds 5 beats
    downbeats = even(16, 4 * B)
    out, fixes = BF.fix_bar_counts(beats, downbeats, 4)
    assert fixes == [{"start_s": 16.0, "beats_before": 5, "beats_after": 4}]
    assert np.allclose(out, even(64))


def test_fix_bar_counts_leaves_regular_bars():
    beats, downbeats = even(64), even(16, 4 * B)
    out, fixes = BF.fix_bar_counts(beats, downbeats, 4)
    assert fixes == [] and np.array_equal(out, beats)


def test_fix_double_runs_drops_every_other_beat_of_a_double_speed_stretch():
    fast = 20 * B + 0.25 * np.arange(1, 25)                # 24 beats at half the beat length
    beats = np.concatenate([even(21), fast, fast[-1] + B * np.arange(1, 30)])
    downbeats = [x for x in beats if abs((x / (4 * B)) - round(x / (4 * B))) < 1e-6]
    out, fixes = BF.fix_double_runs(beats, downbeats)
    assert len(fixes) == 1 and fixes[0]["beats_after"] * 2 == fixes[0]["beats_before"]
    assert np.allclose(np.diff(out), B)


def test_fix_held_bars_respaces_a_held_chord_to_whole_bars():
    beats = np.concatenate([even(24), 12.0 + (4.0 / 9) * np.arange(10), 16.0 + B * np.arange(1, 16)])
    crashes = [12.0, 16.0]
    key_onsets = [x for x in even(24)] + [16.0 + B * k for k in range(1, 16)]    # silence 12-16 s
    out, fixes = BF.fix_held_bars(np.unique(beats), crashes, key_onsets, 4)
    assert fixes == [{"start_s": 12.0, "end_s": 16.0, "beats_before": 9, "beats_after": 8}]
    assert np.allclose(out[(out >= 12.0) & (out <= 16.0)], 12.0 + B * np.arange(9))


def test_fix_held_bars_needs_silence_in_the_keyboard():
    beats = np.concatenate([even(24), 12.0 + (4.0 / 9) * np.arange(10), 16.0 + B * np.arange(1, 16)])
    out, fixes = BF.fix_held_bars(np.unique(beats), [12.0, 16.0], list(even(64)), 4)
    assert fixes == []


def test_fix_intro_beats_counts_back_to_the_first_note():
    wobble = [2.1, 2.35, 2.9]                                  # unsteady first beats
    beats = np.concatenate([wobble, 3.0 + B * np.arange(40)])
    onsets = [1.0] + list(3.0 + B * np.arange(40))
    out, fix = BF.fix_intro_beats(beats, onsets)
    assert fix is not None and fix["until_s"] == 3.0
    assert np.allclose(out[out < 3.0], [1.0, 1.5, 2.0, 2.5])


def test_fix_intro_beats_without_notes_before_the_stable_beats():
    beats = np.concatenate([[2.1, 2.35], 3.0 + B * np.arange(40)])
    out, fix = BF.fix_intro_beats(beats, list(3.0 + B * np.arange(40)))
    assert fix is None and np.array_equal(out, beats)


def test_fix_sparse_bars_rebuilds_a_held_stretch_from_its_downbeats():
    head = even(16)                                            # 0..7.5 s, steady
    sparse = [8.0, 10.0, 12.0, 14.0]                           # 2 bars held, Beat This! marks 4 beats
    tail = 14.0 + B * np.arange(1, 17)
    beats = np.concatenate([head, sparse, tail])
    downbeats = list(even(5, 4 * B)) + [10.0, 14.0] + list(14.0 + 4 * B * np.arange(1, 4))
    onsets = list(head) + [8.0] + list(tail)                   # chord held 8-14 s
    out, fixes = BF.fix_sparse_bars(beats, downbeats, onsets, 4)
    assert len(fixes) == 1 and fixes[0]["start_s"] == 8.0
    assert fixes[0]["beats_after"] == 4 * sum(fixes[0]["bars"])
    assert len(out) > len(beats)


def test_bar_consistency_and_majority_offset():
    beats = even(40)
    late = even(10, 4 * B, start=B)                            # every downbeat on the 2nd beat of a bar
    assert BF.majority_offset(beats, late, 4) == 3
    assert BF.downbeat_agreement(beats, late, 4, 3)[0] == 1.0
    assert BF.bar_consistency(beats, even(10, 4 * B), 4) == pytest.approx(1.0)


def test_signed_phase_shift():
    assert [BF._signed(s, 4) for s in range(4)] == [0, 1, 2, -1]


def test_strict_triplet_beats_needs_both_triplet_slots():
    positions = [0.0, 1 / 3, 2 / 3, 1.0, 1.5, 2.0, 2.33, 3.0]   # beat 0 full triplet, beat 1 8ths, beat 2 one slot
    chosen = BF.strict_triplet_beats(positions)
    assert 0 in chosen
    assert 1 not in chosen
    assert 2 not in chosen


def test_tempo_sections_split_at_a_tempo_change():
    beats = np.concatenate([even(33), 16.0 + 0.4 * np.arange(1, 33)])
    secs = BF.tempo_sections(beats, 4, 0)
    assert len(secs) >= 2


# ---------------------------------------------------------------- note level

def chords_midi(times, pitches=(60, 64, 67), length=0.2):
    m = pretty_midi.PrettyMIDI()
    p = pretty_midi.Instrument(0)
    for t in times:
        p.notes += [pretty_midi.Note(90, q, t, t + length) for q in pitches]
    m.instruments.append(p)
    return m


def test_find_runs_finds_evenly_spaced_chords():
    cells = np.array([0.1, 2.0, 3.9, 6.1, 8.0, 13.0])
    assert BF.find_runs(cells, [1, 2, 4]) == [(0, 4, 2)]


def test_fix_runs_puts_a_late_8th_run_on_the_grid():
    beats = even(16)
    late = [B / 2 * k + 0.04 for k in range(16)]               # 8ths, 40 ms late
    m = chords_midi(late)
    stats = BF.fix_runs(m, beats, 4, 4, 0)
    assert stats["runs"] >= 1 and stats["moved_chords"] == 16
    starts = sorted({round(n.start, 3) for n in m.instruments[0].notes})
    assert np.allclose(starts, [B / 2 * k for k in range(16)], atol=1e-3)


def test_fix_runs_with_too_few_chords():
    m = chords_midi([0.0, 0.5])
    assert BF.fix_runs(m, even(8), 4, 4, 0) == {"runs": 0, "moved_chords": 0}


def write_ticks(path, notes, tpb=480):
    """notes: [(start_tick, end_tick, pitch)] on channel 0."""
    mf = mido.MidiFile(ticks_per_beat=tpb)
    tr = mido.MidiTrack()
    ev = []
    for s, e, p in notes:
        ev += [(s, 1, mido.Message("note_on", note=p, velocity=90)), (e, 0, mido.Message("note_off", note=p))]
    prev = 0
    for t, _, m in sorted(ev, key=lambda x: (x[0], x[1])):
        tr.append(m.copy(time=t - prev))
        prev = t
    mf.tracks.append(tr)
    mf.save(str(path))


def read_ticks(path):
    return sorted((s, e, p) for _, notes, _ in BF._notes_by_track(mido.MidiFile(str(path))) for s, e, _, p, _ in notes)


def test_fix_ends_moves_an_end_one_16th_off_the_next_chord(tmp_path):
    write_ticks(tmp_path / "in.mid", [(0, 360, 60), (480, 960, 62)])        # ends a 16th before the next onset
    assert BF.fix_ends(str(tmp_path / "in.mid"), str(tmp_path / "out.mid")) == 1
    assert read_ticks(tmp_path / "out.mid")[0] == (0, 480, 60)


def test_fix_chord_ends_ends_a_chord_together(tmp_path):
    write_ticks(tmp_path / "in.mid", [(0, 480, 60), (0, 480, 64), (0, 360, 67), (960, 1440, 60)])
    assert BF.fix_chord_ends(str(tmp_path / "in.mid"), str(tmp_path / "out.mid")) == 1
    assert [e for s, e, p in read_ticks(tmp_path / "out.mid") if s == 0] == [480, 480, 480]


def test_fix_chord_ends_keeps_a_held_note(tmp_path):
    write_ticks(tmp_path / "in.mid", [(0, 1920, 48), (0, 480, 60), (480, 960, 62)])
    BF.fix_chord_ends(str(tmp_path / "in.mid"), str(tmp_path / "out.mid"))
    assert (0, 1920, 48) in read_ticks(tmp_path / "out.mid")


# ---------------------------------------------------------------- whole script

NB = 160


def synthetic_song(d, seed=0):
    """Piano 8th chords (one section 30 ms late), bass, kick/snare/hi-hat with a crash every 4 bars, and Beat This!
    beats with three planted errors: a double-speed burst at 30 s, a missed beat at 50 s, a stray beat at 65 s."""
    rng = np.random.default_rng(seed)
    keys = pretty_midi.PrettyMIDI(resolution=480)
    p = pretty_midi.Instrument(0, name="Piano")
    prog = [[48, 60, 64, 67], [45, 57, 60, 64], [41, 57, 60, 65], [43, 55, 59, 62]]
    for e in range(NB * 2):
        t = e * B / 2 + rng.normal(0, 0.012) + (0.03 if 40 <= e < 56 else 0)
        for q in (prog[(e // 8) % 4] if e % 2 == 0 else prog[(e // 8) % 4][1:]):
            p.notes.append(pretty_midi.Note(90, q, t, t + B / 2 - 0.02 + rng.normal(0, 0.01)))
    keys.instruments.append(p)
    keys.write(str(d / "keys.mid"))
    drums = pretty_midi.PrettyMIDI(resolution=480)
    dr = pretty_midi.Instrument(0, is_drum=True, name="Drums")
    for i in range(NB):
        t = i * B
        dr.notes += [pretty_midi.Note(100, 36 if i % 2 == 0 else 38, t, t + 0.1),
                     pretty_midi.Note(80, 42, t, t + 0.05), pretty_midi.Note(70, 42, t + B / 2, t + B / 2 + 0.05)]
        if i % 16 == 0:
            dr.notes.append(pretty_midi.Note(110, 49, t, t + 0.3))
    drums.instruments.append(dr)
    drums.write(str(d / "drums.mid"))
    other = pretty_midi.PrettyMIDI(resolution=480)
    other.instruments.append(pretty_midi.Instrument(33, name="Bass"))
    other.instruments[0].notes = [pretty_midi.Note(90, 36, i * B, i * B + 0.4) for i in range(NB)]
    other.write(str(d / "other.mid"))
    beats = list(np.arange(NB) * B + rng.normal(0, 0.008, NB))
    beats = beats[:60] + [beats[60] + B / 2] + beats[60:100] + beats[101:130] + [beats[130] + 0.06] + beats[130:]
    json.dump({"beats": sorted(float(x) for x in beats), "downbeats": [float(x) for x in np.arange(0, NB, 4) * B]},
              open(d / "beats.json", "w"))
    return sum(len(i.notes) for i in keys.instruments), sum(len(i.notes) for i in drums.instruments)


def run_main(monkeypatch, d, flags):
    monkeypatch.setattr(sys, "argv", ["beat_fix.py", "--keys", str(d / "keys.mid"), "--drums", str(d / "drums.mid"),
                                      "--other", str(d / "other.mid"), "--beats", str(d / "beats.json"),
                                      "--out-dir", str(d / "out"), "--name", "t", "--align-dir", str(ALIGN_DIR)]
                        + flags)
    BF.main()
    return json.load(open(d / "out" / "t - report.json"))


ALL = ["--crash-phase", "--tempo-gaps", "--short-beats", "--check-beats", "--triplets", "--keep-runs", "--late-runs",
       "--bass-anchor", "--all-variants", "--tempo-map", "--bar-shifts", "--late-fix", "--bass-late", "--bass-warp"]


def test_script_fixes_planted_beat_errors_and_keeps_every_note(tmp_path, monkeypatch):
    n_keys, n_drums = synthetic_song(tmp_path)
    rep = run_main(monkeypatch, tmp_path, ALL)

    assert [f["start_s"] for f in rep["fast_bursts"]] == [30.01]
    assert [f["beats_added"] for f in rep["missed_beats"]] == [1]
    assert [(f["beats_before"], f["beats_after"]) for f in rep["bar_counts"]] == [(5, 4)]
    assert rep["beats_fix"]["downbeat_on_barline_before"] < 0.6
    assert rep["beats_fix"]["downbeat_on_barline_after"] == 1.0
    assert all(c["kept"] for k, c in rep["beat_fix_checks"].items() if "kept" in c)

    outs = sorted((tmp_path / "out").glob("t - *.mid"))
    assert any(p.name.startswith("t - 9_") for p in outs) and any(p.name == "t - 1_current.mid" for p in outs)
    for p in outs:   # every version keeps every note
        assert [len(i.notes) for i in pretty_midi.PrettyMIDI(str(p)).instruments] == [n_keys, n_drums], p.name


def compound_song(d):
    """32 bars of 6/8 at dotted quarter 70, with Beat This! marking every 8th as a beat and a downbeat every 6
    (the case align.detect_compound reads as compound: 8th-level beats, 6 beats per bar)."""
    e8, n = 60 / (70 * 3), 6 * 32
    keys = pretty_midi.PrettyMIDI(resolution=480)
    p = pretty_midi.Instrument(0, name="Piano")
    prog = [[48, 60, 64, 67], [45, 57, 60, 64], [41, 57, 60, 65], [43, 55, 59, 62]]
    for e in range(n):
        ch = prog[(e // 12) % 4]
        p.notes += [pretty_midi.Note(90, q, e * e8, e * e8 + 0.9 * e8) for q in (ch if e % 3 == 0 else ch[1:])]
    keys.instruments.append(p)
    keys.write(str(d / "keys.mid"))
    drums = pretty_midi.PrettyMIDI(resolution=480)
    dr = pretty_midi.Instrument(0, is_drum=True, name="Drums")
    for e in range(n):
        t = e * e8
        dr.notes.append(pretty_midi.Note(70, 42, t, t + 0.05))
        if e % 6 in (0, 3):
            dr.notes.append(pretty_midi.Note(100, 36 if e % 6 == 0 else 38, t, t + 0.1))
        if e % 24 == 0:
            dr.notes.append(pretty_midi.Note(110, 49, t, t + 0.3))
    drums.instruments.append(dr)
    drums.write(str(d / "drums.mid"))
    other = pretty_midi.PrettyMIDI(resolution=480)
    other.instruments.append(pretty_midi.Instrument(33, name="Bass"))
    other.write(str(d / "other.mid"))
    json.dump({"beats": [e * e8 for e in range(n)], "downbeats": [e * e8 for e in range(0, n, 6)]},
              open(d / "beats.json", "w"))
    return len(p.notes), len(dr.notes)


def written(path):
    """(time signatures, bars up to the last note, notes per track) of a written MIDI file."""
    m = pretty_midi.PrettyMIDI(str(path))
    end = max(n.start for i in m.instruments for n in i.notes)
    return ({(t.numerator, t.denominator) for t in m.time_signature_changes},
            sum(1 for x in m.get_downbeats() if x <= end), [len(i.notes) for i in m.instruments])


def test_compound_as_4_writes_a_compound_song_in_4_4(tmp_path, monkeypatch):
    n_keys, n_drums = compound_song(tmp_path)
    rep = run_main(monkeypatch, tmp_path, ["--compound-as-4"])

    assert rep["compound_as_4"]["dotted_quarter_bpm"] == pytest.approx(70.0, abs=0.5)
    out = tmp_path / "out"
    # align.py as the pipeline runs it: 32 bars of 6/8
    assert written(out / "t - 1_current.mid") == ({(6, 8)}, 32, [n_keys, n_drums])
    # --compound-as-4: two 6/8 bars become one 4/4 bar, every note kept
    assert written(next(out.glob("t - 6_*.mid"))) == ({(4, 4)}, 16, [n_keys, n_drums])


def test_compound_as_4_leaves_a_4_4_song(tmp_path, monkeypatch):
    n_keys, n_drums = synthetic_song(tmp_path, seed=1)
    rep = run_main(monkeypatch, tmp_path, ["--compound-as-4"])
    assert "compound_as_4" not in rep
    assert rep["beats_fix"]["beats_per_bar"] == 4
    ts, _, notes = written(next((tmp_path / "out").glob("t - 6_*.mid")))
    assert ts == {(4, 4)} and notes == [n_keys, n_drums]
