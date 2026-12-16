# RWC-P 89-song evaluation of the final pipeline (Iteration 5, 2026-12-05 – 12-10)

Scripts, Pod files and logs for the evaluation reported in the Wiki
[Testing Documentation](https://github.com/snuhcs-course/swpp-2026-project-team-03/wiki/Testing-Documentation)
(Section 3.2, "Final pipeline end to end on RWC-P") and on the final poster.
Experiment code, not part of the app. Written with Claude (AI), as noted in each script.

## What was run

`run_iter5.py` sends the 89 RWC-P songs that have drums (`songs89.txt`, from `metadata.csv` of
`rwc-music/rwc-annotations`) through the pipeline on the gpu05 workspace as a band request with two guitars:

```
unified.py WAV RUN --original unknown --requested keyboard,bass,guitar2,drums --no-publish
```

Code versions (written to `/work/rwc-iter5/CODE_COMMITS.txt` by the run):

| Module | Branch at the time | Commit |
| --- | --- | --- |
| `ml/pipeline` | `ml/unified-pipeline` | `7f71cef` (PR #87) |
| `ml/beat_align`, `beat_fix` | `main` | `12795ef` (PR #58) |
| `ml/guitar_tab` | `ml/guitar-tab` | `e180948` (PR #85; code as `b959814`, PR #64) |
| `midigpt`, `gp5_to_pdf` | the gpu05 install in `/data/rocky-unified/ml` | not changed |

## Files

| Script | Pod file | Log | Purpose |
| --- | --- | --- | --- |
| `run_iter5.py` | `rwc-iter5-pod.yaml` | – | Runs the 89 songs (GPU) |
| `score_iter5.py` | `rwc-score-pod.yaml` | `logs/score_log.txt` | Onset F1 vs MuScriptor alone, downbeat F before/after `beat_fix`, out-of-range notes |
| `score_chords.py` | `rwc-chords-pod.yaml` | `logs/chords_log.txt` | Chord names per bar vs the RWC chord annotations |
| `guitar_count_eval.py` | `rwc-gcount-pod.yaml` | `logs/gcount_log.txt` | Guitar-count decision vs guitar tracks of the RWC MIDI |
| `oor_compare.py` | `rwc-oor-pod.yaml` | `logs/oor_log.txt` | Out-of-range notes, MuScriptor alone vs ROCKY |
| `oor_tuning.py` | `rwc-tun-pod.yaml` | `logs/tun_log.txt` | Out-of-range notes by the TAB tuning of each part |
| `oor_guitar_why.py` | `rwc-why-pod.yaml` | `logs/why_log.txt` | Why guitar notes below E2 appear |
| `piano_read.py` (uses `mscx_metrics.py`) | `rwc-piano-pod.yaml` | `logs/piano_log.txt` | Piano score readability: MuseScore import vs two-hand score |
| `piano_png.py` | `rwc-png-pod.yaml` | `logs/png_log.txt` | Poster figures (score pages, pitch histograms) |
| `steps_search.py`, `steps_png.py` | `rwc-search-pod.yaml`, `rwc-steps-pod.yaml` | – | Poster figure: one passage after each module |
| – | `rwc-files-pod.yaml` | – | Small Pod for copying results out with `kubectl cp` |

Each Pod file starts with the `kubectl create configmap` and `kubectl apply` commands that were used.
The paths inside (`/data`, `/work`, `ferrari`) are those of the team's SGS workspace.

## Not in the repository

- RWC audio: read from the RWC 2.0 ZIP on Zenodo during the run; not committed.
- Reference MIDI and annotations: `rwc-music/rwc-annotations` (commit `0a1a6c3`), on the volume in `/data/rwc-eval/refs`.
- `score_iter5.py` imports `metrics.py` (the team's RWC scorer with the MuScriptor paper metrics) from `/data/rwc-eval`
  on the volume. The same scorer is used by [`eval/rwc_separation`](../../../eval/rwc_separation/).
- Per-song outputs (`/work/rwc-iter5/runs`, figures): on the gpu05 `rocky-work` volume.
