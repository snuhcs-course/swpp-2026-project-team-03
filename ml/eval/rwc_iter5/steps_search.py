"""Poster v4: find an RWC-P passage where every custom module visibly changes the score (CPU only, 2026-12-10).

For songs where the guitar-count model found the two guitars the reference has, take the 2-bar windows where both
guitars play and the keyboard reduction removes the most notes, and score how much worse the raw MuScriptor MIDI
reads in MuseScore (no beat grid, MIDI default tempo) than the beat-aligned MIDI (mscx_metrics penalty).
Writes /work/rwc-iter5/steps-search/summary.json and, for the best windows, the MIDI slices per step.
Read-only on runs. Written with Claude (AI); experiment script, not part of the app.
"""
import json, math, subprocess, sys, functools, traceback, shutil
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
ROOT = Path("/work/rwc-iter5"); OUT = ROOT / "steps-search"; OUT.mkdir(parents=True, exist_ok=True)
PIPE = next((ROOT / "code" / "pipeline").glob("*/ml/pipeline")); sys.path.insert(0, str(PIPE)); sys.path.insert(0, "/experiment")
subprocess.run = functools.partial(subprocess.run, timeout=600)
import pretty_midi, piano_score, mscx_metrics  # noqa: E402
MS = "musescore3"
SONGS = "P001 P005 P006 P008 P009 P010 P012 P013 P017 P019 P021 P022 P026 P029 P032 P033 P034 P035 P036 P037 P038 P039 P040 P044 P045 P047 P049 P051 P052 P054 P055 P056 P064 P067 P082 P084 P086 P088 P089 P090 P093 P094 P095 P097 P100".split()

def fam(t):
    n = t.name.lower()
    if t.is_drum: return "drums"
    if 32 <= t.program <= 39 or "bass" in n: return "bass"
    if 24 <= t.program <= 31 or "guitar" in n: return "guitar"
    if "vocal" in n: return "vocals"
    return "keys"

def tracks(path, fams):
    return [t for t in pretty_midi.PrettyMIDI(str(path)).instruments if t.notes and fam(t) in fams]

def cut(tracks_, t0, t1, bpm, path, shift=0.0, merge_guitar=False):
    pm = pretty_midi.PrettyMIDI(initial_tempo=bpm); pm.time_signature_changes = [pretty_midi.TimeSignature(4, 4, 0)]
    g = pretty_midi.Instrument(program=25, name="Guitar")
    for t in tracks_:
        notes = [pretty_midi.Note(n.velocity, n.pitch, n.start - t0 + shift, max(n.start + 0.02, min(n.end, t1)) - t0 + shift)
                 for n in t.notes if t0 - 1e-6 <= n.start < t1 - 1e-6]
        if not notes: continue
        if merge_guitar and fam(t) == "guitar": g.notes += notes; continue
        i = pretty_midi.Instrument(program=t.program, is_drum=t.is_drum, name=t.name); i.notes = notes; pm.instruments.append(i)
    if g.notes: g.notes.sort(key=lambda n: n.start); pm.instruments.append(g)
    pm.write(str(path)); return sum(len(t.notes) for t in pm.instruments)

def pen(mid):
    m = mid.with_suffix(".mscx"); subprocess.run([MS, "-o", str(m), str(mid)], check=True, capture_output=True)
    t = mscx_metrics.score_metrics(str(m))["total"]
    return {k: t.get(k, 0) for k in ("penalty", "measures", "notes", "ties", "tuplets", "short_notes", "rests", "multi_voice_measures")}

def count(ts, t0, t1): return sum(1 for t in ts for n in t.notes if t0 <= n.start < t1)

