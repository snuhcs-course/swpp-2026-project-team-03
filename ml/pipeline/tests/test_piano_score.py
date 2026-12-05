"""Two-hand keyboard notation: arrangement and MSCX post-processing (no MuseScore needed)."""

from fractions import Fraction
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

import pretty_midi

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import piano_score
import publish_scores
from piano_score import (MAX_LEFT, MAX_RIGHT, Note, add_chord_symbols, add_ottavas, arrange, block_chords,
                         join_hands, section_clefs, thin)


def keyboard(notes, tempo=120.0):
    """notes: (pitch, start_beat, end_beat) on one keyboard track."""
    score = pretty_midi.PrettyMIDI(initial_tempo=tempo)
    score.time_signature_changes = [pretty_midi.TimeSignature(4, 4, 0)]
    track = pretty_midi.Instrument(program=0, name="piano: piano")
    beat = 60.0 / tempo
    for pitch, start, end in notes:
        track.notes.append(pretty_midi.Note(90, pitch, start * beat, end * beat))
    score.instruments.append(track)
    return score


def test_bass_and_melody_go_to_their_own_hands():
    notes = []
    for beat in range(8):
        notes += [(36 + (beat % 2) * 7, beat, beat + 1),          # bass C2/G2
                  (72, beat, beat + 1), (76, beat, beat + 1), (79, beat, beat + 1)]  # C major on top
    hands, stats = arrange(keyboard(notes))
    upper, lower = hands.instruments
    assert (upper.name, lower.name) == ("Upper", "Lower")
    assert (upper.program, lower.program) == (piano_score.RIGHT_PROGRAM, piano_score.LEFT_PROGRAM)
    assert {n.pitch for n in upper.notes} == {72, 76, 79}
    assert {n.pitch for n in lower.notes} == {36, 43}
    assert stats["right_notes"] + stats["left_notes"] == len(notes)


def test_hands_never_exceed_their_note_caps():
    cluster = [(p, 0, 1) for p in (40, 45, 50, 55, 60, 64, 67, 72, 76, 79, 84)]
    hands, _ = arrange(keyboard(cluster))
    upper, lower = hands.instruments
    assert len(upper.notes) <= MAX_RIGHT
    assert len(lower.notes) <= MAX_LEFT
    assert max(n.pitch for n in lower.notes) < min(n.pitch for n in upper.notes)


def test_block_chords_share_one_end_and_close_small_gaps():
    step = 120
    hand = [Note(0, 300, 60, 90), Note(0, 480, 64, 90),   # same onset, different lengths
            Note(600, 900, 62, 90),                       # next onset after a 1-step gap
            Note(2400, 2520, 65, 90)]                     # far away: the gap stays a rest
    out = sorted(block_chords(hand, step), key=lambda n: (n.start, n.pitch))
    first = [n for n in out if n.start == 0]
    assert {n.end for n in first} == {600}  # longest note (480) extended over the short gap to 600
    second = next(n for n in out if n.start == 600)
    assert second.end == 900                # 1500 ticks to the next onset: not closed


def test_thin_keeps_outer_notes_and_new_pitch_classes():
    chord = [Note(0, 480, p, 90) for p in (60, 64, 67, 72, 76)]  # C E G C E
    kept = sorted(n.pitch for n in thin(chord, 3))
    assert kept[0] == 60 and kept[-1] == 76
    assert len(kept) == 3 and {p % 12 for p in kept} == {0, 4, 7}


def test_thin_does_not_take_a_pitch_class_twice_while_a_new_one_is_left():
    chord = [Note(0, 480, p, 90) for p in (36, 43, 52, 64, 72)]  # C2 G2 E3 E4 C5
    kept = sorted(n.pitch for n in thin(chord, 4))
    assert kept == [36, 43, 64, 72]  # G2 kept, not a second E


def test_tempo_and_meter_changes_keep_their_ticks():
    score = pretty_midi.PrettyMIDI(resolution=480, initial_tempo=100.0)
    # tempo 100 -> 150 at tick 1440; 3/4, then 4/4 from tick 2880 (two 3/4 bars later)
    score._tick_scales = [(0, 60.0 / (100.0 * 480)), (1440, 60.0 / (150.0 * 480))]
    score._update_tick_to_time(10000)
    score.time_signature_changes = [pretty_midi.TimeSignature(3, 4, 0.0),
                                    pretty_midi.TimeSignature(4, 4, score.tick_to_time(2880))]
    track = pretty_midi.Instrument(program=0)
    for tick in (0, 1440, 2880, 4800, 6720):
        track.notes.append(pretty_midi.Note(90, 72, score.tick_to_time(tick), score.tick_to_time(tick + 480)))
    score.instruments.append(track)
    hands, _ = arrange(score)
    assert [hands.time_to_tick(ts.time) for ts in hands.time_signature_changes] == [0, 2880]
    assert sorted(hands.time_to_tick(n.start) for n in hands.instruments[0].notes) == [0, 1440, 2880, 4800, 6720]
    assert list(hands.get_tempo_changes()[1].round(3)) == [100.0, 150.0]


