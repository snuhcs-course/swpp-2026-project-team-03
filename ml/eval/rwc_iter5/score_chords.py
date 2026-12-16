"""Chord names on the RWC-P 89 run vs the RWC chord annotations (read-only; writes /work/rwc-iter5/scores/chords_*).
Each bar of keyboard_chord_chart.txt is placed in the recording with the beats align.py used
(as publish_scores.measure_times) and compared with the reference chord that covers most of that bar.
"""
import csv, io, json, urllib.request, zipfile
from pathlib import Path

RUNS = Path("/work/rwc-iter5/runs"); OUT = Path("/work/rwc-iter5/scores"); OUT.mkdir(parents=True, exist_ok=True)
ANN_COMMIT = "0a1a6c31dbe73a7f5d44f7caef8cd0999402a4c2"
SONGS = [l.strip() for l in open("/experiment/songs89.txt") if l.strip()]
PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}

def root_pc(name):
    pc = PC[name[0]]
    for ch in name[1:]:
        pc += 1 if ch == "#" else -1 if ch == "b" else 0
    return pc % 12

def ours(symbol):
    """'Ab', 'C#m7', 'Emaj7', 'G5' -> (root pc, 'maj'|'min'|None)."""
    i = 2 if len(symbol) > 1 and symbol[1] in "#b" else 1
    root, suffix = symbol[:i], symbol[i:]
    if suffix in ("m", "m7"): q = "min"
    elif suffix in ("", "7", "maj7"): q = "maj"
    else: q = None  # '5': no third
    return root_pc(root), q

def ref_chord(label):
    """'Ab:min', 'Gb:maj6', 'E:7', 'N' -> (root pc, 'maj'|'min'|None) or None for no chord."""
    if label in ("N", "X", ""): return None
    root, _, qual = label.partition(":")
    root = root.split("/")[0]
    qual = qual.split("/")[0]
    if qual.startswith("min") or qual.startswith("hdim"): q = "min" if qual.startswith("min") else None
    elif qual in ("", "maj", "maj6", "maj7", "7", "9", "maj9", "6"): q = "maj"
    else: q = None  # dim, aug, sus, ...
    return root_pc(root), q

def measure_starts(al, count):
    beats = [float(t) for t in al.get("beat_times") or []]; per = int(al.get("beats_per_bar") or 0)
    off = int(al.get("beat_offset") or 0); intro = [int(k) for k in al.get("intro_bars") or []]
    period = float(al.get("beat_period") or 0) or (beats[-1] - beats[0]) / (len(beats) - 1)
    times = []
    for m in range(count):
        idx = sum(intro[:m]) - off if m < len(intro) else sum(intro) + (m - len(intro)) * per - off
        t = beats[0] + idx * period if idx < 0 else beats[-1] + (idx - len(beats) + 1) * period if idx >= len(beats) else beats[idx]
        times.append(t)
    return times

def ann():
    url = f"https://codeload.github.com/rwc-music/rwc-annotations/zip/{ANN_COMMIT}"
    z = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(url, timeout=120).read()))
    return {Path(n).stem: z.read(n).decode() for n in z.namelist() if "/chords/RWC-P/" in n and n.endswith(".csv")}

refs = ann(); rows = []
for s in SONGS:
    out = RUNS / s / "out"; chart = out / "keyboard_chord_chart.txt"
    r = {"song": s, "bars": 0, "written": 0, "root_ok": 0, "majmin_n": 0, "majmin_ok": 0, "no_ref": 0}
    if not chart.exists() or s not in refs:
        r["note"] = "no chart" if not chart.exists() else "no reference"; rows.append(r); continue
    lines = [l.split("\t") for l in chart.read_text().splitlines() if "\t" in l]
    al = json.load(open(out / "manifest.json"))["alignment"]
    starts = measure_starts(al, len(lines) + 1)
    ref = [(float(a["t_start"]), float(a["t_end"]), a["chord"]) for a in csv.DictReader(io.StringIO(refs[s]), delimiter=";")]
    r["bars"] = len(lines)
    for k, (_, sym) in enumerate(lines):
        if sym in ("-", ""): continue
        r["written"] += 1
        a, b = starts[k], starts[k + 1]
        cover = {}
        for t0, t1, lab in ref:
            o = min(b, t1) - max(a, t0)
            if o > 0: cover[lab] = cover.get(lab, 0) + o
        if not cover: r["no_ref"] += 1; continue
        best = ref_chord(max(cover, key=cover.get))
        if best is None: r["no_ref"] += 1; continue
        mine = ours(sym)
        r["root_ok"] += mine[0] == best[0]
        if mine[1] and best[1]:
            r["majmin_n"] += 1; r["majmin_ok"] += (mine[0] == best[0] and mine[1] == best[1])
    rows.append(r); print(s, r, flush=True)

with open(OUT / "chords_per_song.csv", "w", newline="") as f:
    w = csv.DictWriter(f, ["song", "bars", "written", "root_ok", "majmin_n", "majmin_ok", "no_ref", "note"]); w.writeheader(); w.writerows(rows)
T = {k: sum(r.get(k, 0) for r in rows) for k in ["bars", "written", "root_ok", "majmin_n", "majmin_ok", "no_ref"]}
judged = T["written"] - T["no_ref"]
summary = {"songs_with_chart": sum(r["bars"] > 0 for r in rows), "totals": T,
           "written_share": round(T["written"] / T["bars"], 4) if T["bars"] else None,
           "root_accuracy": round(T["root_ok"] / judged, 4) if judged else None,
           "majmin_accuracy": round(T["majmin_ok"] / T["majmin_n"], 4) if T["majmin_n"] else None}
(OUT / "chords_summary.json").write_text(json.dumps(summary, indent=1))
print("=== CHORD SUMMARY ==="); print(json.dumps(summary, indent=1))
