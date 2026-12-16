"""Out-of-range notes on RWC-P 89 (2026-12-06): MuScriptor alone vs ROCKY, same ranges and families as score_iter5.py.
  base   /data/rwc-eval/results/Popular/<song>/muscriptor.mid   (MuScriptor large on the full mix, the Table 1 baseline)
  stems  /work/rwc-iter5/runs/<song>/out/stems_merged.mid       (ROCKY transcription, before beat alignment / arrangement)
  final  /work/rwc-iter5/runs/<song>/out/full_score.mid         (ROCKY final score; the numbers already on the poster)
Read-only. Prints a JSON summary.

Written with Claude (AI); experiment script, not part of the app.
"""
import json
from pathlib import Path

import pretty_midi

SONGS = [l.strip() for l in open("/experiment/songs89.txt") if l.strip()]
RUNS = Path("/work/rwc-iter5/runs")
BASE = Path("/data/rwc-eval/results/Popular")
RANGES = {"guitar": (40, 88), "bass": (28, 67), "keyboard": (21, 108)}


def family(inst):  # same as score_iter5.py
    if inst.is_drum:
        return "drums"
    p = inst.program
    if 0 <= p <= 7 or 16 <= p <= 23:
        return "keyboard"
    if 24 <= p <= 31:
        return "guitar"
    if 32 <= p <= 39:
        return "bass"
    return "other"


def count(path):
    n = {f: [0, 0, 0, 0] for f in RANGES}  # out, total, below, above
    for inst in pretty_midi.PrettyMIDI(str(path)).instruments:
        f = family(inst)
        if f not in RANGES:
            continue
        lo, hi = RANGES[f]
        for note in inst.notes:
            n[f][1] += 1
            if note.pitch < lo:
                n[f][0] += 1; n[f][2] += 1
            elif note.pitch > hi:
                n[f][0] += 1; n[f][3] += 1
    return n


sources = {"base": lambda s: BASE / s / "muscriptor.mid",
           "stems": lambda s: RUNS / s / "out" / "stems_merged.mid",
           "final": lambda s: RUNS / s / "out" / "full_score.mid"}
tot = {k: {f: [0, 0, 0, 0] for f in RANGES} for k in sources}
missing = {k: [] for k in sources}
songs_with = {k: {f: 0 for f in RANGES} for k in sources}
for s in SONGS:
    for k, path in sources.items():
        p = path(s)
        if not p.is_file():
            missing[k].append(s)
            continue
        c = count(p)
        for f in RANGES:
            for i in range(4):
                tot[k][f][i] += c[f][i]
            songs_with[k][f] += c[f][0] > 0
summary = {k: {f: {"out": v[0], "notes": v[1], "below": v[2], "above": v[3],
                   "share": round(v[0] / v[1], 5) if v[1] else None, "songs_with_any": songs_with[k][f]}
               for f, v in tot[k].items()} for k in sources}
for k in sources:
    o = sum(v[0] for v in tot[k].values()); n = sum(v[1] for v in tot[k].values())
    summary[k]["all"] = {"out": o, "notes": n, "share": round(o / n, 5) if n else None}
print("=== OOR COMPARE ===")
print(json.dumps({"summary": summary, "missing": missing}, indent=1))
