"""Poster v4 figure: one RWC-P passage after each ROCKY module, in order (CPU only, 2026-12-10).

Reads the 12/5 RWC-P run in /work/rwc-iter5/runs/<song>/out (pipeline 7f71cef). Writes
/work/rwc-iter5/steps-png/<song>/ : inventory + chosen 2-bar windows, and for each window
  s0 MuScriptor only (stems_merged.mid, audio time)      -> keyboard labels + guitar
  s1 + beat & bar alignment (aligned.mid)                 -> keyboard labels + guitar
  s2 + guitar count (skyline lead / rhythm guitars)       -> keyboard labels + guitar 1/2
  s3 + piano / synth refinement (aligned_arranged.mid)    -> one keyboard part + guitar 1/2
  s4 + two-hand notation (full_score.mid, piano_notation) -> two-hand keyboard; guitars separately
as .mid, .mscx and .png (MuseScore 3). Read-only on /data and runs.

Written with Claude (AI); experiment script, not part of the app.
"""
import functools
import json
import subprocess
import sys
import traceback
from pathlib import Path

ROOT = Path("/work/rwc-iter5")
SONG = sys.argv[1] if len(sys.argv) > 1 else "RWC_P009"
RUN = ROOT / "runs" / SONG / "out"
OUT = ROOT / "steps-png" / SONG
OUT.mkdir(parents=True, exist_ok=True)
PIPE = next((ROOT / "code" / "pipeline").glob("*/ml/pipeline"))
sys.path.insert(0, str(PIPE))
subprocess.run = functools.partial(subprocess.run, timeout=900)
import pretty_midi  # noqa: E402
import piano_score  # noqa: E402
import publish_scores  # noqa: E402

MS = "musescore3"
LOG = open(OUT / "log.txt", "w")


def p(*a):
    s = " ".join(str(x) for x in a)
    print(s, flush=True)
    LOG.write(s + "\n")
    LOG.flush()


def fam(t):
    n = t.name.lower()
    if t.is_drum:
        return "drums"
    if 32 <= t.program <= 39 or "bass" in n:
        return "bass"
    if 24 <= t.program <= 31 or "guitar" in n:
        return "guitar"
    if "vocal" in n:
        return "vocals"
    return "keys"


def load(path, fams):
    pm = pretty_midi.PrettyMIDI(str(path))
    return pm, [t for t in pm.instruments if t.notes and fam(t) in fams]


def bpm_of(pm):
    times, tempi = pm.get_tempo_changes()
    return float(tempi[0]) if len(tempi) else 120.0


def cut(tracks, t0, t1, bpm, path):
    pm = pretty_midi.PrettyMIDI(initial_tempo=bpm)
    pm.time_signature_changes = [pretty_midi.TimeSignature(4, 4, 0)]
    for t in tracks:
        nt = pretty_midi.Instrument(program=t.program, is_drum=t.is_drum, name=t.name)
        for n in t.notes:
            if t0 - 1e-6 <= n.start < t1 - 1e-6:
                nt.notes.append(pretty_midi.Note(n.velocity, n.pitch, n.start - t0, max(n.start + 0.02, min(n.end, t1)) - t0))
        if nt.notes:
            pm.instruments.append(nt)
    pm.write(str(path))
    return sum(len(t.notes) for t in pm.instruments)


def render(mid, name):
    mscx = mid.with_suffix(".mscx")
    publish_scores.musescore_score(mid, mscx, MS, force=True)
    subprocess.run([MS, "-r", "130", "-o", str(mid.with_name(name + ".png")), str(mscx)], check=True)


def count(tracks, t0, t1):
    return sum(1 for t in tracks for n in t.notes if t0 <= n.start < t1)


# 1. inventory
for f in sorted(RUN.rglob("*")):
    if f.is_file() and len(f.relative_to(RUN).parts) <= 3:
        p("INV", f.relative_to(RUN), f.stat().st_size)
man = json.loads((RUN / "manifest.json").read_text())
al = man.get("alignment", {})
p("ALIGN keys", sorted(al.keys()))
p("ALIGN", json.dumps({k: v for k, v in al.items() if not isinstance(v, list)})[:1500])
gcf = RUN / "guitar_count.json"
p("GCOUNT", gcf.read_text()[:600] if gcf.is_file() else "none")

raw, aligned, arranged, full = (RUN / n for n in ("stems_merged.mid", "aligned.mid", "aligned_arranged.mid", "full_score.mid"))
sky = next((d / "skyline_lead_rhythm.mid" for d in (RUN / "guitar", RUN / "guitar_compressed") if (d / "skyline_lead_rhythm.mid").is_file()), None)
p("FILES", {x.name: x.is_file() for x in (raw, aligned, arranged, full)}, "skyline:", sky)

