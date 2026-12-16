"""Guitar-count check on RWC-P 89 (2026-12-06). Read-only, CPU.
Prediction: what the ROCKY run decided (/work/rwc-iter5/runs/<song>/out/manifest.json: guitar_count,
original_guitars_inferred), with --original unknown and --guitar-count-classifier extra_trees (run_iter5.py).
Reference: guitar tracks (GM program 24-31) of the RWC aligned MIDI (/data/rwc-eval/refs/RWC-P/<song>.mid).
Two reference definitions are printed, because a MIDI track is not always a separate player:
  tracks  = guitar tracks with >= 50 notes
  together = 2 if two of those tracks sound at the same time in >= 20% of the 0.5 s bins where any guitar sounds
Prints per-song rows and a summary.

Written with Claude (AI); experiment script, not part of the app.
"""
import json
from itertools import combinations
from pathlib import Path

import numpy as np
import pretty_midi

SONGS = [l.strip() for l in open("/experiment/songs89.txt") if l.strip()]
RUNS = Path("/work/rwc-iter5/runs")
REFS = Path("/data/rwc-eval/refs/RWC-P")
BIN = 0.5


def active(inst, n):
    a = np.zeros(n, bool)
    for x in inst.notes:
        a[int(x.start / BIN): int(x.end / BIN) + 1] = True
    return a


rows = []
for s in SONGS:
    pm = pretty_midi.PrettyMIDI(str(REFS / f"{s}.mid"))
    gts = [i for i in pm.instruments if not i.is_drum and 24 <= i.program <= 31 and len(i.notes) >= 50]
    n = int(pm.get_end_time() / BIN) + 2
    acts = [active(i, n) for i in gts]
    anyg = np.any(acts, axis=0) if acts else np.zeros(n, bool)
    best = 0.0
    for a, b in combinations(acts, 2):
        if anyg.sum():
            best = max(best, float((a & b).sum() / anyg.sum()))
    together = 0 if not gts else (2 if best >= 0.2 else 1)
    man = json.loads((RUNS / s / "out" / "manifest.json").read_text())
    rows.append({"song": s, "ref_tracks": len(gts), "ref_together": together, "ref_overlap": round(best, 3),
                 "ref_names": [f"{i.name}|{i.program}|{len(i.notes)}" for i in gts],
                 "guitar_count": man.get("guitar_count"), "original_guitars_inferred": man.get("original_guitars_inferred"),
                 "original_parts": man.get("original_parts"), "generated_targets": man.get("generated_targets")})
print("=== GUITAR COUNT ROWS ===")
for r in rows:
    print(json.dumps(r, ensure_ascii=False))
print("=== DONE", len(rows))
