# F6: GPU use per pipeline stage (2026-12-11)

Script and Pod file for check F6 in the Wiki
[Testing Documentation](https://github.com/snuhcs-course/swpp-2026-project-team-03/wiki/Testing-Documentation)
(Section 4.2 and the Iteration 5 evaluation table). Measurement code, not part of the app; written with Claude (AI).

`f6_gpu_profile.py` runs the release pipeline (`ml/unified-pipeline` `354f26c`, PR #110) on RWC-P songs one at a
time (default `RWC_P001`, `RWC_P007`, `RWC_P054`) and reads `nvidia-smi` every 0.5 s. Each sample is assigned to
the stage that was running, using the stage times in `manifest.json`. Waiting for a free GPU and PDF/MP3 export
(`--no-publish`) are not measured.

It reuses `get_code()` and `fetch()` from [`../rwc_iter5/run_iter5.py`](../rwc_iter5/run_iter5.py); the Pod file
(`f6-gpu-pod.yaml`) puts both scripts in one configmap. Output (`samples/<song>.csv`, `stages.json`, `stages.md`)
was written to `/work/f6-gpu` on the gpu05 `rocky-work` volume and is not committed.
