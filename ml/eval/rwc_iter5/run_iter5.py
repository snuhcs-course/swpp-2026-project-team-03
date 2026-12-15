"""RWC-P 89 songs (all RWC-P songs with drums, metadata.csv of rwc-music/rwc-annotations) through the
current ROCKY pipeline on gpu05, for the Iteration 5 / poster evaluation (2026-12-05).

Code (downloaded once, recorded in /work/rwc-iter5/CODE_COMMITS.txt):
  ml/pipeline   ml/unified-pipeline 7f71cef (PR #87)
  ml/beat_align main 12795ef (PR #58); beat_fix = experiments/beat-fix of the same commit
  ml/guitar_tab ml/guitar-tab e180948 (PR #85; code as b959814, PR #64)
  midigpt, gp5_to_pdf: links to the gpu05 install in /data/rocky-unified/ml (not changed)
The gpu05 app (/data/pipeline, /data/rocky-unified/ml) is not modified.

Per song: the original mix is read from the RWC 2.0 ZIP on Zenodo (one member, HTTP ranges), then
  unified.py WAV RUN --original unknown --requested keyboard,bass,guitar2,drums --no-publish
(the band-mode request with two guitars; no PDF/MP3). WAV files (input and stems) are deleted after each song
to save disk. Kept: stems_merged.mid (gated, before beat alignment), beats.json, manifest.json (beat_fix grid),
aligned.mid, full_score.mid, GP5 files, logs. Finished songs are skipped on a rerun.

Written with Claude (AI); experiment script, not part of the app.
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path("/work/rwc-iter5")
CODE, ML, RUNS, AUDIO = ROOT / "code", ROOT / "ml", ROOT / "runs", ROOT / "audio"
PY = "/data/rocky-unified/.venv/bin/python"
REPO = "snuhcs-course/swpp-2026-project-team-03"
COMMITS = {"pipeline": "7f71cef51b3e4534d1b7fbea4abf46ef6e3b8848",
           "main": "12795efff4db8eb38fa7b8e28cc89c4e71730737",
           "guitar_tab": "e180948384c8153d93cfa4ba4e54bab044b3ae3d"}
ZIP_URL = "https://zenodo.org/records/18656623/files/RWC-P.zip?download=1"
PARALLEL = int(os.environ.get("PARALLEL", "2"))
# One MuScriptor process per song (unified.py default: 2). With 4 songs x 2 processes the 80 GB GPU ran out of
# memory on 2026-12-05 (each process about 9-11 GB), so 1 per song keeps 4 songs at once within the GPU.
WORKERS = os.environ.get("WORKERS", "1")
START_GAP = int(os.environ.get("START_GAP", "45"))  # seconds between the first songs' starts
lock = threading.Lock()


def log(msg):
    with lock:
        print(time.strftime("%m-%d %H:%M:%S"), msg, flush=True)


def get_code():
    for name, sha in COMMITS.items():
        dest = CODE / name
        if (dest / ".ok").exists():
            continue
        shutil.rmtree(dest, ignore_errors=True)
        url = f"https://codeload.github.com/{REPO}/tar.gz/{sha}"
        data = urllib.request.urlopen(url, timeout=300).read()
        with tarfile.open(fileobj=io.BytesIO(data)) as t:
            t.extractall(dest)
        (dest / ".ok").write_text(sha)
    top = {n: [p for p in (CODE / n).iterdir() if p.is_dir()][0] for n in COMMITS}
    ML.mkdir(parents=True, exist_ok=True)
    links = {"beat_align": top["main"] / "ml/beat_align",
             "beat_fix": top["main"] / "experiments/beat-fix",
             "guitar_tab": top["guitar_tab"] / "ml/guitar_tab",
             "midigpt": Path("/data/rocky-unified/ml/midigpt"),
             "gp5_to_pdf": Path("/data/rocky-unified/ml/gp5_to_pdf")}
    for name, src in links.items():
        dst = ML / name
        if dst.is_symlink() or dst.exists():
            dst.unlink() if dst.is_symlink() else shutil.rmtree(dst)
        dst.symlink_to(src)
    (ROOT / "CODE_COMMITS.txt").write_text("\n".join(f"{k} {v}" for k, v in COMMITS.items()) + "\n")
    return top["pipeline"] / "ml/pipeline"


def fetch(song):
    from remotezip import RemoteZip
    path = AUDIO / f"{song}.wav"
    if path.exists():
        return path
    AUDIO.mkdir(parents=True, exist_ok=True)
    for attempt in range(1, 5):
        try:
            with RemoteZip(ZIP_URL, timeout=180) as z:
                member = [n for n in z.namelist() if Path(n).name == f"{song}.wav"][0]
                data = z.read(member)
            tmp = path.with_suffix(".part")
            tmp.write_bytes(data)
            tmp.rename(path)
            return path
        except Exception as e:  # noqa: BLE001
            log(f"{song}: download retry {attempt} ({type(e).__name__}: {e})")
            time.sleep(30 * attempt)
    raise RuntimeError("download failed")


def run_song(pipe, song):
    run = RUNS / song
    done = run / "DONE.json"
    if done.exists():
        prev = json.loads(done.read_text())
        if prev.get("rc") == 0:
            return prev
        done.unlink()  # failed before: run again
    run.mkdir(parents=True, exist_ok=True)
    man = run / "out" / "manifest.json"
    if man.exists():
        cfg = json.loads(man.read_text()).get("config", {})
        if str(cfg.get("transcription_workers")) != WORKERS:
            # made by an earlier attempt with other settings: unified.py refuses to resume it
            shutil.rmtree(run / "out")
            log(f"{song}: removed an earlier partial run (transcription_workers {cfg.get('transcription_workers')})")
    # A running song holds about 0.6 GB of WAV until it finishes; wait for room before starting another.
    while shutil.disk_usage(ROOT).free < 1.2e9 and not (run / "out").exists():
        log(f"{song}: waiting for disk space")
        time.sleep(60)
    t0 = time.time()
    try:
        wav = fetch(song)
    except Exception as e:  # noqa: BLE001
        res = {"song": song, "rc": -1, "error": f"download: {e}"}
        done.write_text(json.dumps(res))
        return res
    cmd = [PY, str(pipe / "unified.py"), str(wav), str(run / "out"), "--original", "unknown",
           "--requested", "keyboard,bass,guitar2,drums", "--modules-root", str(ML), "--resume", "--no-publish",
           "--guitar-count-classifier", "extra_trees", "--transcription-workers", WORKERS]
    rc = None
    for attempt in (1, 2):
        with open(run / f"unified-{attempt}.log", "w") as f:
            rc = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT).returncode
        if rc == 0:
            break
        log(f"{song}: unified.py rc={rc} (attempt {attempt})")
        time.sleep(120)  # e.g. GPU memory held by the other songs: wait, then resume
    secs = round(time.time() - t0, 1)
    for p in list(run.rglob("*.wav")) + list(run.rglob("*.mp3")):
        p.unlink(missing_ok=True)
    wav.unlink(missing_ok=True)
    res = {"song": song, "rc": rc, "seconds": secs}
    done.write_text(json.dumps(res))
    log(f"{song}: rc={rc} {secs:.0f}s")
    return res


def main():
    songs = Path(sys.argv[1]).read_text().split()
    RUNS.mkdir(parents=True, exist_ok=True)
    pipe = get_code()
    log(f"code ready: {pipe}; {len(songs)} songs, parallel {PARALLEL}")
    free = shutil.disk_usage(ROOT).free / 1e9
    log(f"/work free {free:.1f} GB")
    if free < 1.5:
        sys.exit("less than 1.5 GB free on /work")
    def staggered(args):
        i, s = args
        if i < PARALLEL:
            time.sleep(i * START_GAP)
        return run_song(pipe, s)
    with ThreadPoolExecutor(PARALLEL) as ex:
        results = list(ex.map(staggered, enumerate(songs)))
    ok = sum(r.get("rc") == 0 for r in results)
    (ROOT / "status.json").write_text(json.dumps({"ok": ok, "total": len(results), "results": results}, indent=1))
    log(f"finished: {ok}/{len(results)} rc=0")


if __name__ == "__main__":
    main()
