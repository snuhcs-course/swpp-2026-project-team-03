#!/usr/bin/env python3
"""Publish full-band and instrument PDF scores and MP3 playback from a unified run.

This stage needs MuseScore, Node/Playwright, and the local alphaTab GP5 renderer.
It can run without a GPU. For PDFs, guitar and bass use their completed GP5
tablatures; full-band, keyboard, and drums use the final assembled MIDI. All
playback audio is synthesized from that MIDI (or its instrument-only copies),
not the input recording or Demucs stems.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import copy
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET

import pretty_midi


# MuseScore 3's stock drumset drops these GM pitches during MIDI import.
# Map them only in notation inputs; full_score.mid remains untouched.
DRUM_NOTATION_MAP = {39: 38, 70: 54, 82: 44}  # clap->snare, maracas->tambourine, shaker->pedal hi-hat
GP5_PDF_CONVERTER = "gp5-alphatab"
# Where each measure is printed, for the app to highlight while it plays (scores/<key>.measures.json).
# MuseScore 3 writes measure boxes to .mpos at 3600 units per inch (50 per PDF point; checked against
# the printed barlines). convert.js lays an invisible link over every alphaTab measure instead, and
# Chrome stores each link in the PDF with its page and rectangle.
MPOS_UNITS_PER_PT = 50.0
MEASURE_LINK = b"https://measure.rocky.invalid/"


def score_part_name(track: pretty_midi.Instrument, guitar_number: int = 0) -> tuple[str, str]:
    part = family(track)
    if part == "guitar":
        kind = "Acoustic Guitar" if track.program in (24, 25) else "Electric Guitar"
        return (f"{kind} {guitar_number}" if guitar_number else kind,
                "Ac. Guit." if kind == "Acoustic Guitar" else "El. Guit.")
    if part == "bass":
        return (("Acoustic Bass", "Ac. B.") if track.program == 32 else
                ("Synth Bass", "Synth B.") if track.program in (38, 39) else
                ("Electric Bass", "El. B."))
    if part == "piano":
        return (("Organ", "Org.") if track.program in range(16, 24) else
                ("Electric Piano", "El. Pno.") if track.program in range(2, 8) else
                ("Piano", "Pno."))
    return "Drum Set", "Dr."


def musescore_score(source: Path, target: Path, musescore: str, *, force: bool = False) -> None:
    """Import MIDI once, then set MuseScore's printed instrument names explicitly."""
    source_hash = sha256(source)
    stamp = target.with_suffix(target.suffix + ".source_sha256")
    if not force and target.is_file() and stamp.is_file() and stamp.read_text().strip() == source_hash:
        return
    subprocess.run([musescore, "-o", str(target), str(source)], check=True)
    document = ET.parse(target)
    root = document.getroot()
    score = root.find("Score")
    if score is None:
        raise ValueError(f"MuseScore score has no Score element: {target}")
    parts = score.findall("Part")
    tracks = [track for track in pretty_midi.PrettyMIDI(str(source)).instruments if track.notes]
    if len(parts) != len(tracks):
        raise ValueError(f"MuseScore imported {len(parts)} parts for {len(tracks)} MIDI tracks: {source}")
    name_parts(parts, tracks, target)
    document.write(target, encoding="utf-8", xml_declaration=True)
    stamp.write_text(source_hash + "\n", encoding="ascii")


# Guitar and bass parts are written an octave above their sound, as in printed guitar and
# bass music: on 5 runs the notes with 3+ ledger lines fell from 145-719 to 0-5 per bass staff
# and from 27-492 to 0-98 per lead guitar staff, compared with a plain clef.
FRETTED_CLEFS = {"guitar": "G8vb", "bass": "F8vb"}


def fretted_clefs(document: ET.ElementTree, parts: list[ET.Element],
                  tracks: list[pretty_midi.Instrument]) -> int:
    """Give each guitar and bass staff one clef (FRETTED_CLEFS) for the whole song: drop the
    clefs MuseScore put in and write the new one at the start. Returns the staves changed."""
    score = document.getroot().find("Score")
    bodies = {body.get("id"): body for body in score.findall("Staff")}
    changed = 0
    for part, track in zip(parts, tracks):
        clef = FRETTED_CLEFS.get(family(track))
        if clef is None:
            continue
        instrument = part.find("Instrument")
        if instrument is not None:
            for old in instrument.findall("clef"):
                instrument.remove(old)
        for staff in part.findall("Staff"):
            default = staff.find("defaultClef")
            if default is None:
                default = ET.SubElement(staff, "defaultClef")
            default.text = clef
            measures = bodies[staff.get("id")].findall("Measure")
            for measure in measures:
                for voice in measure.findall("voice"):
                    for old in voice.findall("Clef"):
                        voice.remove(old)
            if measures and measures[0].find("voice") is not None:
                start = ET.Element("Clef")
                ET.SubElement(start, "concertClefType").text = clef
                ET.SubElement(start, "transposingClefType").text = clef
                measures[0].find("voice").insert(0, start)
            changed += 1
    return changed


def name_parts(parts: list[ET.Element], tracks: list[pretty_midi.Instrument], target: Path) -> None:
    """Print each imported part under its instrument's name (parts[i] came from tracks[i])."""
    guitar_count = sum(family(track) == "guitar" for track in tracks)
    guitar_number = 0
    for part, track in zip(parts, tracks):
        if family(track) == "guitar":
            guitar_number += 1
        long_name, short_name = score_part_name(track, guitar_number if guitar_count > 1 else 0)
        instrument = part.find("Instrument")
        if instrument is None:
            raise ValueError(f"MuseScore part has no Instrument element: {target}")
        for parent, tag, value in ((part, "trackName", long_name),
                                   (instrument, "longName", long_name),
                                   (instrument, "shortName", short_name),
                                   (instrument, "trackName", long_name)):
            elements = parent.findall(tag)
            if not elements:
                elements = [ET.SubElement(parent, tag)]
            for element in elements:
                element.text = value


