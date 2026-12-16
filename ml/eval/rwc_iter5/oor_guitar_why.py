"""Why ROCKY writes more guitar notes below E2 than MuScriptor alone (RWC-P 89, 2026-12-06). Read-only.
For every song: guitar notes below MIDI 40 (E2) in
  base (MuScriptor alone), stems_merged.mid, aligned.mid, full_score.mid (per track name),
and in the RWC reference MIDI (guitar family, and bass family for comparison).
For the final-score notes below E2: does the reference have a note with the same pitch at about the same time
(onset within 100 ms), and in which family (guitar / bass / other)?

Written with Claude (AI); experiment script, not part of the app.
"""
import json
from collections import Counter, defaultdict
from pathlib import Path

import pretty_midi

SONGS = [l.strip() for l in open("/experiment/songs89.txt") if l.strip()]
RUNS = Path("/work/rwc-iter5/runs")
BASE = Path("/data/rwc-eval/results/Popular")
REFS = Path("/data/rwc-eval/refs/RWC-P")
LOW = 40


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


def low_guitar(path):
    if not path.is_file():
        return None
    by = Counter()
    notes = []
    for inst in pretty_midi.PrettyMIDI(str(path)).instruments:
        if family(inst) != "guitar":
            continue
        for n in inst.notes:
            if n.pitch < LOW:
                by[inst.name or f"program {inst.program}"] += 1
                notes.append((n.start, n.pitch))
    return by, notes


rows = []
tot = Counter()
match_tot = Counter()
pitches = Counter()
for s in SONGS:
    out = RUNS / s / "out"
    r = {"song": s}
    for key, path in (("base", BASE / s / "muscriptor.mid"), ("stems", out / "stems_merged.mid"),
                      ("aligned", out / "aligned.mid"), ("final", out / "full_score.mid")):
        res = low_guitar(path)
        r[key] = None if res is None else sum(res[0].values())
        if key == "final" and res:
            r["final_tracks"] = dict(res[0])
            final_notes = res[1]
        tot[key] += r[key] or 0
    tunings = {}
    for tj in sorted(out.rglob("tuning.json")):
        try:
            tunings[str(tj.relative_to(out))] = json.loads(tj.read_text()).get("tuning")
        except Exception as exc:  # noqa: BLE001
            tunings[str(tj.relative_to(out))] = f"error {exc}"
    r["tunings"] = tunings
    if r.get("final"):
        tot["final_low_songs"] += 1
        for v in tunings.values():
            tot[f"tuning_in_low_songs:{v}"] += 1
    ref = pretty_midi.PrettyMIDI(str(REFS / f"{s}.mid"))
    ref_notes = defaultdict(list)
    for inst in ref.instruments:
        f = family(inst)
        for n in inst.notes:
            ref_notes[f].append((n.start, n.pitch))
    r["ref_guitar_below_E2"] = sum(1 for _, p in ref_notes["guitar"] if p < LOW)
    r["ref_guitar_min"] = min((p for _, p in ref_notes["guitar"]), default=None)
    tot["ref_guitar_below_E2"] += r["ref_guitar_below_E2"]
    m = Counter()
    for t, p in final_notes:
        pitches[p] += 1
        hit = "none"
        for f in ("guitar", "bass", "keyboard", "other"):
            if any(abs(t - rt) <= 0.1 and rp == p for rt, rp in ref_notes[f]):
                hit = f
                break
        if hit == "none" and any(abs(t - rt) <= 0.1 and rp % 12 == p % 12 for rt, rp in ref_notes["bass"]):
            hit = "bass (other octave)"
        m[hit] += 1
    r["final_low_match"] = dict(m)
    match_tot.update(m)
    if any(r.get(k) for k in ("base", "stems", "aligned", "final")) or r["ref_guitar_below_E2"]:
        rows.append(r)
print("=== GUITAR BELOW E2 ===")
print(json.dumps({"totals": dict(tot), "final_low_pitches": dict(pitches),
                  "final_low_match_in_reference": dict(match_tot)}, indent=1))
print("=== PER SONG ===")
for r in rows:
    print(json.dumps(r, ensure_ascii=False))
