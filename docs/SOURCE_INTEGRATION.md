# Final source integration

**Use `main` to review the complete ROCKY source.** It contains the mobile clients,
API, processing pipeline, beat correction, guitar/bass TAB and MIDI-GPT adapter in
one checkout. `app/my-band` was the mobile/API integration branch; it did not
contain the complete processing system.

## Source provenance

The integration preserves the histories of these component revisions:

| Component | Former branch | Integrated revision |
| --- | --- | --- |
| Beat alignment and beat/bar correction | `main` | `9b41d8fcfe6b70f1b77a589309a45033baa68647` |
| Android, iOS, shared core and FastAPI | `app/my-band` | `de95affaa3c993b9284c1db13767b5d81cd736e5` |
| Unified processing and score publication | `ml/unified-pipeline` | `16757ea850cd900183168a8e548a93beb2b0b487` |
| Guitar/bass TAB and repeat correction | `ml/guitar-tab` | `dc7c7855fefdc1ea6288dbbe20c905e4ef2f8e2f` |
| MIDI-GPT missing-part adapter | `feature/midigpt` | `d8b12fec1c3c8b2a0d0ba9bd4990496cfbefb9f6` |

Runtime source files retain their component versions. Integration resolves the
root ignore rules and replaces outdated entry documentation. Per-song result
exports and IDE metadata are omitted from the integrated working tree; historical
component commits remain available. No production deployment is performed by
merging this source integration.

## Review boundaries

The final beta binary was **Android 1.11 (12)**, built from
`147f06b315523d4a78cd38d38854107b68c9155f`. Its processing revision was
`354f26c4ab855ad9be0c6120a5ffeb65409e7c41`. The iOS/KMP port and later source
fixes are included here but were outside that beta cohort. See the
[Release Readiness Report](https://github.com/snuhcs-course/swpp-2026-project-team-03/wiki/Release-Readiness-Report)
for the evaluated build and its limits.

The integration includes the merged mixed-beat-level correction (#117), repeat
correction (#119), generated-piano harmony refinement (#102), generated-part
rests (#110), shared-score repair (#111) and iOS/KMP foundation (#114).

At integration preparation, these follow-ups remain separate open PRs:

| PR | Scope |
| --- | --- |
| [#116](https://github.com/snuhcs-course/swpp-2026-project-team-03/pull/116) | Further iOS UI, ratings and optional remote notifications |
| [#118](https://github.com/snuhcs-course/swpp-2026-project-team-03/pull/118) | Private Library folders on Android and iOS |
| [#108](https://github.com/snuhcs-course/swpp-2026-project-team-03/pull/108), [#109](https://github.com/snuhcs-course/swpp-2026-project-team-03/pull/109) | Transcribed-only playback mix and selection UI |

## Branch use

`main` is the complete review and integration entry point. The former component,
iteration-demo and experiment branches preserve their historical scope. They are
not alternate complete final builds. Start new integrated work from `main` and
target `main` unless an existing component PR explicitly requires another base.
Open follow-up PR bases are retained so their authors can rebase deliberately.

The stable `final-source-2026-12-15` tag identifies this source integration once
merged. It identifies source for review, not the beta APK or a commercial release.

## Commits after the tag

`main` may move past `final-source-2026-12-15` with documentation and evaluation material
only: historical notes are marked, module guides are updated, and evaluation files are added
— the evaluation set and its scripts (`eval/`, from `ml/eval-set` at `7618d93`) and the
Iteration 5 evaluation scripts and logs (`ml/eval/rwc_iter5/`, `ml/eval/f6_gpu/`), and the
MIDI-GPT Iteration 1 evaluation results (`ml/midigpt/results/`). These add
no runtime source; the tag still identifies the validated source.

## Verification and rollback

Validation commands and their environment are recorded in
[INTEGRATION_VALIDATION.md](INTEGRATION_VALIDATION.md). GPU inference and production
rollout require external model files, a configured runtime and separate checks.

The previous main revision is
`9b41d8fcfe6b70f1b77a589309a45033baa68647`. If this integration needs to be undone,
revert its main merge commit with `git revert -m 1 <integration-merge-commit>` via
a PR. Do not force-reset shared branches. Existing component branches and
deployed PVC files remain available independently of the integration.