def mscx(parts_pitches, measures=6, kind="quarter"):
    """A MuseScore 3 file with one single-staff part per entry of parts_pitches
    (pitches[bar] = list of quarter-note pitches; [] = whole rest)."""
    root = ET.Element("museScore", version="3.01")
    score = ET.SubElement(root, "Score")
    for i, _ in enumerate(parts_pitches, start=1):
        part = ET.SubElement(score, "Part")
        staff = ET.SubElement(part, "Staff", id=str(i))
        ET.SubElement(ET.SubElement(staff, "StaffType", group="pitched"), "name").text = "stdNormal"
        ET.SubElement(part, "trackName").text = f"hand {i}"
        instrument = ET.SubElement(part, "Instrument")
        ET.SubElement(instrument, "longName").text = f"hand {i}"
        ET.SubElement(instrument, "clef").text = "G"
        channel = ET.SubElement(instrument, "Channel")
        ET.SubElement(channel, "program", value="73")
    for i, bars in enumerate(parts_pitches, start=1):
        body = ET.SubElement(score, "Staff", id=str(i))
        for b in range(measures):
            measure = ET.SubElement(body, "Measure")
            voice = ET.SubElement(measure, "voice")
            if b == 0:
                clef = ET.SubElement(voice, "Clef")
                ET.SubElement(clef, "concertClefType").text = "G"
                sig = ET.SubElement(voice, "TimeSig")
                ET.SubElement(sig, "sigN").text = "4"
                ET.SubElement(sig, "sigD").text = "4"
            pitches = bars[b] if b < len(bars) else []
            if not pitches:
                rest = ET.SubElement(voice, "Rest")
                ET.SubElement(rest, "durationType").text = "measure"
                continue
            for pitch in pitches:
                chord = ET.SubElement(voice, "Chord")
                ET.SubElement(chord, "durationType").text = kind
                note = ET.SubElement(chord, "Note")
                ET.SubElement(note, "pitch").text = str(pitch)
    return ET.ElementTree(root)


def test_join_hands_makes_one_grand_staff_without_clef_changes():
    doc = mscx([[[72] * 4] * 6, [[48] * 4] * 6])
    right, left = join_hands(doc)
    score = doc.getroot().find("Score")
    parts = score.findall("Part")
    assert len(parts) == 1
    staves = parts[0].findall("Staff")
    assert [s.get("id") for s in staves] == [right, left] == ["1", "2"]
    assert staves[0].find("bracket") is not None
    assert staves[1].findtext("defaultClef") == "F"
    assert parts[0].find("Instrument").findtext("longName") == "Piano"
    assert parts[0].find("Instrument").find("clef") is None
    assert not list(score.iter("Clef"))  # import clefs removed, nothing in another register


def test_left_hand_gets_treble_clef_only_for_long_high_sections():
    high, low = [67] * 4, [43] * 4
    body = mscx([[low, high, high, high, high, low]], measures=6).getroot().find("Score").findall("Staff")[0]
    assert section_clefs(body, "F", 4) == 2
    clefs = [(i, c.findtext("concertClefType")) for i, m in enumerate(body.findall("Measure"))
             for c in m.iter("Clef") if c.findtext("concertClefType") in "GF"]
    assert (1, "G") in clefs and (5, "F") in clefs
    short = mscx([[low, high, high, low, low, low]], measures=6).getroot().find("Score").findall("Staff")[0]
    assert section_clefs(short, "F", 4) == 0


