"""Out-of-range notes by tuning (RWC-P 89, 2026-12-06). Read-only.
Range of a guitar / bass part = lowest open string .. highest open string + 20 frets of its tuning
(ml/guitar_tab/skyline_tab.py TUNINGS, NFRETS = 20; bass_tab.py BASS_TUNINGS). Keyboard: 21..108 (88 keys).
  base  MuScriptor alone (/data/rwc-eval/results/Popular/<song>/muscriptor.mid): no tuning -> standard guitar / 4-string bass
  final ROCKY full_score.mid: each part checked against the tuning.json written next to its TAB
        (AI-generated guitar -> guitar_generated/tuning.json, other guitars -> guitar/, bass -> bass/).

Written with Claude (AI); experiment script, not part of the app.
"""
import json
from collections import Counter
from pathlib import Path

import pretty_midi

SONGS = [l.strip() for l in open("/experiment/songs89.txt") if l.strip()]
RUNS = Path("/work/rwc-iter5/runs")
BASE = Path("/data/rwc-eval/results/Popular")
NFRETS = 20
TUNINGS = {"standard": [64, 59, 55, 50, 45, 40], "half_step_down": [63, 58, 54, 49, 44, 39],
           "drop_d": [64, 59, 55, 50, 45, 38], "bass_standard": [43, 38, 33, 28],
           "bass_half_step_down": [42, 37, 32, 27], "bass_drop_d": [43, 38, 33, 26],
           "bass5_standard": [43, 38, 33, 28, 23]}
KEYS = (21, 108)


def rng(tuning):
    t = TUNINGS[tuning]
    return min(t), max(t) + NFRETS


def family(inst):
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


def tuning_of(out, name):
    p = out / name / "tuning.json"
    try:
        return json.loads(p.read_text())["tuning"]
    except Exception:  # noqa: BLE001
        return None


tot = {k: {f: [0, 0] for f in ("guitar", "bass", "keyboard")} for k in ("base", "final")}
used = Counter()
details = []
for s in SONGS:
    out = RUNS / s / "out"
    for key, path in (("base", BASE / s / "muscriptor.mid"), ("final", out / "full_score.mid")):
        for inst in pretty_midi.PrettyMIDI(str(path)).instruments:
            f = family(inst)
            if f not in tot[key]:
                continue
            if f == "keyboard":
                lo, hi, tun = KEYS[0], KEYS[1], "88 keys"
            elif key == "base":
                tun = "standard" if f == "guitar" else "bass_standard"
                lo, hi = rng(tun)
            else:
                folder = "bass" if f == "bass" else ("guitar_generated" if "ai generated" in inst.name.lower() else "guitar")
                tun = tuning_of(out, folder) or ("standard" if f == "guitar" else "bass_standard")
                lo, hi = rng(tun)
                used[f"{f}:{folder}:{tun}"] += 1
            bad = [n.pitch for n in inst.notes if not lo <= n.pitch <= hi]
            tot[key][f][0] += len(bad)
            tot[key][f][1] += len(inst.notes)
            if bad and key == "final":
                details.append({"song": s, "track": inst.name, "tuning": tun, "range": [lo, hi],
                                "outside": len(bad), "pitches": dict(Counter(bad))})
summary = {}
for k, v in tot.items():
    summary[k] = {f: {"out": a, "notes": b, "share": round(a / b, 5) if b else None} for f, (a, b) in v.items()}
    a = sum(x[0] for x in v.values()); b = sum(x[1] for x in v.values())
    summary[k]["all"] = {"out": a, "notes": b, "share": round(a / b, 5) if b else None}
print("=== OOR BY TUNING ===")
print(json.dumps({"summary": summary, "ranges": {t: rng(t) for t in TUNINGS}, "tracks_by_tuning": dict(used),
                  "final_outside_details": details}, indent=1))
