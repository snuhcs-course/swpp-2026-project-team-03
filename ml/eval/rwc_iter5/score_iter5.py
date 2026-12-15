
"""Score the RWC-P 89 run (iter5): F1 vs MuScriptor alone, downbeat F before/after beat_fix, notes out of range.
Read-only on /data and /work/rwc-iter5/runs; writes /work/rwc-iter5/scores/.
"""
import csv, io, json, math, sys, tempfile, urllib.request, zipfile
from pathlib import Path
sys.path.insert(0, "/data/rwc-eval")
import numpy as np, pretty_midi, mir_eval
import metrics  # /data/rwc-eval/metrics.py (MuScriptor paper metrics)

RUNS = Path("/work/rwc-iter5/runs"); OUT = Path("/work/rwc-iter5/scores"); OUT.mkdir(parents=True, exist_ok=True)
REFS = Path("/data/rwc-eval/refs/RWC-P"); BASE = Path("/data/rwc-eval/results/Popular")
ANN_COMMIT = "0a1a6c31dbe73a7f5d44f7caef8cd0999402a4c2"
SUBSETS = {"live_gt_or_bs": ["RWC_P001", "RWC_P002", "RWC_P004", "RWC_P005", "RWC_P006", "RWC_P007", "RWC_P008", "RWC_P009", "RWC_P010", "RWC_P011", "RWC_P012", "RWC_P013", "RWC_P014", "RWC_P015", "RWC_P016", "RWC_P017", "RWC_P018", "RWC_P019", "RWC_P021", "RWC_P022", "RWC_P023", "RWC_P025", "RWC_P026", "RWC_P027", "RWC_P028", "RWC_P029", "RWC_P032", "RWC_P033", "RWC_P034", "RWC_P035", "RWC_P036", "RWC_P037", "RWC_P038", "RWC_P039", "RWC_P040", "RWC_P041", "RWC_P042", "RWC_P043", "RWC_P044", "RWC_P045", "RWC_P046", "RWC_P047", "RWC_P048", "RWC_P049", "RWC_P050", "RWC_P051", "RWC_P052", "RWC_P053", "RWC_P054", "RWC_P055", "RWC_P056", "RWC_P059", "RWC_P060", "RWC_P061", "RWC_P062", "RWC_P063", "RWC_P064", "RWC_P065", "RWC_P066", "RWC_P067", "RWC_P068", "RWC_P069", "RWC_P070", "RWC_P081", "RWC_P082", "RWC_P083", "RWC_P084", "RWC_P085", "RWC_P086", "RWC_P087", "RWC_P088", "RWC_P089", "RWC_P090", "RWC_P091", "RWC_P093", "RWC_P094", "RWC_P095", "RWC_P097", "RWC_P098", "RWC_P100"], "live_gt_bs_dr": ["RWC_P009", "RWC_P034", "RWC_P035", "RWC_P036", "RWC_P037", "RWC_P038", "RWC_P045", "RWC_P047", "RWC_P051", "RWC_P055", "RWC_P063", "RWC_P065", "RWC_P067", "RWC_P068", "RWC_P070", "RWC_P095", "RWC_P098"]}
SONGS = [l.strip() for l in open("/experiment/songs89.txt") if l.strip()]

# program families (General MIDI): keyboard = piano 0-7 + organ 16-23
def family(inst):
    if inst.is_drum: return "drums"
    p = inst.program
    if 0 <= p <= 7 or 16 <= p <= 23: return "keyboard"
    if 24 <= p <= 31: return "guitar"
    if 32 <= p <= 39: return "bass"
    return "other"
FAMS = ["keyboard", "guitar", "bass", "drums"]

def subset_midi(src, keep, dst):
    pm = pretty_midi.PrettyMIDI(str(src)); out = pretty_midi.PrettyMIDI()
    for inst in pm.instruments:
        if family(inst) in keep: out.instruments.append(inst)
    out.write(str(dst)); return sum(len(i.notes) for i in out.instruments)

def fam_scores(ref, est, tmp):
    """multi F1 on all; multi F1 on the four families; onset F1 per family (drums: drum onset F1)."""
    res = {"multi_all": metrics.score(ref, est)["multi"]["f1"]}
    r4, e4 = tmp / "r4.mid", tmp / "e4.mid"
    subset_midi(ref, set(FAMS), r4); subset_midi(est, set(FAMS), e4)
    res["multi_four"] = metrics.score(r4, e4)["multi"]["f1"]
    for f in FAMS:
        rf, ef = tmp / f"r_{f}.mid", tmp / f"e_{f}.mid"
        nr = subset_midi(ref, {f}, rf); ne = subset_midi(est, {f}, ef)
        if nr == 0:
            res[f] = None; continue  # not in the reference: no F1
        s = metrics.score(rf, ef)
        res[f] = s["drums"]["f1"] if f == "drums" else s["onset"]["f1"]
    return res

def fetch_annotations():
    url = f"https://codeload.github.com/rwc-music/rwc-annotations/zip/{ANN_COMMIT}"
    data = urllib.request.urlopen(url, timeout=120).read()
    z = zipfile.ZipFile(io.BytesIO(data)); beats, chords = {}, {}
    for n in z.namelist():
        if "/beats/RWC-P/" in n and n.endswith(".csv"): beats[Path(n).stem] = z.read(n).decode()
        if "/chords/RWC-P/" in n and n.endswith(".csv"): chords[Path(n).stem] = z.read(n).decode()
    return beats, chords

