# ROCKY music processing

The complete processing source is integrated on **`main`**, alongside the apps
and API. Historical component branches document provenance; no branch switching
is required to inspect these modules.

| Source | Purpose |
| --- | --- |
| [pipeline](pipeline/README.md) | Separation, transcription, routing, arrangement and publication orchestration |
| [beat_align](beat_align/README.md) | Beat This! alignment, drum sync and meter inference |
| [../experiments/beat-fix](../experiments/beat-fix/README.md) | Production-used beat/bar correction, despite its historical directory name |
| [guitar_tab](guitar_tab/README.md) | Guitar split/repeat correction, fingering, bass TAB and playability |
| [midigpt](midigpt/README.md) | Adapter generating requested missing parts |
| [gp5_to_pdf](gp5_to_pdf/README.md) | Local alphaTab TAB rendering |
| [../eval](../eval/README.md), [eval](eval/) | Evaluation sets, scoring scripts and logs (no audio, not part of the app) |

The pipeline's `--modules-root` runtime contains `beat_align`, `beat_fix`,
`guitar_tab` and `midigpt`. `beat_fix` comes from `experiments/beat-fix`; see the
[staging map](pipeline/README.md#runtime-layout). Preserve complete module
directories, including `guitar_tab/repeat_fix.py`.

Model weights, input recordings, reference scores and per-song output exports
are external to the source distribution. Resolve rights and checkpoint access
before running real inputs. Tests use synthetic fixtures where possible and do
not establish musical accuracy on users' recordings.

[Source revisions](../docs/SOURCE_INTEGRATION.md) ·
[Integration checks](../docs/INTEGRATION_VALIDATION.md)