def keyboard_notation(source: Path, target: Path, musescore: str, *, force: bool = False,
                      chords: dict[int, list[tuple[float, str]]] | None = None) -> None:
    """Keyboard PDF source: one player's two-hand grand staff (piano_score.py).
    The two-hand arrangement is an improvement, not a requirement: if it fails, the
    keyboard part is drawn the old way (MuseScore's own MIDI import) and the run goes on.
    That includes a deployment without piano_score.py next to this file."""
    try:
        import piano_score
    except ImportError as exc:
        # nothing to remember: musescore_score's own stamp (the MIDI's hash alone) never matches
        # piano_score's, so the two-hand score is made once piano_score.py is deployed
        print(f"two-hand piano notation unavailable, using MuseScore's import: {exc}", flush=True)
        musescore_score(source, target, musescore, force=force)
        return
    stamp = target.with_suffix(target.suffix + ".source_sha256")
    try:
        if not force and piano_score.cached(source, target, " fallback"):
            return  # this MIDI already failed the arrangement: keep its MuseScore import, do not retry
        piano_score.piano_notation(source, target, musescore, force=force, chords=chords)
    except Exception as exc:  # see docstring: never lose the keyboard PDF over the arrangement
        print(f"two-hand piano notation failed, using MuseScore's import: {type(exc).__name__}: {exc}",
              flush=True)
        stamp.unlink(missing_ok=True)
        musescore_score(source, target, musescore, force=True)
        # MuseScore killed, timed out or out of memory may work next time: only remember
        # failures of the arrangement itself, so the next publish retries the others.
        if not isinstance(exc, (subprocess.SubprocessError, MemoryError)):
            stamp.write_text(piano_score.cache_key(source) + " fallback\n", encoding="ascii")


DRUM_NOTATION = "drums-1"  # drums.pdf stamps: "<MIDI sha256> drums-1"


def hide_lower_drum_rests(document: ET.ElementTree) -> int:
    """Hide the rests of the lower drum voice (bass drum, pedal hi-hat): MuseScore writes one
    wherever the foot does not play, about three quarters of all drum rests. Drum-kit parts
    usually leave them out; the upper voice already shows the beat. A hidden rest still
    takes its time, so nothing moves. Returns the number of rests hidden."""
    score = document.getroot().find("Score")
    if score is None:
        return 0
    drum_staves = {staff.get("id") for part in score.findall("Part")
                   if part.findtext("Instrument/useDrumset") == "1"
                   for staff in part.findall("Staff")}
    hidden = 0
    for staff in score.findall("Staff"):
        if staff.get("id") not in drum_staves:
            continue
        for measure in staff.findall("Measure"):
            for voice in measure.findall("voice")[1:]:
                for rest in voice.findall("Rest"):
                    if rest.find("visible") is None:
                        ET.SubElement(rest, "visible").text = "0"
                        hidden += 1
    return hidden


def drum_notation(source: Path, target: Path, musescore: str, *, force: bool = False) -> None:
    """Drums PDF source: MuseScore's import with the lower voice's rests hidden. MuseScore
    ignores the length of drum notes, so the rests can only be changed in the score.
    If the change fails, MuseScore's import is kept as it is."""
    stamp = target.with_suffix(target.suffix + ".source_sha256")
    key = f"{sha256(source)} {DRUM_NOTATION}"
    if not force and target.is_file() and stamp.is_file() and stamp.read_text().strip() == key:
        return
    musescore_score(source, target, musescore, force=True)
    try:
        document = ET.parse(target)
        hide_lower_drum_rests(document)
        document.write(target, encoding="utf-8", xml_declaration=True)
    except Exception as exc:  # the plain import is a complete score
        print(f"drum rests left as imported: {type(exc).__name__}: {exc}", flush=True)
        return
    stamp.write_text(key + "\n", encoding="ascii")


BAND_NOTATION = "band-3"  # full-band stamps: "<MIDI sha256> <piano_score version> band-3"
ONE_VOICE_FAMILIES = ("guitar", "bass")