def song(s):
    s = "RWC_" + s; run = ROOT / "runs" / s / "out"; res = {"song": s, "windows": []}
    try:
        sky = run / "guitar" / "skyline_lead_rhythm.mid"
        if not sky.is_file(): return {**res, "skip": "no skyline"}
        al = json.loads((run / "manifest.json").read_text()).get("alignment", {})
        bt = al.get("beat_times") or []
        pa = pretty_midi.PrettyMIDI(str(run / "aligned.mid")); bpm = float(pa.get_tempo_changes()[1][0])
        a_keys, a_gtr = tracks(run / "aligned.mid", {"keys"}), tracks(run / "aligned.mid", {"guitar"})
        r_keys, sky_tr = tracks(run / "aligned_arranged.mid", {"keys"}), tracks(sky, {"guitar"})
        raw = tracks(run / "stems_merged.mid", {"keys", "guitar"})
        res.update(bpm=round(bpm, 2), method=al.get("method"), intro_bars=al.get("intro_bars"))
        if len(bt) < 8: return {**res, "skip": "no beat_times"}
        db = list(pa.get_downbeats()); beat = 60.0 / bpm; grid0 = db[0] - round(db[0] / beat) * beat
        cands = []
        for k in range(len(db) - 2):
            t0, t1 = db[k], db[k + 2]
            na, nr = count(a_keys, t0, t1), count(r_keys, t0, t1)
            g = [count([t], t0, t1) for t in sky_tr]
            labels = sum(1 for t in a_keys if count([t], t0, t1))
            if len(g) >= 2 and min(g) >= 3 and nr >= 6 and labels >= 2:
                cands.append(((na - nr) + 4 * labels, k, na, nr, g, labels))
        cands.sort(reverse=True)
        d = OUT / s; d.mkdir(exist_ok=True)
        for score, k, na, nr, g, labels in cands[:3]:
            t0, t1 = db[k], db[k + 2]; i0, i1 = round((t0 - grid0) / beat), round((t1 - grid0) / beat)
            if i1 >= len(bt): continue
            a0, a1 = bt[i0], bt[i1]
            w = {"bars": [k + 1, k + 2], "keys": [na, nr], "guitars": g, "labels": labels, "audio": [round(a0, 2), round(a1, 2)]}
            cut(raw, a0, a1, 120.0, d / f"w{k+1}_raw.mid", shift=a0 - math.floor(a0 / 2.0) * 2.0, merge_guitar=True)
            cut(a_keys + a_gtr, t0, t1, bpm, d / f"w{k+1}_al.mid", merge_guitar=True)
            w["raw"], w["al"] = pen(d / f"w{k+1}_raw.mid"), pen(d / f"w{k+1}_al.mid")
            w["gain"] = round(w["raw"]["penalty"] - w["al"]["penalty"], 3)
            res["windows"].append(w)
    except Exception as e:  # noqa: BLE001
        res["error"] = repr(e); res["trace"] = traceback.format_exc()[-800:]
    return res

def steps(s, k, bpm):
    """Write all step slices for one window (bars k, k+1)."""
    run = ROOT / "runs" / s / "out"; d = OUT / "picked" / f"{s}_bars{k}-{k+1}"; d.mkdir(parents=True, exist_ok=True)
    al = json.loads((run / "manifest.json").read_text())["alignment"]; bt = al["beat_times"]
    pa = pretty_midi.PrettyMIDI(str(run / "aligned.mid")); db = list(pa.get_downbeats()); beat = 60.0 / bpm
    grid0 = db[0] - round(db[0] / beat) * beat; t0, t1 = db[k - 1], db[k + 1]
    i0, i1 = round((t0 - grid0) / beat), round((t1 - grid0) / beat); a0, a1 = bt[i0], bt[i1]
    sky = tracks(run / "guitar" / "skyline_lead_rhythm.mid", {"guitar"})
    cut(tracks(run / "stems_merged.mid", {"keys", "guitar"}), a0, a1, 120.0, d / "s0raw.mid", shift=a0 - math.floor(a0 / 2.0) * 2.0, merge_guitar=True)
    cut(tracks(run / "aligned.mid", {"keys", "guitar"}), t0, t1, bpm, d / "s1m.mid", merge_guitar=True)
    cut(tracks(run / "aligned.mid", {"keys"}) + sky, t0, t1, bpm, d / "s2.mid")
    cut(tracks(run / "aligned_arranged.mid", {"keys"}) + sky, t0, t1, bpm, d / "s3.mid")
    cut(tracks(run / "full_score.mid", {"keys"}), t0, t1, bpm, d / "s4_keys.mid")
    piano_score.piano_notation(d / "s4_keys.mid", d / "s4_keys.mscx", MS, force=True)
    cut(tracks(run / "full_score.mid", {"guitar"}), t0, t1, bpm, d / "s4_guitars.mid")
    return str(d)

if __name__ == "__main__":
    rows = []
    with ProcessPoolExecutor(4) as ex:
        for r in ex.map(song, SONGS):
            rows.append(r); print(r["song"], r.get("skip") or r.get("error") or [(w["bars"], w["gain"]) for w in r["windows"]], flush=True)
    ws = sorted(((w["gain"], r["song"], w, r.get("bpm")) for r in rows for w in r["windows"]), key=lambda x: -x[0])
    (OUT / "summary.json").write_text(json.dumps({"rows": rows}, indent=1, default=str))
    print("=== TOP WINDOWS (raw penalty - aligned penalty) ===")
    seen = set(); picked = []
    for gain, s, w, bpm in ws[:15]:
        print(json.dumps({"song": s, "bpm": bpm, **w}, default=str))
        if s not in seen and len(picked) < 4: seen.add(s); picked.append((s, w["bars"][0], bpm))
    for s, k, bpm in picked:
        try: print("PICKED", steps(s, k, bpm), flush=True)
        except Exception: print("PICK FAIL", s, k, traceback.format_exc()[-600:], flush=True)
