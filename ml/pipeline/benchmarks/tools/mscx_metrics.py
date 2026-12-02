#!/usr/bin/env python3
"""Readability metrics for a MuseScore 3 .mscx piano score.

Counts what makes a piano score hard to read: clef changes, extra voices (and
the rests they bring), notes far outside the staff (2+ ledger lines), very
short notes, tuplets, ties, and chords one hand cannot hold.

usage: mscx_metrics.py score.mscx [--json]
"""
from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from collections import Counter

SHORT = {"32nd", "64th", "128th"}


def ledger_heavy(pitch: int, clef: str) -> bool:
    """True when the note needs two or more ledger lines on this clef."""
    if clef.startswith("F"):
        return pitch >= 64 or pitch <= 37
    return pitch <= 58 or pitch >= 84


def ledger_extreme(pitch: int, clef: str) -> bool:
    """True when the note needs three or more ledger lines (hard to read at sight)."""
    if clef.startswith("F"):
        return pitch >= 67 or pitch <= 33
    return pitch <= 54 or pitch >= 88


def staff_metrics(staff: ET.Element, start_clef: str) -> dict:
    m = Counter()
    clef = start_clef
    measures = staff.findall("Measure")
    m["measures"] = len(measures)
    busy = []
    for index, measure in enumerate(measures):
        voices = measure.findall("voice")
        used = 0
        events = 0
        for vi, voice in enumerate(voices):
            has_chord = False
            for el in voice:
                if el.tag == "Clef":
                    t = el.findtext("concertClefType") or el.findtext("subtype") or "G"
                    if index > 0 or vi > 0 or t != clef:
                        if t != clef:
                            m["clef_changes"] += 1
                    clef = t
                elif el.tag == "Chord":
                    has_chord = True
                    events += 1
                    m["chords"] += 1
                    dt = el.findtext("durationType") or ""
                    if dt in SHORT:
                        m["short_notes"] += 1
                    if el.find("dots") is not None:
                        m["dotted"] += 1
                    pitches = []
                    for note in el.findall("Note"):
                        p = int(note.findtext("pitch") or 0)
                        pitches.append(p)
                        m["notes"] += 1
                        if note.find("Accidental") is not None:
                            m["accidentals"] += 1
                        if ledger_heavy(p, clef):
                            m["ledger_heavy"] += 1
                        if ledger_extreme(p, clef):
                            m["ledger_extreme"] += 1
                        for sp in note.findall("Spanner"):
                            if sp.get("type") == "Tie" and sp.find("next") is not None:
                                m["ties"] += 1
                    if len(pitches) > 5 or (pitches and max(pitches) - min(pitches) > 14):
                        m["wide_chords"] += 1
                elif el.tag == "Rest":
                    dt = el.findtext("durationType") or ""
                    if dt != "measure":
                        events += 1
                        m["rests"] += 1
                        if vi > 0:
                            m["voice_rests"] += 1
                elif el.tag == "Spanner" and el.get("type") == "Ottava" and el.find("next") is not None:
                    m["ottavas"] += 1
                elif el.tag == "Tuplet":
                    m["tuplets"] += 1
            if has_chord:
                used += 1
        if used > 1:
            m["multi_voice_measures"] += 1
        busy.append(events)
    m["events"] = sum(busy)
    m["max_events_in_measure"] = max(busy) if busy else 0
    return dict(m)


def score_metrics(path: str) -> dict:
    root = ET.parse(path).getroot()
    score = root.find("Score")
    default = {}
    for part in score.findall("Part"):
        for st in part.findall("Staff"):
            default[st.get("id")] = st.findtext("defaultClef") or "G"
    staves = {}
    for st in score.findall("Staff"):
        sid = st.get("id")
        staves[sid] = staff_metrics(st, default.get(sid, "G"))
    total = Counter()
    for v in staves.values():
        for k, x in v.items():
            if k != "max_events_in_measure" and k != "measures":
                total[k] += x
    total["measures"] = max((v.get("measures", 0) for v in staves.values()), default=0)
    total["staves"] = len(staves)
    t = dict(total)
    t["penalty"] = penalty(t)
    return {"total": t, "staves": staves}


def penalty(t: dict) -> float:
    """Lower is cleaner. Each term is per measure so songs of any length compare."""
    n = max(1, t.get("measures", 1))
    return round(
        3.0 * t.get("clef_changes", 0) / n
        + 2.0 * t.get("multi_voice_measures", 0) / n
        + 1.0 * t.get("voice_rests", 0) / n
        + 0.4 * t.get("ledger_heavy", 0) / n
        + 3.0 * t.get("ledger_extreme", 0) / n
        + 1.0 * t.get("short_notes", 0) / n
        + 1.0 * t.get("tuplets", 0) / n
        + 0.3 * t.get("ties", 0) / n
        + 0.3 * t.get("rests", 0) / n
        + 2.0 * t.get("wide_chords", 0) / n
        + 0.5 * t.get("ottavas", 0) / n, 3)


if __name__ == "__main__":
    res = score_metrics(sys.argv[1])
    if "--json" in sys.argv:
        print(json.dumps(res))
    else:
        print(json.dumps(res["total"], indent=1))