def band_notation(source: Path, target: Path, musescore: str, *, force: bool = False) -> None:
    """Full-band PDF source: the keyboard tracks become the same two-hand grand staff as
    piano.pdf, and guitar and bass tracks are written in one voice per staff
    (piano_score.one_voice) so MuseScore's import does not stack voice rests and ties on
    them; drums keep MuseScore's import with the lower voice's rests hidden
    (hide_lower_drum_rests). The steps are independent: if one fails, only that part keeps
    MuseScore's plain import (a guitar track, the keyboards, the 8va lines, the drum rests) and
    the others keep their fixes. Only a failure of the import or of joining the hands draws
    the whole score the old way."""
    score = pretty_midi.PrettyMIDI(str(source))
    tracks = [track for track in score.instruments if track.notes]
    try:
        import piano_score
    except ImportError as exc:
        print(f"two-hand piano notation unavailable for the band score: {exc}", flush=True)
        musescore_score(source, target, musescore, force=force)
        return
    stamp = target.with_suffix(target.suffix + ".source_sha256")
    key = f"{piano_score.cache_key(source)} {BAND_NOTATION}"
    if not force and target.is_file() and stamp.is_file() and stamp.read_text().strip() in (key, key + " fallback"):
        return
    combined = target.with_name(target.stem + "_hands.mid")
    imported = target.with_name(target.stem + "_hands.mscx")
    options = target.with_name(target.stem + "_hands_import.xml")
    def voiced(track: pretty_midi.Instrument) -> pretty_midi.Instrument:
        if family(track) not in ONE_VOICE_FAMILIES:
            return track
        try:
            return piano_score.one_voice(score, track)
        except Exception as exc:  # this track only keeps MuseScore's own voices
            print(f"one-voice notation failed for {track.name!r}, keeping the plain track: "
                  f"{type(exc).__name__}: {exc}", flush=True)
            return track

    try:
        out = copy.deepcopy(score)
        keyboards = [track for track in tracks if family(track) == "piano"]
        hand_tracks: list[pretty_midi.Instrument] = []
        if keyboards:
            try:
                keyboard = copy.deepcopy(score)
                keyboard.instruments = keyboards
                hands, _ = piano_score.arrange(keyboard)
                hand_tracks = [track for track in hands.instruments if track.notes]
                if len(hand_tracks) != 2:
                    raise ValueError("the keyboard arrangement left a hand without notes")
            except Exception as exc:  # the keyboards stay as imported; guitar and bass keep one voice
                print(f"two-hand keyboard notation failed in the band score, keeping the keyboard tracks: "
                      f"{type(exc).__name__}: {exc}", flush=True)
                hand_tracks = []
        if hand_tracks:
            others = [voiced(track) for track in tracks if family(track) != "piano"]
            first = next(i for i, track in enumerate(tracks) if family(track) == "piano")
        else:
            others = [voiced(track) for track in tracks]
            first = len(others)
        # band order kept; the hands take the place of the first keyboard track
        out.instruments = others[:first] + hand_tracks + others[first:]
        out.write(str(combined))
        # The same import options as piano_notation(): no automatic clef changes. Left on,
        # MuseScore flips a guitar staff to the bass clef for one stray low sixteenth and back
        # (up to 61 times in a song). Off, each staff keeps one clef chosen by its average
        # pitch. The hands are not affected: join_hands() sets their clefs itself.
        options.write_text(piano_score.IMPORT_OPTIONS, encoding="utf-8")
        subprocess.run([musescore, "-M", str(options), "-o", str(imported), str(combined)], check=True)
        document = ET.parse(imported)
        parts = document.getroot().find("Score").findall("Part")
        if len(parts) != len(out.instruments):
            raise ValueError(f"MuseScore imported {len(parts)} parts for {len(out.instruments)} MIDI tracks")
        hand_count = len(hand_tracks)
        name_parts(parts[:first] + parts[first + hand_count:], others, target)
        try:
            fretted_clefs(document, parts[:first] + parts[first + hand_count:], others)
        except Exception as exc:  # the staves keep the clef MuseScore chose
            print(f"guitar/bass clefs failed in the band score: {type(exc).__name__}: {exc}", flush=True)
        if hand_tracks:
            right_id, _ = piano_score.join_hands(document, hands=(parts[first], parts[first + 1]))
            try:
                piano_score.add_ottavas(document, right_id)
            except Exception as exc:  # high notes keep their ledger lines
                print(f"8va lines failed in the band score: {type(exc).__name__}: {exc}", flush=True)
        try:
            hide_lower_drum_rests(document)
        except Exception as exc:  # the drum staff keeps its rests
            print(f"hiding drum rests failed in the band score: {type(exc).__name__}: {exc}", flush=True)
        document.write(target, encoding="utf-8", xml_declaration=True)
        stamp.write_text(key + "\n", encoding="ascii")
    except Exception as exc:  # never lose the band PDF over the rewritten tracks
        print(f"band notation failed, using MuseScore's import: "
              f"{type(exc).__name__}: {exc}", flush=True)
        stamp.unlink(missing_ok=True)
        musescore_score(source, target, musescore, force=True)
        if not isinstance(exc, (subprocess.SubprocessError, MemoryError)):
            stamp.write_text(key + " fallback\n", encoding="ascii")
    finally:
        for path in (combined, imported, options):
            path.unlink(missing_ok=True)


def _drum_part(part: ET.Element) -> bool:
    if any(staff_type.get("group") == "percussion" for staff_type in part.iter("StaffType")):
        return True
    return (part.findtext("Instrument/useDrumset") == "1"
            or part.findtext("Instrument/longName") == "Drum Set")


def band_chords(target: Path, chords: dict[int, list[tuple[float, str]]] | None) -> int:
    """Write the chord names once on the full-band score, above the topmost non-drum staff
    (in the score's part order), even where that staff rests or holds a note across the
    chord (piano_score.add_chord_symbols). The
    keyboard, guitar and bass share the same chords, so they are not repeated per part, and
    drum staves never carry them. Chord names already in the file are replaced, so a
    publish that reuses a cached .mscx does not draw them twice. Returns the chords written."""
    try:
        import piano_score
    except ImportError:
        return 0
    document = ET.parse(target)
    score = document.getroot().find("Score")
    removed = piano_score.remove_chord_symbols(score)
    staff_ids = tuple(staff.get("id") for part in score.findall("Part") if not _drum_part(part)
                      for staff in part.findall("Staff"))
    written = piano_score.add_chord_symbols(document, staff_ids, chords) if chords and staff_ids else 0
    if written or removed:
        document.write(target, encoding="utf-8", xml_declaration=True)
    return written


def gp5_score(source: Path, target: Path, parts: list[tuple[str, int]], *, force: bool = False,
              keep_track: int | None = None,
              chords: dict[int, list[tuple[float, str]]] | None = None,
              score_bars: int | None = None,
              score_meters: list[tuple[int, int]] | None = None) -> None:
    """Change only the publication copy of a TAB's title and playback patch.

    ``keep_track`` (0-based) keeps one track of a multi-track GP5, so the two
    skyline guitars of one TAB file can be published as separate PDFs.
    ``chords`` ({measure: [(position, symbol)]}) are drawn above the TAB only
    where no chord can land on the wrong bar (see ``chord_bars_match``).
    ``score_meters`` is the score's meter per bar; without it only the bar
    counts are compared (``score_bars``).
    """
    source_hash = sha256(source)
    stamp = target.with_suffix(target.suffix + ".source_sha256")
    settings = {"source_sha256": source_hash, "parts": parts, "keep_track": keep_track}
    if chords:
        settings["chords"] = {str(measure): found for measure, found in chords.items()}
        settings["chord_check"] = CHORD_CHECK  # a new check redraws finished runs on the next publish
    config = json.dumps(settings, sort_keys=True)
    if not force and target.is_file() and stamp.is_file() and stamp.read_text().strip() == config:
        return
    try:
        import guitarpro
    except ImportError as exc:
        raise ImportError("pyguitarpro is required to label GP5 score PDFs") from exc
    song = guitarpro.parse(str(source))
    if keep_track is not None:
        if not 0 <= keep_track < len(song.tracks):
            raise ValueError(f"GP5 has no track {keep_track + 1}: {source}")
        track = song.tracks[keep_track]
        track.number = 1
        song.tracks = [track]
    if len(song.tracks) != len(parts):
        raise ValueError(f"GP5 has {len(song.tracks)} tracks for {len(parts)} final-score parts: {source}")
    song.title = parts[0][0] if len(parts) == 1 else " / ".join(name for name, _ in parts)
    for track, (name, program) in zip(song.tracks, parts):
        track.name = name
        track.channel.instrument = program
        if chords and chord_bars_match(song, score_bars, score_meters):
            from chord_symbols import add_chords_to_track
            add_chords_to_track(track, chords)
    guitarpro.write(song, str(target))
    stamp.write_text(config + "\n", encoding="ascii")