def test_long_high_runs_go_under_an_8va_line_and_are_written_lower():
    doc = mscx([[[72] * 4, [91, 93, 91, 89], [91] * 4, [72] * 4]], measures=4)
    assert add_ottavas(doc, "1") == 1
    body = doc.getroot().find("Score").findall("Staff")[0]
    second = body.findall("Measure")[1].find("voice")
    assert second[0].tag == "Spanner" and second[0].get("type") == "Ottava"
    assert second[0].find("Ottava").findtext("subtype") == "8va"
    assert [int(n.findtext("pitch")) for n in second.iter("Note")] == [79, 81, 79, 77]
    third_bar = body.findall("Measure")[2].find("voice")
    assert [int(n.findtext("pitch")) for n in third_bar.iter("Note")] == [79] * 4
    end = body.findall("Measure")[3].find("voice")[0]
    assert end.tag == "Spanner" and end.find("prev") is not None
    assert end.find("prev/location/measures").text == "-2"


def test_a_short_high_note_keeps_its_ledger_lines():
    doc = mscx([[[72, 72, 91, 72, 72, 72, 72, 72]]], measures=1, kind="eighth")
    assert add_ottavas(doc, "1") == 0  # one eighth note is not worth an 8va bracket
    assert 91 in [int(n.findtext("pitch")) for n in doc.getroot().iter("Note")]


def test_keyboard_pdf_falls_back_to_musescore_import(tmp_path, monkeypatch):
    def broken(*args, **kwargs):
        raise ValueError("no hands")
    calls = []
    monkeypatch.setattr(piano_score, "piano_notation", broken)
    def fake_import(source, target, musescore, force=False):
        calls.append((source, target, force))
        target.write_text("<museScore/>")
    monkeypatch.setattr(publish_scores, "musescore_score", fake_import)
    source, target = tmp_path / "piano.mid", tmp_path / "piano_render.mscx"
    source.write_bytes(b"MThd")
    publish_scores.keyboard_notation(source, target, "musescore3")
    assert calls == [(source, target, True)]
    publish_scores.keyboard_notation(source, target, "musescore3")  # same MIDI: no new attempt
    assert len(calls) == 1
    source.write_bytes(b"MThd changed")
    publish_scores.keyboard_notation(source, target, "musescore3")
    assert len(calls) == 2


def test_a_musescore_crash_is_not_cached_as_a_fallback(tmp_path, monkeypatch):
    attempts = []
    def killed(*args, **kwargs):
        attempts.append(1)
        raise subprocess.CalledProcessError(-9, ["musescore3"])
    monkeypatch.setattr(piano_score, "piano_notation", killed)
    monkeypatch.setattr(publish_scores, "musescore_score",
                        lambda source, target, musescore, force=False: target.write_text("<museScore/>"))
    source, target = tmp_path / "piano.mid", tmp_path / "piano_render.mscx"
    source.write_bytes(b"MThd")
    publish_scores.keyboard_notation(source, target, "musescore3")
    publish_scores.keyboard_notation(source, target, "musescore3")  # retried, not skipped
    assert len(attempts) == 2


def test_keyboard_pdf_without_piano_score_deployed_uses_musescore_import(tmp_path, monkeypatch):
    # /data/pipeline updated with publish_scores.py but not piano_score.py: draw the old way, do not fail
    monkeypatch.setitem(sys.modules, "piano_score", None)  # makes `import piano_score` raise ImportError
    calls = []
    def fake_import(source, target, musescore, force=False):
        calls.append(force)
        target.write_text("<museScore/>")
    monkeypatch.setattr(publish_scores, "musescore_score", fake_import)
    source, target = tmp_path / "piano.mid", tmp_path / "piano_render.mscx"
    source.write_bytes(b"MThd")
    publish_scores.keyboard_notation(source, target, "musescore3")
    assert calls == [False] and target.is_file()
    assert not (tmp_path / "piano_render.mscx.source_sha256").exists()  # no fallback remembered


def band(path):
    """Guitar, two keyboard tracks and drums, as in full_band_render.mid."""
    score = pretty_midi.PrettyMIDI(initial_tempo=120.0)
    score.time_signature_changes = [pretty_midi.TimeSignature(4, 4, 0)]
    for program, name, drum, pitches in ((26, "guitar", False, (52, 55)), (0, "piano: piano", False, (36, 72, 76)),
                                         (16, "piano: organ", False, (43, 79)), (0, "drums: drums", True, (36,))):
        track = pretty_midi.Instrument(program=program, name=name, is_drum=drum)
        for beat in range(8):
            track.notes += [pretty_midi.Note(90, p, beat * 0.5, beat * 0.5 + 0.5) for p in pitches]
        score.instruments.append(track)
    score.write(str(path))


