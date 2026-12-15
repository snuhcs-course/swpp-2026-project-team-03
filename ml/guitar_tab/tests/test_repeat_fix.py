"""repeat_fix.py unit tests on small synthetic songs (120 BPM 4/4: a sixteenth is 0.125 s, a bar 2 s).

Written with Claude (AI); reviewed by Soobin Jo.
"""
import sys
from pathlib import Path

import pretty_midi

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import repeat_fix  # noqa: E402

S = 0.125                  # sixteenth
BAR = 16 * S
RIFF = [64, 67, 69, 67, 64, 62, 64, 67]        # eighth notes, slots 0, 2, ..., 14


def midi(*insts):
    pm = pretty_midi.PrettyMIDI(initial_tempo=120)
    pm.time_signature_changes = [pretty_midi.TimeSignature(4, 4, 0)]
    pm.instruments.extend(insts)
    return pm


def inst(name, program, notes):
    i = pretty_midi.Instrument(program=program, name=name)
    i.notes = [pretty_midi.Note(velocity=90, pitch=p, start=a, end=b) for p, a, b in notes]
    return i


def riff_bar(b, pitches=RIFF):
    return [(p, b * BAR + 2 * i * S, b * BAR + 2 * (i + 1) * S) for i, p in enumerate(pitches)]


def lead_by_bar(pm, n_bars):
    lead = next(i for i in pm.instruments if "lead" in i.name.lower())
    out = [dict() for _ in range(n_bars)]
    for n in lead.notes:
        b, k = divmod(int(round(n.start / S)), 16)
        if b < n_bars:
            out[b][k] = max(out[b].get(k, 0), n.pitch)
    return out


def song(n_bars, chord_bars=(), keyboard=None, lead_override=None):
    """A riff repeated n_bars times. In chord_bars the other guitar strikes C5 (72) over the riff's A4 (69) on
    beat 3, and skyline (as in skyline_tab.split_and_clean) puts the C5 in the lead."""
    riff, chords, lead, rhythm = [], [], [], []
    for b in range(n_bars):
        riff += riff_bar(b)
        notes = riff_bar(b)
        if b in chord_bars:
            t = b * BAR + 4 * S
            chords += [(72, t, t + 2 * S), (57, t, t + 2 * S)]
            notes[2] = (72, t, t + 2 * S)
            rhythm += [(69, t, t + 2 * S), (57, t, t + 2 * S)]
        lead += notes
    if lead_override:
        lead = lead_override(lead)
    parts = [inst("guitar", 29, riff + chords)]
    if keyboard:
        parts.append(inst("piano", 0, keyboard))
    aligned = midi(*parts)
    sky = midi(inst("Guitar 1 (lead)", 29, lead), inst("Guitar 2 (rhythm)", 29, rhythm))
    return aligned, sky


def test_chord_tone_in_one_repeat_goes_back_to_the_riff_note():
    aligned, sky = song(8, chord_bars={2})
    assert lead_by_bar(sky, 8)[2][4] == 72
    out, rep = repeat_fix.fix_midi(aligned, sky)
    assert lead_by_bar(out, 8)[2][4] == 69
    assert rep["bars_changed"] == 1
    assert all(lead_by_bar(out, 8)[b] == lead_by_bar(sky, 8)[b] for b in range(8) if b != 2)


def test_strummed_song_is_left_alone():
    chords, lead, rhythm = [], [], []
    for b in range(8):
        for k in range(0, 16, 4):
            t = b * BAR + k * S
            ps = [52, 59, 64, 67] if b % 2 else [50, 57, 62, 66]
            chords += [(p, t, t + 4 * S) for p in ps]
            lead.append((ps[-1], t, t + 4 * S))
            rhythm += [(p, t, t + 4 * S) for p in ps[:-1]]
    aligned = midi(inst("guitar", 25, chords))
    sky = midi(inst("Guitar 1 (lead)", 29, lead), inst("Guitar 2 (rhythm)", 29, rhythm))
    out, rep = repeat_fix.fix_midi(aligned, sky)
    assert rep["bars_changed"] == 0
    assert lead_by_bar(out, 8) == lead_by_bar(sky, 8)


def test_keyboard_doubling_the_riff_outvotes_a_chord_tone_struck_in_every_bar():
    # the chord is in every repeat, so the guitar alone would vote for C5; the keyboard plays the riff an octave up
    keyboard = [(p + 12, a, b) for bar in range(8) for p, a, b in riff_bar(bar)]
    aligned, sky = song(8, chord_bars=set(range(8)), keyboard=keyboard)
    assert all(bar[4] == 72 for bar in lead_by_bar(sky, 8))
    out, rep = repeat_fix.fix_midi(aligned, sky)
    assert all(bar[4] == 69 for bar in lead_by_bar(out, 8))
    assert rep["keyboard_reselect"] == list(range(1, 9))


def test_bar_where_only_the_keyboard_caught_the_riff_is_filled():
    # bar 8: the guitar transcription has only two chords, the keyboard has the riff
    keyboard = riff_bar(8)
    aligned, sky = song(8, keyboard=keyboard)
    t0, t1 = 8 * BAR, 8 * BAR + 8 * S
    extra = [(p, t, t + 8 * S) for t in (t0, t1) for p in (52, 59, 64)]
    aligned.instruments[0].notes += [pretty_midi.Note(90, p, a, b) for p, a, b in extra]
    sky.instruments[0].notes += [pretty_midi.Note(90, 64, t, t + 8 * S) for t in (t0, t1)]
    sky.instruments[1].notes += [pretty_midi.Note(90, p, t, t + 8 * S) for t in (t0, t1) for p in (52, 59)]
    out, rep = repeat_fix.fix_midi(aligned, sky)
    assert rep["keyboard_filled"] == [9]
    assert [lead_by_bar(out, 9)[8][k] for k in range(0, 16, 2)] == RIFF