CHORD_CHECK = "meters-prefix"


def chord_bars_match(song, score_bars: int | None, score_meters: list[tuple[int, int]] | None) -> bool:
    """Whether GP5 bar i is score bar i, so the score's chords can go on the TAB.
    A TAB ends at its instrument's last note, so it is often a few bars shorter than
    the score when other parts play on; that only drops chords past its end. Its bars
    must have the score's meters (a different meter would shift every later bar), and
    it may run at most one bar past the score."""
    tab = [(header.timeSignature.numerator, header.timeSignature.denominator.value)
           for header in song.measureHeaders]
    if score_meters is None:
        return score_bars is not None and abs(len(tab) - score_bars) <= 1
    if not score_meters or len(tab) > len(score_meters) + 1:
        return False
    return tab[:len(score_meters)] == list(score_meters[:len(tab)])


def score_bar_meters(score: pretty_midi.PrettyMIDI) -> list[tuple[int, int]]:
    """The meter of every bar of ``score`` (one entry per downbeat)."""
    changes = sorted(score.time_signature_changes, key=lambda change: change.time)
    meters = []
    for downbeat in score.get_downbeats():
        current = [change for change in changes if change.time <= downbeat + 1e-6]
        change = current[-1] if current else None
        meters.append((change.numerator, change.denominator) if change else (4, 4))
    return meters


SKYLINE_ROLES = ("(lead)", "(rhythm)")


def skyline_role(name: str) -> str | None:
    low = name.lower()
    return next((role for role in SKYLINE_ROLES if role in low), None)


def skyline_track_order(gp5_names: list[str], midi_names: list[str]) -> list[int]:
    """0-based GP5 track for each MIDI guitar of a two-track skyline GP5.

    skyline_tab names both its MIDI and GP5 tracks "Guitar 1 (lead)" and
    "Guitar 2 (rhythm)", so the tracks are paired by those names; guitar_1.pdf
    then shows the same part as guitar_1.mid and guitar_1.mp3 even if the
    assembled score lists the guitars in another order. Without those names,
    the tracks are paired by position.
    """
    gp5_roles = [skyline_role(name) for name in gp5_names]
    midi_roles = [skyline_role(name) for name in midi_names]
    if (None in gp5_roles or len(set(gp5_roles)) != len(gp5_roles)
            or sorted(midi_roles, key=str) != sorted(gp5_roles, key=str)):
        return list(range(len(midi_names)))
    return [gp5_roles.index(role) for role in midi_roles]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def family(track: pretty_midi.Instrument) -> str:
    if track.is_drum:
        return "drums"
    name = track.name.lower()
    if name.startswith(("piano:", "ai generated piano:")) or track.program in range(0, 8) or track.program in range(16, 24):
        return "piano"
    if track.program in range(24, 32):
        return "guitar"
    if track.program in range(32, 40):
        return "bass"
    raise ValueError(f"Unexpected final-score track: {track.name!r}, program={track.program}")


def pdf_pages(path: Path, pdfinfo: str) -> int:
    if not path.is_file() or path.stat().st_size < 1000:
        raise ValueError(f"PDF missing or too small: {path}")
    result = subprocess.run([pdfinfo, str(path)], capture_output=True, text=True, check=True)
    match = re.search(r"^Pages:\s*(\d+)\s*$", result.stdout, re.MULTILINE)
    if not match or int(match.group(1)) < 1:
        raise ValueError(f"PDF has no readable pages: {path}")
    return int(match.group(1))


def pdf_page_sizes(path: Path, pdfinfo: str, pages: int) -> list[list[float]]:
    result = subprocess.run([pdfinfo, "-f", "1", "-l", str(pages), str(path)],
                            capture_output=True, text=True, check=True)
    sizes = [[float(w), float(h)] for w, h in
             re.findall(r"^Page\s+\d+\s+size:\s*([\d.]+) x ([\d.]+) pts", result.stdout, re.MULTILINE)]
    if len(sizes) != pages:
        raise ValueError(f"pdfinfo listed {len(sizes)} page sizes for {pages} pages: {path}")
    return sizes


def mpos_measures(mpos: Path) -> list[list[list[float]]]:
    """MuseScore measure positions: [[page, x, y, width, height]] per measure, in PDF points from the
    page's top left. Each box spans every staff of its system."""
    elements = sorted(ET.parse(mpos).getroot().iter("element"), key=lambda e: int(e.get("id")))
    return [[[int(e.get("page")), *(round(float(e.get(k)) / MPOS_UNITS_PER_PT, 2)
                                     for k in ("x", "y", "sx", "sy"))]] for e in elements]


_PDF_OBJECT = re.compile(rb"(?<![0-9])(\d+) 0 obj\b(.*?)\bendobj", re.S)
_PDF_REFS = rb"\[((?:\s*\d+ 0 R)*)\s*\]"


def link_measures(pdf: Path, strip: bool = True) -> tuple[list[list[list[float]]], list[list[float]]]:
    """Measure boxes from the links convert.js lays over every alphaTab measure.

    Chrome (Skia) writes pages and link annotations as plain dictionaries, so a few patterns are enough.
    The link URIs end in <track>/<measure>; a PDF with two tracks gives two boxes per measure.
    With strip, the page /Annots entries are blanked (same length, so the cross-reference table stays
    valid) so the links are not clickable in a PDF viewer. Returns ([], []) when there are no links."""
    data = pdf.read_bytes()
    if MEASURE_LINK not in data:
        return [], []
    objects = {int(m.group(1)): m.group(2) for m in _PDF_OBJECT.finditer(data)}

    def refs(body: bytes, key: bytes) -> list[int]:
        found = re.search(rb"/" + key + rb"\s*" + _PDF_REFS, body)
        return [int(n) for n in re.findall(rb"(\d+) 0 R", found.group(1))] if found else []

    def numbers(body: bytes, key: bytes) -> list[float]:
        found = re.search(rb"/" + key + rb"\s*\[([^\]]*)\]", body)
        return [float(v) for v in found.group(1).split()] if found else []

    catalog = next(body for body in objects.values() if re.search(rb"/Type\s*/Catalog\b", body))
    pages: list[int] = []
    def walk(number: int) -> None:
        body = objects[number]
        if re.search(rb"/Type\s*/Pages\b", body):
            for kid in refs(body, b"Kids"):
                walk(kid)
        else:
            pages.append(number)
    walk(int(re.search(rb"/Pages\s+(\d+) 0 R", catalog).group(1)))

    sizes, boxes = [], {}
    for page_index, number in enumerate(pages):
        x0, y0, x1, y1 = numbers(objects[number], b"MediaBox")
        sizes.append([round(x1 - x0, 2), round(y1 - y0, 2)])
        for annot in refs(objects[number], b"Annots"):
            uri = re.search(rb"/URI\s*\(([^)]*)\)", objects[annot])
            if not uri or not uri.group(1).startswith(MEASURE_LINK):
                continue
            track, measure = (int(v) for v in uri.group(1)[len(MEASURE_LINK):].split(b"/"))
            left, bottom, right, top = numbers(objects[annot], b"Rect")
            boxes.setdefault(measure, []).append((track, [page_index, round(left - x0, 2), round(y1 - top, 2),
                                                          round(right - left, 2), round(top - bottom, 2)]))
    if sorted(boxes) != list(range(len(boxes))):
        raise ValueError(f"measure links skip a measure: {pdf}")
    if strip:
        blank = lambda m: b" " * len(m.group(0))
        pdf.write_bytes(re.sub(rb"/Annots\s*" + _PDF_REFS, blank, data))
    return [[box for _, box in sorted(boxes[m])] for m in range(len(boxes))], sizes