def fake_musescore(cmd, **kwargs):
    """`musescore -o x.mscx y.mid`: one single-staff part per MIDI track."""
    target, source = Path(cmd[-2]), Path(cmd[-1])
    tracks = [t for t in pretty_midi.PrettyMIDI(str(source)).instruments if t.notes]
    mscx([[sorted({n.pitch for n in t.notes})[:4]] * 2 for t in tracks], measures=2).write(target)
    return subprocess.CompletedProcess(cmd, 0)


def test_band_score_draws_the_keyboards_as_one_two_hand_grand_staff(tmp_path, monkeypatch):
    monkeypatch.setattr(publish_scores.subprocess, "run", fake_musescore)
    source, target = tmp_path / "full_band_render.mid", tmp_path / "full_band_render.mscx"
    band(source)
    publish_scores.band_notation(source, target, "musescore3")
    parts = ET.parse(target).getroot().find("Score").findall("Part")
    assert [p.findtext("Instrument/longName") for p in parts] == ["Electric Guitar", "Piano", "Drum Set"]
    assert [len(p.findall("Staff")) for p in parts] == [1, 2, 1]
    assert target.with_suffix(".mscx.source_sha256").read_text().strip().endswith(" two-hand-2 band-3")
    assert not list(tmp_path.glob("*_hands.*"))  # temporary files removed


def test_band_score_is_imported_without_automatic_clef_changes(tmp_path, monkeypatch):
    calls = []
    def run(cmd, **kwargs):
        if "-M" in cmd:
            calls.append(Path(cmd[cmd.index("-M") + 1]).read_text())
        return fake_musescore(cmd, **kwargs)
    monkeypatch.setattr(publish_scores.subprocess, "run", run)
    source, target = tmp_path / "full_band_render.mid", tmp_path / "full_band_render.mscx"
    band(source)
    publish_scores.band_notation(source, target, "musescore3")
    assert calls and "<ClefChanges>false</ClefChanges>" in calls[0]
    assert not list(tmp_path.glob("*_import.xml"))  # options file removed


def test_band_guitar_and_bass_keep_one_octave_clef(tmp_path):
    doc = mscx([[[64] * 4] * 2, [[40] * 4] * 2, [[72] * 4] * 2], measures=2)
    score = doc.getroot().find("Score")
    for body in score.findall("Staff"):
        for measure in body.findall("Measure"):
            measure.find("voice").insert(0, piano_score._clef("F"))  # MuseScore's own changes
    guitar = pretty_midi.Instrument(29, name="Guitar")
    bass = pretty_midi.Instrument(33, name="Bass")
    piano = pretty_midi.Instrument(0, name="Piano")
    assert publish_scores.fretted_clefs(doc, score.findall("Part"), [guitar, bass, piano]) == 2
    for body, part, clef in zip(score.findall("Staff"), score.findall("Part"), ["G8vb", "F8vb"]):
        clefs = [(i, c.findtext("concertClefType")) for i, m in enumerate(body.findall("Measure"))
                 for c in m.iter("Clef")]
        assert clefs == [(0, clef)] and part.findtext("Staff/defaultClef") == clef
    piano_body = score.findall("Staff")[2]
    assert len(list(piano_body.iter("Clef"))) == 3  # other parts are left alone


def recording_musescore(seen):
    def run(cmd, **kwargs):
        seen.append(pretty_midi.PrettyMIDI(cmd[-1]))
        return fake_musescore(cmd, **kwargs)
    return run


