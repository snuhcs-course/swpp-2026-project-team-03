"""Piano score readability on the RWC-P 89 run (iter5, 2026-12-06): MuseScore's own MIDI import (the old
keyboard PDF) vs the two-hand grand staff the app draws now (piano_score.piano_notation), same keyboard MIDI.

Input: /work/rwc-iter5/runs/<song>/out/full_score.mid, keyboard tracks exported as publish_scores does
(export_part_midi, family "piano"). Code: /work/rwc-iter5/code/pipeline/*/ml/pipeline (ml/unified-pipeline 7f71cef, the
pipeline the RWC-P numbers on the poster come from). Metrics: ml/pipeline/benchmarks/tools/mscx_metrics.py
(ml/unified-pipeline 0bdd767, ledger lines by spelling), rhythm kept as in tools/rhythm_kept.py.
Writes /work/rwc-iter5/piano-read/<song>/{old,new}.mscx and /work/rwc-iter5/scores/piano_read.json.
Read-only on /data and /work/rwc-iter5/runs. Chord names are not added (they do not change the metrics).

Written with Claude (AI); experiment script, not part of the app.
"""
import functools
import json
import subprocess
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path("/work/rwc-iter5")
RUNS, OUT, SCORES = ROOT / "runs", ROOT / "piano-read", ROOT / "scores"
PIPE = next((ROOT / "code" / "pipeline").glob("*/ml/pipeline"))  # run_iter5.py get_code(): 7f71cef
sys.path.insert(0, str(PIPE))
sys.path.insert(0, "/experiment")
subprocess.run = functools.partial(subprocess.run, timeout=900)  # a hung MuseScore must not stop the run

import pretty_midi  # noqa: E402
import piano_score  # noqa: E402
import publish_scores  # noqa: E402
import mscx_metrics  # noqa: E402

MS = "musescore3"
KEYS = ["penalty", "measures", "staves", "notes", "clef_changes", "multi_voice_measures", "voice_rests",
        "ledger_heavy", "ledger_extreme", "wide_chords", "short_notes", "tuplets", "ties", "rests", "ottavas"]


def rhythm_kept(path: Path) -> float:
    score = pretty_midi.PrettyMIDI(str(path))
    step = score.resolution * 4 // 16
    ref = {(n.start, n.pitch % 12) for n in piano_score.snap(piano_score.load_notes(score), step, int(0.5 * step))}
    hands, _ = piano_score.arrange(score)
    kept = {(hands.time_to_tick(n.start), n.pitch % 12) for t in hands.instruments for n in t.notes}
    return round(len(ref & kept) / max(1, len(ref)), 4)


def one(song: str) -> dict:
    t0 = time.time()
    res = {"song": song}
    try:
        full = RUNS / song / "out" / "full_score.mid"
        if not full.is_file():
            return {**res, "skip": "no full_score.mid"}
        score = pretty_midi.PrettyMIDI(str(full))
        keys = [t for t in score.instruments if t.notes and publish_scores.family(t) == "piano"]
        if not keys:
            return {**res, "skip": "no keyboard part"}
        res["generated"] = any(t.name.lower().startswith("ai generated piano") for t in keys)
        res["tracks"] = [t.name for t in keys]
        d = OUT / song
        d.mkdir(parents=True, exist_ok=True)
        src = d / "piano.mid"
        publish_scores.export_part_midi(score, "piano", src)
        old, new = d / "old.mscx", d / "new.mscx"
        publish_scores.musescore_score(src, old, MS, force=True)
        res["arrange"] = piano_score.piano_notation(src, new, MS, force=True)
        for name, path in (("old", old), ("new", new)):
            tot = mscx_metrics.score_metrics(str(path))["total"]
            res[name] = {k: tot.get(k, 0) for k in KEYS}
        res["rhythm_kept"] = rhythm_kept(src)
    except Exception as exc:  # noqa: BLE001
        res["error"] = f"{type(exc).__name__}: {exc}"
        res["trace"] = traceback.format_exc()[-1500:]
    res["secs"] = round(time.time() - t0, 1)
    return res


def summary(rows: list[dict]) -> dict:
    out = {"songs": len(rows)}
    for name in ("old", "new"):
        tot = {k: sum(r[name][k] for r in rows) for k in KEYS if k != "penalty"}
        bars = max(1, tot["measures"])
        out[name] = {
            "mean_penalty": round(sum(r[name]["penalty"] for r in rows) / max(1, len(rows)), 3),
            "totals": tot,
            "per_measure": {k: round(v / bars, 4) for k, v in tot.items() if k not in ("measures", "staves", "notes")},
            "mean_staves": round(tot["staves"] / max(1, len(rows)), 2),
            "songs_with_clef_change": sum(r[name]["clef_changes"] > 0 for r in rows),
            "songs_with_multi_voice": sum(r[name]["multi_voice_measures"] > 0 for r in rows),
        }
    out["new_penalty_lower"] = sum(r["new"]["penalty"] < r["old"]["penalty"] for r in rows)
    out["new_penalty_higher"] = sum(r["new"]["penalty"] > r["old"]["penalty"] for r in rows)
    out["mean_rhythm_kept"] = round(sum(r["rhythm_kept"] for r in rows) / max(1, len(rows)), 4)
    out["min_rhythm_kept"] = min((r["rhythm_kept"] for r in rows), default=None)
    return out


if __name__ == "__main__":
    songs = [s.strip() for s in Path("/experiment/songs89.txt").read_text().split() if s.strip()]
    SCORES.mkdir(parents=True, exist_ok=True)
    rows = []
    with ProcessPoolExecutor(4) as ex:
        for i, r in enumerate(ex.map(one, songs), 1):
            rows.append(r)
            tag = r.get("skip") or r.get("error") or (
                f"gen={r['generated']} penalty {r['old']['penalty']} -> {r['new']['penalty']} "
                f"clef {r['old']['clef_changes']}->{r['new']['clef_changes']} "
                f"multivoice {r['old']['multi_voice_measures']}->{r['new']['multi_voice_measures']} "
                f"ledger3 {r['old']['ledger_extreme']}->{r['new']['ledger_extreme']} kept {r['rhythm_kept']}")
            print(f"[{i}/{len(songs)}] {r['song']} {r.get('secs')}s {tag}", flush=True)
    ok = [r for r in rows if "old" in r and "new" in r]
    result = {"all": summary(ok),
              "transcribed": summary([r for r in ok if not r["generated"]]),
              "generated": summary([r for r in ok if r["generated"]]),
              "skipped": [(r["song"], r["skip"]) for r in rows if "skip" in r],
              "errors": [(r["song"], r["error"]) for r in rows if "error" in r],
              "rows": rows}
    (SCORES / "piano_read.json").write_text(json.dumps(result, indent=1, ensure_ascii=False))
    print("pipeline code:", PIPE)
    print("=== PIANO READ SUMMARY ===")
    print(json.dumps({k: result[k] for k in ("all", "transcribed", "generated", "skipped", "errors")},
                     indent=1, ensure_ascii=False))
    print("=== PER_SONG ===")
    for r in ok:
        print(json.dumps({"song": r["song"], "gen": r["generated"], "old": r["old"], "new": r["new"],
                          "kept": r["rhythm_kept"]}))