pa, a_keys = load(aligned, {"keys"})
_, a_gtr = load(aligned, {"guitar"})
_, r_keys = load(arranged, {"keys"})
pr, raw_tr = load(raw, {"keys", "guitar"})
sky_tr = load(sky, {"guitar"})[1] if sky else a_gtr
pf, f_keys = load(full, {"keys"})
_, f_gtr = load(full, {"guitar"})
bpm = bpm_of(pa)
p("BPM aligned", bpm, "raw", bpm_of(pr), "full", bpm_of(pf), "sky tracks", [t.name for t in sky_tr],
  "aligned key labels", [t.name for t in a_keys], "raw tracks", [t.name for t in raw_tr])
p("first notes aligned/sky/full", min(n.start for t in a_gtr for n in t.notes) if a_gtr else None,
  min(n.start for t in sky_tr for n in t.notes) if sky_tr else None,
  min(n.start for t in f_gtr for n in t.notes) if f_gtr else None)

# 2. choose 2-bar windows: both guitars playing, keyboard reduced the most, several keyboard labels
db = list(pa.get_downbeats())
cands = []
for k in range(len(db) - 2):
    t0, t1 = db[k], db[k + 2]
    na, nr = count(a_keys, t0, t1), count(r_keys, t0, t1)
    g = [count([t], t0, t1) for t in sky_tr]
    labels = sum(1 for t in a_keys if count([t], t0, t1))
    both = len(g) >= 2 and min(g) >= 3
    score = (na - nr) + 4 * labels if both and nr >= 6 else -1
    cands.append((score, k, na, nr, g, labels))
cands.sort(reverse=True)
for c in cands[:12]:
    p("CAND score=%s bar=%d keys %d->%d guitars %s labels %d" % (c[0], c[1] + 1, c[2], c[3], c[4], c[5]))

# beat index -> audio time, for the unaligned step
beat = 60.0 / bpm
grid0 = db[0] - round(db[0] / beat) * beat
bt = al.get("beat_times") or []
if not bt:
    bj = json.loads((RUN / "beats.json").read_text())
    bt = bj.get("beats") or bj.get("beat_times") or []
    p("beat times from beats.json (Beat This!, before beat_fix)", len(bt))
else:
    p("beat times from manifest alignment", len(bt))

picked = [c for c in cands if c[0] >= 0][:2]
summary = {"song": SONG, "bpm": bpm, "windows": []}
for score, k, na, nr, g, labels in picked:
    t0, t1 = db[k], db[k + 2]
    d = OUT / f"bars{k + 1}-{k + 2}"
    d.mkdir(exist_ok=True)
    w = {"bars": [k + 1, k + 2], "keys_notes": [na, nr], "guitars": g, "labels": labels}
    try:
        i0, i1 = round((t0 - grid0) / beat), round((t1 - grid0) / beat)
        a0, a1 = bt[i0], bt[min(i1, len(bt) - 1)]
        w["audio_window"] = [round(a0, 3), round(a1, 3)]
        w["s0"] = cut(raw_tr, a0, a1, 60.0 * (i1 - i0) / (a1 - a0), d / "s0.mid")
        render(d / "s0.mid", "s0")
    except Exception as e:  # noqa: BLE001
        w["s0_error"] = repr(e)
        p(traceback.format_exc())
    for name, tracks in (("s1", a_keys + a_gtr), ("s2", a_keys + sky_tr), ("s3", r_keys + sky_tr), ("s4_guitars", f_gtr)):
        try:
            w[name] = cut(tracks, t0, t1, bpm, d / f"{name}.mid")
            render(d / f"{name}.mid", name)
        except Exception as e:  # noqa: BLE001
            w[name + "_error"] = repr(e)
            p(traceback.format_exc())
    try:
        w["s4_keys"] = cut(f_keys, t0, t1, bpm, d / "s4_keys.mid")
        w["s4_arrange"] = piano_score.piano_notation(d / "s4_keys.mid", d / "s4_keys.mscx", MS, force=True)
        subprocess.run([MS, "-r", "130", "-o", str(d / "s4_keys.png"), str(d / "s4_keys.mscx")], check=True)
    except Exception as e:  # noqa: BLE001
        w["s4_keys_error"] = repr(e)
        p(traceback.format_exc())
    p("WINDOW", json.dumps(w, default=str))
    summary["windows"].append(w)
(OUT / "summary.json").write_text(json.dumps(summary, indent=1, default=str))
p("DONE", sorted(str(x.relative_to(OUT)) for x in OUT.rglob("*.png")))