def test_band_score_keeps_the_keyboard_tracks_when_the_hands_fail(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(publish_scores.subprocess, "run", recording_musescore(seen))
    def broken(*args, **kwargs):
        raise ValueError("no hands")
    monkeypatch.setattr(piano_score, "arrange", broken)
    source, target = tmp_path / "full_band_render.mid", tmp_path / "full_band_render.mscx"
    band(source)
    publish_scores.band_notation(source, target, "musescore3")
    parts = ET.parse(target).getroot().find("Score").findall("Part")
    assert [p.findtext("Instrument/longName") for p in parts] == ["Electric Guitar", "Piano", "Organ", "Drum Set"]
    assert [t.name for t in seen[0].instruments] == ["guitar", "piano: piano", "piano: organ", "drums: drums"]
    assert target.with_suffix(".mscx.source_sha256").read_text().strip().endswith(" band-3")  # not a fallback


def test_one_failing_band_step_keeps_the_other_fixes(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(publish_scores.subprocess, "run", recording_musescore(seen))
    def broken(*args, **kwargs):
        raise ValueError("broken step")
    monkeypatch.setattr(piano_score, "one_voice", broken)
    monkeypatch.setattr(publish_scores, "hide_lower_drum_rests", broken)
    source, target = tmp_path / "full_band_render.mid", tmp_path / "full_band_render.mscx"
    band(source)
    publish_scores.band_notation(source, target, "musescore3")
    assert [t.name for t in seen[0].instruments] == ["guitar", "Upper", "Lower", "drums: drums"]  # hands still joined
    parts = ET.parse(target).getroot().find("Score").findall("Part")
    assert [p.findtext("Instrument/longName") for p in parts] == ["Electric Guitar", "Piano", "Drum Set"]
    assert target.with_suffix(".mscx.source_sha256").read_text().strip().endswith(" band-3")


def test_band_score_falls_back_to_the_old_import_when_joining_the_hands_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(publish_scores.subprocess, "run", fake_musescore)
    def broken(*args, **kwargs):
        raise ValueError("cannot join")
    monkeypatch.setattr(piano_score, "join_hands", broken)
    source, target = tmp_path / "full_band_render.mid", tmp_path / "full_band_render.mscx"
    band(source)
    publish_scores.band_notation(source, target, "musescore3")
    parts = ET.parse(target).getroot().find("Score").findall("Part")
    assert [p.findtext("Instrument/longName") for p in parts] == ["Electric Guitar", "Piano", "Organ", "Drum Set"]
    assert target.with_suffix(".mscx.source_sha256").read_text().strip().endswith(" band-3 fallback")


def test_band_score_hands_ignore_the_clef_changes_musescore_adds(tmp_path, monkeypatch):
    # the band import runs without the -M options file, so MuseScore may change clefs on the hands
    def clefs_everywhere(cmd, **kwargs):
        fake_musescore(cmd, **kwargs)
        doc = ET.parse(cmd[-2])
        for measure in doc.getroot().iter("Measure"):
            clef = ET.Element("Clef")
            ET.SubElement(clef, "concertClefType").text = "F8vb"
            measure.find("voice").insert(0, clef)
        doc.write(cmd[-2])
        return subprocess.CompletedProcess(cmd, 0)
    monkeypatch.setattr(publish_scores.subprocess, "run", clefs_everywhere)
    source, target = tmp_path / "full_band_render.mid", tmp_path / "full_band_render.mscx"
    band(source)
    publish_scores.band_notation(source, target, "musescore3")
    score = ET.parse(target).getroot().find("Score")
    piano = next(p for p in score.findall("Part") if len(p.findall("Staff")) == 2)
    for staff_id in (s.get("id") for s in piano.findall("Staff")):
        body = next(b for b in score.findall("Staff") if b.get("id") == staff_id)
        assert not list(body.iter("Clef"))  # only section_clefs() may add clefs; nothing is high or low here
    guitar = score.findall("Staff")[0]
    assert list(guitar.iter("Clef"))  # other parts keep what MuseScore wrote


def harmony_times(body):
    """[(bar, position in the bar, root)] of one staff, following <location> moves."""
    out = []
    for bar, measure in enumerate(body.findall("Measure")):
        t = Fraction(0)
        for element in measure.find("voice"):
            if element.tag == "location":
                t += Fraction(element.findtext("fractions") or "0")
            elif element.tag == "Harmony":
                out.append((bar, t, element.findtext("root")))
            elif element.tag in ("Chord", "Rest") and not piano_score._is_grace(element):
                t += piano_score._length(element, Fraction(1))
    return out


def harmonies(body):
    """[(bar, index of the note or rest it sits on, root, name)] of one staff."""
    out = []
    for bar, measure in enumerate(body.findall("Measure")):
        index = 0
        pending = []
        for element in measure.find("voice"):
            if element.tag == "Harmony":
                pending.append((element.findtext("root"), element.findtext("name")))
            elif element.tag in ("Chord", "Rest"):
                out += [(bar, index, root, name) for root, name in pending]
                pending = []
                index += 1
    return out


def test_chord_names_go_on_the_note_at_their_position():
    doc = mscx([[[72] * 4, [74] * 4], [[48] * 4, [50] * 4]], measures=2)
    written = add_chord_symbols(doc, ("1", "2"), {0: [(0.0, "C"), (0.5, "Am7")], 1: [(0.25, "F#m"), (0.75, "Bb")]})
    assert written == 4
    right, left = doc.getroot().find("Score").findall("Staff")
    # C = tpc 14, A = 17, F# = 13 + 7, Bb = 19 - 7
    assert harmonies(right) == [(0, 0, "14", None), (0, 2, "17", "m7"), (1, 1, "20", "m"), (1, 3, "12", None)]
    assert harmonies(left) == []


def test_a_chord_under_a_held_note_stays_on_the_top_staff_or_is_left_out():
    doc = mscx([[[72, 72]], [[48] * 4]], measures=1, kind="half")  # right: two half notes
    right, left = doc.getroot().find("Score").findall("Staff")
    for chord in left.iter("Chord"):
        chord.find("durationType").text = "quarter"
    written = add_chord_symbols(doc, ("1", "2"), {0: [(0.25, "G")]})
    # the left hand plays on beat 2, so the chord is moved there on the right hand's staff
    assert written == 1 and harmonies(left) == []
    assert harmony_times(right) == [(0, Fraction(1, 4), "15")]
    voice = right.find("Measure/voice")
    tags = [e.tag for e in voice if e.tag in ("location", "Harmony", "Chord")]
    assert tags == ["location", "Harmony", "location", "Chord", "Chord"]  # moved onto the first half note
    held = mscx([[[72]], [[48]]], measures=1, kind="whole")
    assert add_chord_symbols(held, ("1", "2"), {0: [(0.5, "G")]}) == 0


def test_bars_with_two_chord_names_are_drawn_wider():
    doc = mscx([[[72] * 4, [74] * 4]], measures=2)
    add_chord_symbols(doc, ("1",), {0: [(0.0, "C"), (0.5, "G")], 1: [(0.0, "Am")]})
    first, second = doc.getroot().find("Score").find("Staff").findall("Measure")
    assert first.findtext("stretch") == f"{piano_score.CHORD_BAR_STRETCH:g}"
    assert second.find("stretch") is None
    piano_score.remove_chord_symbols(doc.getroot().find("Score"))
    assert first.find("stretch") is None


def test_removing_chords_also_removes_their_moves():
    doc = mscx([[[72, 72]], [[48] * 4]], measures=1, kind="half")
    for chord in doc.getroot().find("Score").findall("Staff")[1].iter("Chord"):
        chord.find("durationType").text = "quarter"
    add_chord_symbols(doc, ("1", "2"), {0: [(0.0, "C"), (0.25, "G")]})
    score = doc.getroot().find("Score")
    assert piano_score.remove_chord_symbols(score) == 2
    assert not list(score.iter("Harmony")) and not list(score.iter("location"))


def test_chord_positions_count_tuplets_and_skip_grace_notes():
    # 4/4: [triplet eighths x3] [grace + eighth] [eighth] [half]; the triplet takes one beat.
    doc = mscx([[[72] * 6]], measures=1)
    voice = doc.getroot().find("Score").find("Staff").find("Measure/voice")
    chords = voice.findall("Chord")
    for chord, kind in zip(chords, ["eighth", "eighth", "eighth", "eighth", "eighth", "half"]):
        chord.find("durationType").text = kind
    tuplet = ET.Element("Tuplet")
    ET.SubElement(tuplet, "normalNotes").text = "2"
    ET.SubElement(tuplet, "actualNotes").text = "3"
    voice.insert(list(voice).index(chords[0]), tuplet)
    voice.insert(list(voice).index(chords[2]) + 1, ET.Element("endTuplet"))
    grace = ET.Element("Chord")
    ET.SubElement(grace, "acciaccatura")
    ET.SubElement(grace, "durationType").text = "eighth"
    ET.SubElement(ET.SubElement(grace, "Note"), "pitch").text = "71"
    voice.insert(list(voice).index(chords[3]), grace)
    chords = [c for c in voice.findall("Chord") if c is not grace]
    written = add_chord_symbols(doc, ("1",), {0: [(0.25, "G"), (0.5, "C")]})
    assert written == 2
    marks = list(voice)
    assert marks[marks.index(chords[3]) - 2].tag == "Harmony"   # G before the grace note's main eighth
    assert marks[marks.index(chords[3]) - 2].findtext("root") == "15"
    assert marks[marks.index(chords[5]) - 1].findtext("root") == "14"   # C on the half note, not the 2nd eighth


def test_band_score_shows_each_chord_once_above_the_top_pitched_staff(tmp_path, monkeypatch):
    monkeypatch.setattr(publish_scores.subprocess, "run", fake_musescore)
    source, target = tmp_path / "full_band_render.mid", tmp_path / "full_band_render.mscx"
    band(source)
    publish_scores.band_notation(source, target, "musescore3")
    chords = {0: [(0.0, "C"), (0.5, "G")], 1: [(0.0, "Am")]}
    assert publish_scores.band_chords(target, chords) == 3
    score = ET.parse(target).getroot().find("Score")
    guitar, right, left, drums = score.findall("Staff")
    # each chord once, always on the guitar (top staff); the fake guitar holds its last note
    # across beat 3, so G is moved there with <location> while the piano gives it a place
    assert harmony_times(guitar) == [(0, 0, "14"), (0, Fraction(1, 2), "15"), (1, 0, "17")]
    assert harmonies(right) == [] and harmonies(left) == [] and harmonies(drums) == []
    # a publish that reuses the cached .mscx replaces the chords instead of adding more
    assert publish_scores.band_chords(target, {0: [(0.0, "F")]}) == 1
    assert [h.findtext("root") for h in ET.parse(target).getroot().iter("Harmony")] == ["13"]
    publish_scores.band_chords(target, {})
    assert not list(ET.parse(target).getroot().iter("Harmony"))


def test_band_score_chords_skip_drum_staves(tmp_path):
    doc = mscx([[[36] * 4], [[72, 72, 72, 72]]], measures=1)  # drums on top, then a pitched part
    drums = doc.getroot().find("Score").findall("Part")[0]
    drums.find("Staff/StaffType").set("group", "percussion")
    target = tmp_path / "full_band_render.mscx"
    doc.write(target)
    assert publish_scores.band_chords(target, {0: [(0.0, "D")]}) == 1
    drum_body, pitched_body = ET.parse(target).getroot().find("Score").findall("Staff")
    assert harmonies(drum_body) == [] and harmonies(pitched_body) == [(0, 0, "16", None)]


def test_piano_score_carries_the_band_chords_and_remembers_them(tmp_path, monkeypatch):
    monkeypatch.setattr(publish_scores.subprocess, "run", fake_musescore)
    source, target = tmp_path / "piano.mid", tmp_path / "piano_render.mscx"
    keyboard([(36, 0, 4), (72, 0, 1), (76, 1, 2), (79, 2, 3), (72, 3, 4)]).write(str(source))
    chords = {0: [(0.0, "C")]}
    stats = piano_score.piano_notation(source, target, "musescore3", chords=chords)
    assert stats["chords"] == 1
    assert [h.findtext("root") for h in ET.parse(target).getroot().iter("Harmony")] == ["14"]
    stamp = target.with_suffix(".mscx.source_sha256").read_text().strip()
    assert stamp == piano_score.cache_key(source) + piano_score.chords_key(chords)
    assert piano_score.piano_notation(source, target, "musescore3", chords=chords) == {"cached": True}
    assert "chords" in piano_score.piano_notation(source, target, "musescore3", chords={0: [(0.0, "Am")]})


def test_one_voice_gives_every_guitar_onset_one_length_on_the_grid():
    score = pretty_midi.PrettyMIDI(initial_tempo=120.0)  # a beat is 0.5 s, a sixteenth 0.125 s
    guitar = pretty_midi.Instrument(program=29, name="Guitar 2 (AI generated)")
    guitar.notes = [pretty_midi.Note(90, 40, 0.01, 0.9),   # strummed chord: every string ends elsewhere
                    pretty_midi.Note(90, 47, 0.02, 0.6),
                    pretty_midi.Note(90, 52, 0.0, 1.4),    # still rings when the next chord comes
                    pretty_midi.Note(90, 45, 1.0, 1.4),    # ends a little early (gap under an eighth)
                    pretty_midi.Note(90, 52, 1.51, 2.0)]
    voiced = piano_score.one_voice(score, guitar)
    assert voiced.name == guitar.name and voiced.program == 29
    spans = sorted((round(n.start, 3), round(n.end, 3), n.pitch) for n in voiced.notes)
    assert spans == [(0.0, 1.0, 40), (0.0, 1.0, 47), (0.0, 1.0, 52), (1.0, 1.5, 45), (1.5, 2.0, 52)]


def test_band_score_without_keyboards_still_writes_guitar_and_bass_in_one_voice(tmp_path, monkeypatch):
    seen = []
    def record(cmd, **kwargs):
        seen.append(pretty_midi.PrettyMIDI(cmd[-1]))
        return fake_musescore(cmd, **kwargs)
    monkeypatch.setattr(publish_scores.subprocess, "run", record)
    score = pretty_midi.PrettyMIDI(initial_tempo=120.0)
    for program, name, drum, notes in ((26, "guitar", False, [(52, 0.0, 1.4), (55, 0.02, 0.6), (57, 1.0, 2.0)]),
                                       (33, "bass", False, [(40, 0.0, 0.4), (40, 0.5, 0.9)]),
                                       (0, "drums: drums", True, [(36, 0.0, 0.05), (36, 0.5, 0.55)])):
        track = pretty_midi.Instrument(program=program, name=name, is_drum=drum)
        track.notes = [pretty_midi.Note(90, p, s, e) for p, s, e in notes]
        score.instruments.append(track)
    source, target = tmp_path / "full_band_render.mid", tmp_path / "full_band_render.mscx"
    score.write(str(source))
    publish_scores.band_notation(source, target, "musescore3")
    guitar, bass, drums = seen[0].instruments
    assert {round(n.end, 3) for n in guitar.notes if n.start < 0.1} == {1.0}  # one length, cut at the next chord
    assert [round(n.end, 3) for n in bass.notes] == [0.5, 0.875]  # short gap closed; the last end only snaps
    assert [round(n.end, 3) for n in drums.notes] == [0.05, 0.55]             # drums untouched
    parts = ET.parse(target).getroot().find("Score").findall("Part")
    assert [p.findtext("Instrument/longName") for p in parts] == ["Electric Guitar", "Electric Bass", "Drum Set"]
    assert target.with_suffix(".mscx.source_sha256").read_text().strip().endswith(" band-3")


def drum_mscx(path, voices_per_measure):
    """A pitched part and a drum part; each drum measure gets the given voices of 'C'/'R'."""
    root = ET.Element("museScore", version="3.02")
    score = ET.SubElement(root, "Score")
    for pid, drums in (("1", False), ("2", True)):
        part = ET.SubElement(score, "Part")
        ET.SubElement(part, "Staff", id=pid)
        instrument = ET.SubElement(part, "Instrument")
        if drums:
            ET.SubElement(instrument, "useDrumset").text = "1"
    for pid in ("1", "2"):
        staff = ET.SubElement(score, "Staff", id=pid)
        for voices in voices_per_measure:
            measure = ET.SubElement(staff, "Measure")
            for kinds in voices:
                voice = ET.SubElement(measure, "voice")
                for kind in kinds:
                    element = ET.SubElement(voice, "Chord" if kind == "C" else "Rest")
                    ET.SubElement(element, "durationType").text = "quarter"
    ET.ElementTree(root).write(path)


def visible_rests(path, staff_id):
    staff = next(s for s in ET.parse(path).getroot().find("Score").findall("Staff") if s.get("id") == staff_id)
    return [[sum(r.findtext("visible") != "0" for r in v.findall("Rest")) for v in m.findall("voice")]
            for m in staff.findall("Measure")]


def test_only_the_lower_drum_voice_loses_its_rests(tmp_path):
    path = tmp_path / "drums.mscx"
    drum_mscx(path, [("CRCR", "CRRC"), ("RRRR",)])
    document = ET.parse(path)
    assert publish_scores.hide_lower_drum_rests(document) == 2
    document.write(path)
    assert visible_rests(path, "2") == [[2, 0], [4]]   # upper voice and empty bars keep theirs
    assert visible_rests(path, "1") == [[2, 2], [4]]   # pitched parts are untouched


def test_drum_score_hides_lower_rests_and_remembers_it(tmp_path, monkeypatch):
    calls = []
    def fake(cmd, **kwargs):
        calls.append(cmd)
        drum_mscx(cmd[-2], [("CRCR", "CRRC")])
        return subprocess.CompletedProcess(cmd, 0)
    monkeypatch.setattr(publish_scores.subprocess, "run", fake)
    source, target = tmp_path / "drums_render.mid", tmp_path / "drums_render.mscx"
    source.write_bytes(b"MThd")
    monkeypatch.setattr(publish_scores, "musescore_score",
                        lambda s, t, m, force=False: fake([m, "-o", str(t), str(s)]))
    publish_scores.drum_notation(source, target, "musescore3")
    assert visible_rests(target, "2") == [[2, 0]]
    assert target.with_suffix(".mscx.source_sha256").read_text().strip().endswith(" drums-1")
    publish_scores.drum_notation(source, target, "musescore3")
    assert len(calls) == 1  # cached