def has_measures(layout: Path) -> bool:
    try:
        return bool(json.loads(layout.read_text(encoding="utf-8")).get("measures"))
    except (OSError, ValueError, AttributeError):
        return False


def measure_times(alignment: dict, measures: int) -> list[float]:
    """When each score measure starts in the original recording (s), from the beats align.py used:
    original beat i was placed at score beat i + beat_offset, so measure m starts at original beat
    m * beats_per_bar - beat_offset. Beats past either end continue at beat_period.
    intro_bars (beat_fix: an intro in its own meter, e.g. [3, 3, 3]) are the lengths of the first bars;
    the bars after them have beats_per_bar beats."""
    beats = [float(t) for t in alignment.get("beat_times") or []]
    per_bar = int(alignment.get("beats_per_bar") or 0)
    if len(beats) < 2 or per_bar < 1 or measures < 1:
        return []
    offset = int(alignment.get("beat_offset") or 0)
    intro = [int(k) for k in alignment.get("intro_bars") or []]
    period = float(alignment.get("beat_period") or 0) or (beats[-1] - beats[0]) / (len(beats) - 1)
    times = []
    for m in range(measures):
        if m < len(intro):
            index = sum(intro[:m]) - offset
        else:
            index = sum(intro) + (m - len(intro)) * per_bar - offset
        if index < 0:
            t = beats[0] + index * period
        elif index >= len(beats):
            t = beats[-1] + (index - (len(beats) - 1)) * period
        else:
            t = beats[index]
        times.append(round(t, 4))
    return times


def check_mp3(path: Path) -> None:
    if not path.is_file() or path.stat().st_size < 1000:
        raise ValueError(f"MP3 missing or too small: {path}")
    with path.open("rb") as stream:
        header = stream.read(3)
    if header != b"ID3" and not (header[0] == 0xFF and header[1] & 0xE0 == 0xE0):
        raise ValueError(f"MP3 has no MPEG audio header: {path}")


def write_json(path: Path, value: dict) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def check_dependencies(musescore: str, node: str, gp5_converter: Path, pdfinfo: str,
                       *, require_gp5: bool = True) -> None:
    tools = [("MuseScore", musescore), ("pdfinfo", pdfinfo)]
    if require_gp5:
        tools.append(("Node.js", node))
    for name, executable in tools:
        if shutil.which(executable) is None:
            raise FileNotFoundError(f"{name} executable not found: {executable}")
    if require_gp5 and not gp5_converter.is_file():
        raise FileNotFoundError(f"GP5-to-PDF converter not found: {gp5_converter}")


def publication_ready(run: Path) -> bool:
    """Validate the full publication contract before --resume skips the stage."""
    try:
        contract = json.loads((run / "scores" / "score_outputs.json").read_text(encoding="utf-8"))
        if contract.get("version") != 7 or sha256(run / "full_score.mid") != contract["full_score_midi_sha256"]:
            return False
        score = pretty_midi.PrettyMIDI(str(run / "full_score.mid"))
        tracks = [track for track in score.instruments if track.notes]
        families = {family(track) for track in tracks}
        split = sum(family(track) == "guitar" for track in tracks) == 2
        expected = families | ({"guitar_1", "guitar_2"} if split else set())
        if set(contract["instruments"]) != expected or set(contract["audio"]["instruments"]) != expected:
            return False
        manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
        if bool(contract["audio"].get("transcribed_only")) != (transcribed_only_score(score, manifest) is not None):
            return False
        pdfs = [contract["full_band"], *contract["instruments"].values()]
        mp3s = [contract["audio"]["full_band"], *contract["audio"]["instruments"].values()]
        if contract["audio"].get("transcribed_only"):
            mp3s.append(contract["audio"]["transcribed_only"])
        for item in pdfs + mp3s:
            relative = Path(item.get("pdf", item.get("mp3", "")))
            if relative.is_absolute() or ".." in relative.parts:
                return False
            path = run / relative
            if not path.is_file() or path.stat().st_size != item["bytes"] or sha256(path) != item["sha256"]:
                return False
        for item in pdfs + mp3s:
            relative_source = Path(item["source"])
            if relative_source.is_absolute() or ".." in relative_source.parts:
                return False
            source = run / relative_source
            if not source.is_file() or sha256(source) != item["source_sha256"]:
                return False
        for item in pdfs:
            for track in item.get("tracks", []):
                if "source_gp5" not in track:
                    continue
                if item.get("converter") != GP5_PDF_CONVERTER:
                    return False
                relative_gp5 = Path(track["source_gp5"])
                if relative_gp5.is_absolute() or ".." in relative_gp5.parts:
                    return False
                gp5 = run / relative_gp5
                if not gp5.is_file() or sha256(gp5) != track["source_gp5_sha256"]:
                    return False
        for item in mp3s:
            midi_source = Path(item["midi_source"])
            if midi_source.is_absolute() or ".." in midi_source.parts:
                return False
            if (item.get("converter") != "musescore-score" or
                    Path(item["source"]).suffix != ".mscx" or
                    sha256(run / midi_source) != item["midi_source_sha256"]):
                return False
            check_mp3(run / item["mp3"])
        return True
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError):
        return False