def ref_downbeats(text):
    rows = list(csv.DictReader(io.StringIO(text), delimiter=";"))
    return np.array([float(r["t"]) for r in rows if str(r["beat"]).strip() == "1"])

def after_downbeats(al):
    """bar starts in original seconds, as publish_scores.measure_times (beat_fix output)."""
    beats = [float(t) for t in al.get("beat_times") or []]; per = int(al.get("beats_per_bar") or 0)
    if len(beats) < 2 or per < 1: return np.array([])
    off = int(al.get("beat_offset") or 0); intro = [int(k) for k in al.get("intro_bars") or []]
    out = []; m = 0
    while True:
        idx = sum(intro[:m]) - off if m < len(intro) else sum(intro) + (m - len(intro)) * per - off
        if idx >= len(beats): break
        if idx >= 0: out.append(beats[idx])
        m += 1
    return np.array(out)

def dbf(ref, est):
    r = mir_eval.beat.trim_beats(ref); e = mir_eval.beat.trim_beats(est)
    if len(r) == 0: return None
    return mir_eval.beat.f_measure(r, e)  # 70 ms window, first 5 s trimmed (mir_eval defaults)

# rough playable ranges (MIDI pitch) for the written parts in full_score.mid
RANGES = {"guitar": (40, 88), "bass": (28, 67), "keyboard": (21, 108)}

def out_of_range(path):
    pm = pretty_midi.PrettyMIDI(str(path)); n = {k: [0, 0] for k in RANGES}
    for inst in pm.instruments:
        f = family(inst)
        if f not in RANGES: continue
        lo, hi = RANGES[f]
        for x in inst.notes:
            n[f][1] += 1
            if not lo <= x.pitch <= hi: n[f][0] += 1
    return n

beats_ann, chords_ann = fetch_annotations()
print("annotations:", len(beats_ann), "beat files,", len(chords_ann), "chord files", flush=True)
rows = []
for s in SONGS:
    out = RUNS / s / "out"; ref = REFS / f"{s}.mid"
    row = {"song": s}
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        b = fam_scores(ref, BASE / s / "muscriptor.mid", td)
        o = fam_scores(ref, out / "stems_merged.mid", td)
    for k, v in b.items(): row[f"base_{k}"] = v
    for k, v in o.items(): row[f"rocky_{k}"] = v
    m = json.load(open(out / "manifest.json")); al = m.get("alignment", {})
    bt = json.load(open(out / "beats.json"))
    row["align_method"] = al.get("method"); row["meter"] = al.get("meter")
    if s in beats_ann:
        refdb = ref_downbeats(beats_ann[s])
        row["db_before"] = dbf(refdb, np.array(bt.get("downbeats", []), dtype=float))
        row["db_after"] = dbf(refdb, after_downbeats(al))
    oor = out_of_range(out / "full_score.mid")
    for f, (bad, tot) in oor.items(): row[f"oor_{f}"] = bad; row[f"notes_{f}"] = tot
    row["original_parts"] = "|".join(m.get("original_parts") or []); row["generated"] = "|".join(m.get("generated_targets") or [])
    rows.append(row); print(s, {k: (round(v, 3) if isinstance(v, float) else v) for k, v in row.items() if k != "song"}, flush=True)

keys = sorted({k for r in rows for k in r}, key=lambda k: (k != "song", k))
with open(OUT / "per_song.csv", "w", newline="") as f:
    w = csv.DictWriter(f, keys); w.writeheader(); w.writerows(rows)

def mean(sel, k):
    v = [r[k] for r in rows if r["song"] in sel and isinstance(r.get(k), (int, float))]
    return (round(float(np.mean(v)), 4), len(v)) if v else (None, 0)
summary = {}
for name, sel in [("all89", set(SONGS)), ("live_gt_or_bs80", set(SUBSETS["live_gt_or_bs"])), ("live_gt_bs_dr17", set(SUBSETS["live_gt_bs_dr"]))]:
    d = {}
    for k in ["multi_all", "multi_four"] + FAMS:
        d[k] = {"muscriptor": mean(sel, f"base_{k}"), "rocky": mean(sel, f"rocky_{k}")}
    d["downbeat_f"] = {"before": mean(sel, "db_before"), "after": mean(sel, "db_after")}
    pairs = [(r["db_before"], r["db_after"]) for r in rows if r["song"] in sel and r.get("db_before") is not None]
    d["downbeat_songs"] = {"better": sum(a > b + 0.005 for b, a in pairs), "same": sum(abs(a - b) <= 0.005 for b, a in pairs), "worse": sum(a < b - 0.005 for b, a in pairs)}
    d["out_of_range"] = {f: [sum(r[f"oor_{f}"] for r in rows if r["song"] in sel), sum(r[f"notes_{f}"] for r in rows if r["song"] in sel)] for f in RANGES}
    summary[name] = d
summary["align_methods"] = {m: sum(r["align_method"] == m for r in rows) for m in {r["align_method"] for r in rows}}
(OUT / "summary.json").write_text(json.dumps(summary, indent=1))
print("=== SUMMARY ==="); print(json.dumps(summary, indent=1))
print("=== PER_SONG_CSV ==="); print((OUT / "per_song.csv").read_text())
# chord sample for the next step
print("=== CHORD_SAMPLE ===")
for p in ["keyboard_audio_chord.json", "keyboard_chord_chart.txt"]:
    q = RUNS / SONGS[0] / "out" / p
    print("--", p); print(q.read_text()[:2500] if q.exists() else "missing")
