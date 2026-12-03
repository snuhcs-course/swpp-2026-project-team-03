#!/usr/bin/env python3
"""Rhythm kept by the two-hand piano arrangement (benchmark 2026-11-27, "원래 리듬 보존율").

Reference: every note of the source MIDI snapped to the sixteenth grid (notes shorter than
half a step dropped, as piano_score.arrange does), as a set of (onset tick, pitch class).
Kept: the share of that set still present in the two hands piano_score.arrange writes.
Pitch class, because folding moves notes by octaves; onset, because the grid is what
changes the rhythm. Measured on the arranged MIDI, before MuseScore draws it.

usage: rhythm_kept.py song.mid [more.mid ...] [--json]
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

import pretty_midi

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # ml/pipeline
import piano_score  # noqa: E402


def rhythm_kept(path: str) -> dict:
    score = pretty_midi.PrettyMIDI(path)
    step = score.resolution * 4 // 16
    reference = {(n.start, n.pitch % 12)
                 for n in piano_score.snap(piano_score.load_notes(score), step, int(0.5 * step))}
    hands, _ = piano_score.arrange(score)
    kept = {(hands.time_to_tick(n.start), n.pitch % 12) for track in hands.instruments for n in track.notes}
    return {"file": path, "reference": len(reference),
            "kept": round(len(reference & kept) / max(1, len(reference)), 4)}


if __name__ == "__main__":
    files = [a for a in sys.argv[1:] if a != "--json"]
    rows = [rhythm_kept(f) for f in files]
    if "--json" in sys.argv:
        print(json.dumps(rows))
    else:
        for row in rows:
            print(f"{row['kept'] * 100:5.1f}%  {row['reference']:6d}  {row['file']}")
        if len(rows) > 1:
            print(f"mean {statistics.mean(r['kept'] for r in rows) * 100:.1f}% over {len(rows)} files")