def choose_gp5(directory: Path, part: str) -> Path:
    candidates = sorted(directory.glob("*.gp5"))
    if len(candidates) != 1:
        raise ValueError(f"Expected exactly one final {part} GP5 in {directory}, found {len(candidates)}")
    if candidates[0].stat().st_size == 0:
        raise ValueError(f"Empty {part} GP5: {candidates[0]}")
    return candidates[0]


def export_part_midi(score: pretty_midi.PrettyMIDI, part: str, path: Path) -> list[dict]:
    tracks = [copy.deepcopy(track) for track in score.instruments if track.notes and family(track) == part]
    if not tracks:
        raise ValueError(f"Final score has no {part} notes")
    result = copy.deepcopy(score)
    result.instruments = tracks
    path.parent.mkdir(parents=True, exist_ok=True)
    result.write(str(path))
    return [{"name": str(track.name), "program": int(track.program), "notes": len(track.notes)} for track in tracks]


def transcribed_only_score(score: pretty_midi.PrettyMIDI, manifest: dict) -> pretty_midi.PrettyMIDI | None:
    """Keep recorded tracks; the extra AI guitar shares the guitar family with a recorded one."""
    generated = set(manifest.get("generated_targets") or [])
    if not generated:
        return None
    hybrid_guitar = "guitar" in generated and bool(manifest.get("guitar_extra_dir"))
    if hybrid_guitar:
        guitars = [track for track in score.instruments if track.notes and family(track) == "guitar"]
        if sum("AI generated" in track.name for track in guitars) != 1:
            raise ValueError("Cannot identify the generated guitar in the published score")
    kept = [copy.deepcopy(track) for track in score.instruments if track.notes and
            (family(track) not in generated or
             (hybrid_guitar and family(track) == "guitar" and "AI generated" not in track.name))]
    if not kept:
        return None
    result = copy.deepcopy(score)
    result.instruments = kept
    return result


def notation_midi(source: pretty_midi.PrettyMIDI, path: Path) -> dict[int, int]:
    """Make a render-only copy so unsupported drum hits stay visible in PDF."""
    rendered = copy.deepcopy(source)
    mapped = {pitch: 0 for pitch in DRUM_NOTATION_MAP}
    for track in rendered.instruments:
        if track.is_drum:
            for note in track.notes:
                if note.pitch in DRUM_NOTATION_MAP:
                    mapped[note.pitch] += 1
                    note.pitch = DRUM_NOTATION_MAP[note.pitch]
    path.parent.mkdir(parents=True, exist_ok=True)
    rendered.write(str(path))
    return {pitch: count for pitch, count in mapped.items() if count}


