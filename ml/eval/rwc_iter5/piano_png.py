"""Poster figures from the RWC-P 89 run (2026-12-06), CPU only:
1. PNG pages of the old (MuseScore import) and new (two-hand) piano scores of a few songs, from the .mscx files
   piano_read.py wrote, into /work/rwc-iter5/piano-png/<song>/{old,new}-<page>.png.
2. Pitch histogram per family (guitar / bass / keyboard) over every written note of full_score.mid, printed
   as JSON (for the range-strip figure).

Written with Claude (AI); experiment script, not part of the app.
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path("/work/rwc-iter5")
PIPE = next((ROOT / "code" / "pipeline").glob("*/ml/pipeline"))
sys.path.insert(0, str(PIPE))
import pretty_midi  # noqa: E402
import publish_scores  # noqa: E402

SONGS = ["RWC_P007", "RWC_P002", "RWC_P028", "RWC_P057"]
out = ROOT / "piano-png"
for song in SONGS:
    d = out / song
    d.mkdir(parents=True, exist_ok=True)
    for name in ("old", "new"):
        src = ROOT / "piano-read" / song / f"{name}.mscx"
        subprocess.run(["musescore3", "-r", "130", "-o", str(d / f"{name}.png"), str(src)], check=True, timeout=600)
    print(song, sorted(p.name for p in d.iterdir()), flush=True)

hist = {f: [0] * 128 for f in ("guitar", "bass", "piano")}
songs = 0
for run in sorted((ROOT / "runs").iterdir()):
    full = run / "out" / "full_score.mid"
    if not full.is_file():
        continue
    songs += 1
    for t in pretty_midi.PrettyMIDI(str(full)).instruments:
        if not t.notes:
            continue
        f = publish_scores.family(t)
        if f in hist:
            for n in t.notes:
                hist[f][n.pitch] += 1
print("=== PITCH HIST ===")
print(json.dumps({"songs": songs, "hist": hist}))
