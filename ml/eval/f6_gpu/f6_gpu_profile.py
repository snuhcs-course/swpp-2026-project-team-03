"""F6 (Testing Documentation 4.2): GPU utilization and GPU memory per pipeline stage, on gpu05.

Runs the release pipeline (ml/unified-pipeline 354f26c, as deployed on gpu22 since 2026-12-06) on a few RWC-P
songs, one song at a time, as a band-mode request with two guitars (as the RWC-P run of 2026-12-05). While a song
runs, `nvidia-smi` is read every 0.5 s. Each sample is assigned to the pipeline stage that was running at that
moment, using the stage start and end times the pipeline writes to manifest.json (stage_times).

Output (in /work/f6-gpu):
  samples/<song>.csv   time, GPU utilization %, GPU memory used MiB
  stages.json          per song and stage: seconds, mean and max GPU utilization, max GPU memory
  stages.md            the same as a table, plus the stage maximum over all songs

Not measured here: waiting for a free GPU (one song at a time, nothing waits) and PDF/MP3 export
(--no-publish, as in the RWC-P run; export runs on the CPU).

Reuses get_code() and fetch() of run_iter5.py (same configmap).

Written with Claude (AI); measurement script, not part of the app.
"""
import json
import statistics
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

sys.path.insert(0, "/experiment")
import run_iter5 as R  # noqa: E402

ROOT = Path("/work/f6-gpu")
R.ROOT, R.CODE, R.ML, R.AUDIO = ROOT, ROOT / "code", ROOT / "ml", ROOT / "audio"
R.COMMITS = {"pipeline": "354f26c4ab855ad9be0c6120a5ffeb65409e7c41",   # PR #110, deployed on gpu22 2026-12-06
             "main": "12795efff4db8eb38fa7b8e28cc89c4e71730737",       # beat_align, beat_fix (PR #58)
             "guitar_tab": "e180948384c8153d93cfa4ba4e54bab044b3ae3d"}  # same code as b959814 (PR #64)
SONGS = sys.argv[1:] or ["RWC_P001", "RWC_P007", "RWC_P054"]
PERIOD = 0.5


def sampler(path, stop):
    with open(path, "w") as f:
        f.write("t,util_pct,mem_mib\n")
        while not stop.is_set():
            t = time.time()
            out = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used",
                                  "--format=csv,noheader,nounits"], capture_output=True, text=True).stdout
            u, m = [x.strip() for x in out.splitlines()[0].split(",")]
            f.write(f"{t:.3f},{u},{m}\n")
            f.flush()
            stop.wait(max(0.0, PERIOD - (time.time() - t)))


def per_stage(samples, stage_times):
    rows = {}
    for name, st in stage_times.items():
        a, e = st.get("started_at"), st.get("finished_at")
        if a is None or e is None:
            continue
        s = [x for x in samples if a <= x[0] <= e]
        rows[name] = {"seconds": round(e - a, 1), "samples": len(s),
                      "util_mean": round(statistics.mean(x[1] for x in s), 1) if s else None,
                      "util_max": max((x[1] for x in s), default=None),
                      "mem_max_mib": max((x[2] for x in s), default=None)}
    return rows


def main():
    (ROOT / "samples").mkdir(parents=True, exist_ok=True)
    pipe = R.get_code()
    results = {}
    for song in SONGS:
        wav = R.fetch(song)
        with wave.open(str(wav)) as w:
            audio_s = w.getnframes() / w.getframerate()
        out = ROOT / "runs" / song
        if out.exists():
            subprocess.run(["rm", "-rf", str(out)], check=True)
        stop = threading.Event()
        csv = ROOT / "samples" / f"{song}.csv"
        th = threading.Thread(target=sampler, args=(csv, stop), daemon=True)
        th.start()
        t0 = time.time()
        cmd = [R.PY, str(pipe / "unified.py"), str(wav), str(out), "--original", "unknown",
               "--requested", "keyboard,bass,guitar2,drums", "--modules-root", str(R.ML), "--no-publish",
               "--guitar-count-classifier", "extra_trees"]           # transcription workers: default (2), as in the app
        with open(ROOT / f"{song}.log", "w") as f:
            rc = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT).returncode
        total = time.time() - t0
        time.sleep(1.0)
        stop.set()
        th.join()
        samples = [tuple(map(float, l.split(","))) for l in csv.read_text().splitlines()[1:] if l]
        man = json.loads((out / "manifest.json").read_text())
        results[song] = {"rc": rc, "audio_s": round(audio_s, 1), "total_s": round(total, 1),
                         "idle_mem_mib": samples[0][2] if samples else None,
                         "stages": per_stage(samples, man.get("stage_times", {}))}
        R.log(f"{song}: rc={rc} {total:.0f}s for {audio_s:.0f}s of audio")
        for p in out.rglob("*.wav"):
            p.unlink(missing_ok=True)
    (ROOT / "stages.json").write_text(json.dumps({"pipeline": R.COMMITS["pipeline"], "songs": results}, indent=1))

    lines = ["| Song | Audio (s) | Stage | Seconds | GPU util mean % | GPU util max % | GPU memory max (MiB) |",
             "|---|---|---|---|---|---|---|"]
    worst = {}
    for song, r in results.items():
        for st, v in r["stages"].items():
            lines.append(f"| {song} | {r['audio_s']} | {st} | {v['seconds']} | {v['util_mean']} | {v['util_max']} | {v['mem_max_mib']} |")
            w = worst.setdefault(st, {"util_max": 0, "mem_max_mib": 0, "seconds": []})
            w["util_max"] = max(w["util_max"], v["util_max"] or 0)
            w["mem_max_mib"] = max(w["mem_max_mib"], v["mem_max_mib"] or 0)
            w["seconds"].append(v["seconds"])
    lines += ["", "| Stage | Seconds (songs) | GPU util max % | GPU memory max (MiB) |", "|---|---|---|---|"]
    for st, w in worst.items():
        lines.append(f"| {st} | {', '.join(map(str, w['seconds']))} | {w['util_max']} | {w['mem_max_mib']} |")
    (ROOT / "stages.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