def test_untouched_double_stop_keeps_its_lower_note():
    def add_double_stop(lead):
        p, a, b = lead[1]                                 # bar 0, slot 2
        return lead + [(p - 3, a, b)]
    aligned, sky = song(8, chord_bars={2}, lead_override=add_double_stop)
    out, _ = repeat_fix.fix_midi(aligned, sky)
    lead = next(i for i in out.instruments if "lead" in i.name.lower())
    assert sorted(n.pitch for n in lead.notes if abs(n.start - 2 * S) < 1e-6) == [64, 67]


def test_skips_without_lead_or_with_several_tempos():
    aligned, sky = song(8, chord_bars={2})
    one = midi(inst("Guitar", 29, riff_bar(0)))
    assert repeat_fix.fix_midi(aligned, one)[1]["skipped"].startswith("no lead")
    two = pretty_midi.PrettyMIDI(initial_tempo=120)
    two._tick_scales.append((two.time_to_tick(8.0), 60.0 / (90 * two.resolution)))
    two._update_tick_to_time(two.time_to_tick(20.0))
    two.instruments = aligned.instruments
    assert repeat_fix.fix_midi(two, sky)[1]["skipped"] == "several tempos or meters"


def test_fix_writes_the_corrected_file(tmp_path):
    aligned, sky = song(8, chord_bars={2})
    aligned.write(str(tmp_path / "aligned.mid"))
    sky.write(str(tmp_path / "sky.mid"))
    rep = repeat_fix.fix(tmp_path / "aligned.mid", tmp_path / "sky.mid", tmp_path / "out" / "fixed.mid")
    assert rep["bars_changed"] == 1
    assert lead_by_bar(pretty_midi.PrettyMIDI(str(tmp_path / "out" / "fixed.mid")), 8)[2][4] == 69


def _non_riff_song_with_triplets(n_bars=20):
    """Review case: no repeated riff, one bar of sixteenth triplets (under 5% of the notes are off the grid)."""
    pitches = [62, 71, 65, 74, 60, 69, 67, 72, 64, 70, 61, 75, 66, 73, 63, 68]
    lead = [(pitches[(3 * b + i) % 16], b * BAR + 2 * i * S, b * BAR + 2 * (i + 1) * S)
            for b in range(n_bars) for i in range(8)]
    third = 2 * S / 3
    lead += [(70 - i, n_bars * BAR + i * third, n_bars * BAR + (i + 1) * third) for i in range(6)]
    return midi(inst("guitar", 29, lead)), midi(inst("Guitar 1 (lead)", 29, lead), inst("Guitar 2 (rhythm)", 29, []))


def _notes(pm):
    return sorted((i.name, round(n.start, 4), round(n.end, 4), n.pitch, n.velocity)
                  for i in pm.instruments for n in i.notes)


def test_bars_without_a_change_keep_their_notes_exactly():
    aligned, sky = _non_riff_song_with_triplets()
    out, rep = repeat_fix.fix_midi(aligned, sky)
    assert "skipped" not in rep and rep["bars_changed"] == 0
    assert rep["off_grid_bars"] == [21]
    assert _notes(out) == _notes(sky)


def test_triplet_fill_between_riff_bars_is_not_overwritten():
    aligned, sky = song(30, chord_bars={2})                   # 12 triplet notes stay under the 5% song limit
    third = 2 * S / 3
    fill = [(76 - i, 5 * BAR + i * third, 5 * BAR + (i + 1) * third) for i in range(12)]
    for pm in (aligned, sky):
        g = pm.instruments[0]
        g.notes = [n for n in g.notes if not 5 * BAR - 1e-6 <= n.start < 6 * BAR - 1e-6]
        g.notes += [pretty_midi.Note(90, p, a, b) for p, a, b in fill]
    out, rep = repeat_fix.fix_midi(aligned, sky)
    assert lead_by_bar(out, 8)[2][4] == 69                     # the chord tone is still corrected
    lead = next(i for i in out.instruments if "lead" in i.name.lower())
    got = sorted((round(n.start, 4), n.pitch) for n in lead.notes if 5 * BAR - 1e-6 <= n.start < 6 * BAR - 1e-6)
    assert got == sorted((round(a, 4), p) for p, a, _ in fill)
    assert 6 in rep["off_grid_bars"]


def test_chord_fix_reports_the_chord_of_each_corrected_slot():
    A, C, G = (45, 52, 57), (48, 55, 60), (43, 50, 55)
    prog = [A, A, A, C, C, C, G, G]                            # one chord per eighth
    late = [A, A, A, A, C, C, C, G]                            # bar 4: C and G struck one eighth late
    riff, rhythm = [], []
    for b in range(8):
        riff += riff_bar(b)
        for e, ch in enumerate(late if b == 3 else prog):
            t = b * BAR + 2 * e * S
            rhythm += [(p, t, t + 2 * S) for p in ch]
    aligned = midi(inst("guitar", 29, riff + rhythm))
    sky = midi(inst("Guitar 1 (lead)", 29, riff), inst("Guitar 2 (rhythm)", 29, rhythm))
    _, rep = repeat_fix.fix_midi(aligned, sky)
    assert rep["chord_fixes"] == [{"bar": 4, "slots_to": ["6:C", "12:G"]}]