def publish(run: Path, musescore: str, node: str, gp5_converter: Path, pdfinfo: str, force: bool,
            chrome: Path | None = None, render_workers: int = 1) -> dict:
    if not 1 <= render_workers <= 4:
        raise ValueError("render_workers must be between 1 and 4")
    final = run / "full_score.mid"
    manifest_path = run / "manifest.json"
    if not final.is_file() or not manifest_path.is_file():
        raise FileNotFoundError("Completed unified run must contain full_score.mid and manifest.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("status") != "complete":
        raise ValueError("MIDI workflow is not complete")
    score = pretty_midi.PrettyMIDI(str(final))
    families = {family(track) for track in score.instruments if track.notes}
    if not families or not families <= {"guitar", "bass", "piano", "drums"}:
        raise ValueError(f"Unexpected band parts: {families}")
    check_dependencies(musescore, node, gp5_converter, pdfinfo,
                       require_gp5=bool(families & {"guitar", "bass"}))
    def score_dir(key: str, default: str) -> Path:
        relative = Path(manifest.get(key, default))
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"Invalid score directory in manifest: {relative}")
        return run / relative

    guitar_dir = score_dir("guitar_score_dir", "guitar")
    guitar_extra_dir = score_dir("guitar_extra_dir", "") if manifest.get("guitar_extra_dir") else None
    out = run / "scores"
    out.mkdir(exist_ok=True)
    source_hash = sha256(final)
    outputs = {}
    audio_outputs = {}
    render_jobs = []
    try:
        previous = json.loads((out / "score_outputs.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        previous = {}
    if not isinstance(previous, dict):
        previous = {}

    def unchanged(target: Path, source: Path, prior: dict) -> bool:
        return (isinstance(prior, dict) and target.is_file()
                and prior.get("source_sha256") == sha256(source)
                and prior.get("bytes") == target.stat().st_size
                and prior.get("sha256") == sha256(target))

    def render(key: str, source: Path, converter: str, command: list[str], tracks: list[dict]) -> None:
        def task() -> None:
            render_pdf(key, source, converter, command, tracks)
        render_jobs.append(task)

    def render_pdf(key: str, source: Path, converter: str, command: list[str], tracks: list[dict]) -> None:
        target = out / f"{key}.pdf"
        layout = out / f"{key}.measures.json"
        prior = previous.get("full_band", {}) if key == "full_band" else previous.get("instruments", {}).get(key, {})
        # A TAB PDF from before measure links cannot be read for measure positions: draw it again.
        rendered = (force or prior.get("converter") != converter or not unchanged(target, source, prior)
                    or (converter == GP5_PDF_CONVERTER and not layout.is_file()))
        if rendered:
            target.unlink(missing_ok=True)
            subprocess.run(command, check=True)
        pages = pdf_pages(target, pdfinfo)
        if rendered or not layout.is_file():
            write_measures(key, source, converter, target, layout, pages)
        outputs[key] = {"pdf": target.relative_to(run).as_posix(),
                        "source": source.relative_to(run).as_posix(),
                        "source_sha256": sha256(source), "converter": converter,
                        "tracks": tracks, "pages": pages, "bytes": target.stat().st_size,
                        "sha256": sha256(target)}
        if has_measures(layout):  # an empty file only records that reading positions failed
            outputs[key]["measures"] = layout.relative_to(run).as_posix()

    def write_measures(key: str, source: Path, converter: str, target: Path, layout: Path, pages: int) -> None:
        """scores/<key>.measures.json: where each measure is printed. Optional: the app falls back to
        reading barlines from the page image, so any failure here is only logged and never fails the
        PDF stage. The file is written even then (with no measures), so a later publish of the same
        PDF does not run MuseScore or redraw the TAB again just to fail the same way."""
        boxes, sizes, error = [], [], None
        mpos = out / f"{key}.mpos"
        try:
            if converter == GP5_PDF_CONVERTER:
                boxes, sizes = link_measures(target)
            else:
                subprocess.run([musescore, "-o", str(mpos), str(source)], check=True)
                boxes, sizes = mpos_measures(mpos), pdf_page_sizes(target, pdfinfo, pages)
        except Exception as exc:  # optional output: see above
            boxes, sizes, error = [], [], f"{type(exc).__name__}: {exc}"
            print(f"measure positions for {key} skipped: {error}", flush=True)
        finally:
            mpos.unlink(missing_ok=True)
        if not boxes and error is None:
            error = "no measure positions found"
        write_json(layout, {"version": 1, "unit": "pt", "origin": "top-left", "pages": sizes,
                            "measures": boxes, **({"error": error} if error else {})})

    def render_audio(key: str, source: Path, tracks: list[dict]) -> None:
        def task() -> None:
            export_audio(key, source, tracks)
        render_jobs.append(task)

    def export_audio(key: str, source: Path, tracks: list[dict]) -> None:
        # MuseScore 3's direct MIDI-to-MP3 export can silently render GM guitar
        # and bass programs as piano. Importing to MSCX first preserves patches.
        notation = out / f"{key}_audio.mscx"
        musescore_score(source, notation, musescore, force=force)
        target = out / f"{key}.mp3"
        prior = (previous.get("audio", {}).get("full_band", {}) if key == "band"
                 else previous.get("audio", {}).get("transcribed_only", {}) if key == "transcribed_only"
                 else previous.get("audio", {}).get("instruments", {}).get(key, {}))
        if force or not unchanged(target, notation, prior):
            target.unlink(missing_ok=True)
            subprocess.run([musescore, "-o", str(target), str(notation)], check=True)
        check_mp3(target)
        audio_outputs[key] = {"mp3": target.relative_to(run).as_posix(),
                              "source": notation.relative_to(run).as_posix(),
                              "source_sha256": sha256(notation),
                              "midi_source": source.relative_to(run).as_posix(),
                              "midi_source_sha256": sha256(source),
                              "converter": "musescore-score",
                              "tracks": tracks, "bytes": target.stat().st_size,
                              "sha256": sha256(target)}

    part_midis = {}
    part_tracks = {}
    for part in ("guitar", "bass", "piano", "drums"):
        if part in families:
            part_midis[part] = out / f"{part}.mid"
            part_tracks[part] = export_part_midi(score, part, part_midis[part])
    # Two guitars (skyline lead/rhythm split, or one transcribed + one
    # MIDI-GPT guitar) also get guitar_1/guitar_2 so the app can show each
    # player's part on its own page. guitar.pdf still holds both.
    guitars = [track for track in score.instruments if track.notes and family(track) == "guitar"]
    if guitar_extra_dir is not None and len(guitars) != 2:
        raise ValueError(f"Expected two guitar tracks for separate TAB PDFs, got {len(guitars)}")
    split_guitars = len(guitars) == 2
    if split_guitars:
        for index, track in enumerate(guitars, start=1):
            key = f"guitar_{index}"
            one = copy.deepcopy(score)
            one.instruments = [copy.deepcopy(track)]
            path = out / f"{key}.mid"
            one.write(str(path))
            part_midis[key] = path
            part_tracks[key] = [{"name": str(track.name), "program": int(track.program),
                                 "notes": len(track.notes)}]

    full_render = out / "full_band_render.mid"
    drum_mapping_counts = notation_midi(score, full_render)
    # Chord symbols are an aid: a failure here must not lose the finished score.
    try:
        from chord_symbols import estimate_chords
        chords = estimate_chords(score)
        score_meters = score_bar_meters(score)
        score_bars = len(score_meters)
    except Exception as exc:
        print(f"chord symbols skipped: {exc}", flush=True)
        chords, score_bars, score_meters = {}, None, None
    full_notation = out / "full_band_render.mscx"
    band_notation(full_render, full_notation, musescore, force=force)
    try:
        band_chords(full_notation, chords)
    except Exception as exc:
        print(f"band score chord symbols skipped: {type(exc).__name__}: {exc}", flush=True)
    render("full_band", full_notation, "musescore-score", [musescore, "-o", str(out / "full_band.pdf"), str(full_notation)],
           [{"name": str(t.name), "program": int(t.program), "notes": len(t.notes)} for t in score.instruments if t.notes])
    for part in ("piano", "drums"):
        if part not in families:
            continue
        part_midi = part_midis[part]
        tracks = part_tracks[part]
        render_midi = out / f"{part}_render.mid" if part == "drums" else part_midi
        if part == "drums":
            notation_midi(pretty_midi.PrettyMIDI(str(part_midi)), render_midi)
        notation = out / f"{part}_render.mscx"
        if part == "piano":
            keyboard_notation(render_midi, notation, musescore, force=force, chords=chords)
        else:
            drum_notation(render_midi, notation, musescore, force=force)
        render(part, notation, "musescore-score",
               [musescore, "-o", str(out / f"{part}.pdf"), str(notation)], tracks)

    def single_guitar_pdf(key: str, gp5: Path, keep_track: int | None) -> None:
        guitar = pretty_midi.PrettyMIDI(str(part_midis[key])).instruments[0]
        label, _ = score_part_name(guitar, int(key[-1]))
        prepared_gp5 = out / f"{key}_render.gp5"
        gp5_score(gp5, prepared_gp5, [(label, int(guitar.program))], force=force,
                  keep_track=keep_track, chords=chords, score_bars=score_bars, score_meters=score_meters)
        command = [node, str(gp5_converter), str(prepared_gp5), str(out / f"{key}.pdf"),
                   "--timeout-ms", "180000"]
        if chrome is not None:
            command.extend(("--chrome", str(chrome)))
        render(key, prepared_gp5, GP5_PDF_CONVERTER, command,
               [{"name": key, "source_gp5": gp5.relative_to(run).as_posix(),
                 "source_gp5_sha256": sha256(gp5)}])

    for part in ("guitar", "bass"):
        if part not in families:
            continue
        if part == "guitar" and guitar_extra_dir is not None:
            notation = out / "guitar_render.mscx"
            musescore_score(part_midis["guitar"], notation, musescore, force=force)
            render("guitar", notation, "musescore-score",
                   [musescore, "-o", str(out / "guitar.pdf"), str(notation)],
                   part_tracks["guitar"])
            for key, directory in (("guitar_1", guitar_dir), ("guitar_2", guitar_extra_dir)):
                single_guitar_pdf(key, choose_gp5(directory, key), None)
        else:
            directory = guitar_dir if part == "guitar" else run / "bass"
            gp5 = choose_gp5(directory, part)
            instruments = pretty_midi.PrettyMIDI(str(part_midis[part])).instruments
            labels = [(score_part_name(inst, index if part == "guitar" and len(instruments) > 1 else 0)[0],
                       int(inst.program)) for index, inst in enumerate(instruments, 1)]
            prepared_gp5 = out / f"{part}_render.gp5"
            gp5_score(gp5, prepared_gp5, labels, force=force, chords=chords, score_bars=score_bars,
                      score_meters=score_meters)
            command = [node, str(gp5_converter), str(prepared_gp5), str(out / f"{part}.pdf"),
                       "--timeout-ms", "180000"]
            if chrome is not None:
                command.extend(("--chrome", str(chrome)))
            render(part, prepared_gp5, GP5_PDF_CONVERTER, command,
                   [{"name": part, "source_gp5": gp5.relative_to(run).as_posix(),
                     "source_gp5_sha256": sha256(gp5)}])
            if part == "guitar" and split_guitars:
                # Skyline wrote both guitars into one GP5: publish each track alone.
                import guitarpro
                order = skyline_track_order([t.name for t in guitarpro.parse(str(gp5)).tracks],
                                            [str(t.name) for t in guitars])
                for key, index in zip(("guitar_1", "guitar_2"), order):
                    single_guitar_pdf(key, gp5, index)

    band_audio = out / "band.mid"
    score.write(str(band_audio))
    render_audio("band", band_audio,
                 [{"name": str(track.name), "program": int(track.program), "notes": len(track.notes)}
                  for track in score.instruments if track.notes])
    transcribed = transcribed_only_score(score, manifest)
    if transcribed is not None:
        only_audio = out / "transcribed_only.mid"
        transcribed.write(str(only_audio))
        render_audio("transcribed_only", only_audio,
                     [{"name": str(track.name), "program": int(track.program), "notes": len(track.notes)}
                      for track in transcribed.instruments])
    for part in ("guitar", "bass", "piano", "drums"):
        if part in families:
            render_audio(part, part_midis[part], part_tracks[part])
    if split_guitars:
        for key in ("guitar_1", "guitar_2"):
            render_audio(key, part_midis[key], part_tracks[key])

    # All score, GP5 and MIDI inputs are finalized before export. Each worker
    # writes a distinct target; cap processes to avoid exhausting the CPU Pod.
    if render_workers == 1:
        for task in render_jobs:
            task()
    else:
        with ThreadPoolExecutor(max_workers=render_workers) as pool:
            futures = [pool.submit(task) for task in render_jobs]
            for future in futures:
                future.result()

    extra_keys = ("guitar_1", "guitar_2") if split_guitars else ()
    contract = {"version": 7, "full_score_midi": final.relative_to(run).as_posix(), "full_score_midi_sha256": source_hash,
                "drum_notation_map": {str(k): v for k, v in DRUM_NOTATION_MAP.items()},
                "drum_notation_mapped_counts": {str(k): v for k, v in drum_mapping_counts.items()},
                "full_band": outputs["full_band"],
                "instruments": {part: outputs[part] for part in ("guitar", "bass", "piano", "drums", *extra_keys) if part in outputs},
                "audio": {"full_band": audio_outputs["band"],
                          "instruments": {part: audio_outputs[part] for part in ("guitar", "bass", "piano", "drums", *extra_keys)
                                          if part in audio_outputs}}}
    if transcribed is not None:
        contract["audio"]["transcribed_only"] = audio_outputs["transcribed_only"]
    # When each measure starts in the original recording, for following the uploaded song.
    starts = measure_times(manifest.get("alignment") or {}, int(len(score.get_downbeats())) + 1)
    times_path = out / "measure_times.json"
    if starts:
        write_json(times_path, {"version": 1, "unit": "s", "starts": starts})
        contract["measure_times"] = times_path.relative_to(run).as_posix()
    else:
        times_path.unlink(missing_ok=True)
    contract_path = out / "score_outputs.json"
    write_json(contract_path, contract)
    manifest["score_outputs"] = contract_path.relative_to(run).as_posix()
    manifest["score_publication"] = "complete"
    write_json(manifest_path, manifest)
    # The shared PVC can briefly lag immediately after parallel renderers exit.
    # Confirm the complete contract before reporting publication success.
    for attempt in range(10):
        if publication_ready(run):
            break
        if attempt < 9:
            time.sleep(0.5)
    else:
        raise RuntimeError(f"Published scores did not pass contract validation: {contract_path}")
    return contract


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="completed unified run directory")
    parser.add_argument("--musescore", default="musescore3")
    parser.add_argument("--node", default="node")
    parser.add_argument("--gp5-converter", type=Path,
                        default=Path("/data/rocky-unified/ml/gp5_to_pdf/convert.js"))
    parser.add_argument("--pdfinfo", default="pdfinfo")
    parser.add_argument("--chrome", type=Path, help="optional Chrome executable for GP5-to-PDF")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--render-workers", type=int, default=2,
                        help="parallel PDF/MP3 exports (1-4; default 2)")
    args = parser.parse_args()
    result = publish(args.run.resolve(), args.musescore, args.node,
                     args.gp5_converter.resolve(), args.pdfinfo, args.force, args.chrome,
                     args.render_workers)
    print(json.dumps({"full_band": result["full_band"]["pages"],
                      "instruments": {key: value["pages"] for key, value in result["instruments"].items()},
                      "audio": {"full_band": result["audio"]["full_band"]["mp3"],
                                "instruments": {key: value["mp3"] for key, value in
                                                result["audio"]["instruments"].items()}}}))


if __name__ == "__main__":
    main()
