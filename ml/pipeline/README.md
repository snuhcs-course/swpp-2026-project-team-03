# ROCKY unified music-processing pipeline

**Use `main` for the complete source.** The pipeline, beat correction, TAB,
generation adapter, mobile clients and server are in one checkout. The former
`ml/unified-pipeline` branch is recorded in the
[source integration guide](../../docs/SOURCE_INTEGRATION.md).

## Processing contract

1. Validate the upload and normalize it to stereo 44.1 kHz WAV.
2. BS-RoFormer SW separates vocals, drums, bass, guitar, piano and other.
3. MuScriptor large transcribes instrument candidates. Keyboard transcription
   uses piano + other with seven piano/organ/synth/brass labels. A note gate
   removes unsupported candidates.
4. Drum sync and Beat This! provide timing. `beat_fix` repairs beats/bars when
   staged; the basic aligner is the fallback. All parts use the resulting grid.
5. The four-score ExtraTrees model selects one/two source guitars for unknown
   lineups. Keyboard arrangement uses audio-chord priors and MIDI evidence.
   Guitar/bass processing produces playable MIDI and GP5/TAB; repeat correction
   refines the lead/rhythm split.
6. MIDI-GPT fills only missing requested parts. Generated piano is pruned using
   external harmony evidence. Generated parts rest in sparse bars under the
   source-instrument rule.
7. Assemble `full_score.mid`; publish PDFs, synthesized MP3s and measure maps.

`unified.py` records **pipeline contract 19**, settings and hashes in
`manifest.json`. Use a fresh run directory after changing source, model or input.
`--resume` is for the same validated configuration. Existing completed results
are not automatically republished by a source merge.

| Artifact | Meaning |
| --- | --- |
| `manifest.json` | Input/configuration, component hashes, stages and decisions |
| `guitar_count.json` | Classifier decision and fallback evidence |
| `keyboard_audio_chord.mid/.json` | Arranged keyboard and audit |
| `guitar/repeat_fix.json` | Repeat-correction changes or skip/failure reason |
| `full_score.mid`, guitar/bass GP5 | Assembled playback and fretted notation inputs |
| `scores/score_outputs.json` | Full/part PDF, MIDI, MP3 and optional measure metadata |

## Runtime layout

The source checkout is distinct from an installed inference environment. The
current CLI defaults refer to the existing SGS layout, not a self-contained
download. Stage the matching source directories before a separately authorized
deployment:

| Source in this checkout | Existing runtime location |
| --- | --- |
| `ml/pipeline/*.py`, `keyboard_arrangement/`, classifier artifacts | `/data/pipeline/` |
| `ml/beat_align/` | `/data/rocky-unified/ml/beat_align/` |
| `experiments/beat-fix/` | `/data/rocky-unified/ml/beat_fix/` |
| `ml/guitar_tab/` including `repeat_fix.py` | `/data/rocky-unified/ml/guitar_tab/` |
| `ml/midigpt/` | `/data/rocky-unified/ml/midigpt/` |
| `ml/gp5_to_pdf/` | `/data/rocky-unified/ml/gp5_to_pdf/` |

The model environment needs MuScriptor, MIDI-GPT, PrettyMIDI, NumPy, SoundFile,
the [keyboard dependencies](requirements-keyboard.txt) and, for historical alpha
paths, [alpha dependencies](requirements-alpha.txt). TAB uses its
[own environment](../guitar_tab/requirements.txt). Supply licensed model weights,
BS-RoFormer config/checkpoint/runtime, Beat This! checkpoint, FFmpeg and CUDA.
Publication additionally uses MuseScore 3, Poppler, Node.js/Chromium and the locked
`ml/gp5_to_pdf` packages. Consult `python unified.py --help` for path overrides.

An already configured runtime can process a new, authorized input with:

```sh
/data/rocky-unified/.venv/bin/python /data/pipeline/unified.py \
  /path/to/authorized-input.wav /path/to/new-run \
  --original unknown --requested keyboard,bass,guitar2,drums
```

`guitar2` requests two guitars. `--personal` selects one instrument type. Use
`--no-publish` to stop after MIDI/GP5. GPU and CPU publication normally run in
separate Pods managed by the [API worker](../../server/README.md).

## Validation and operational boundaries

The [integration checks](../../docs/INTEGRATION_VALIDATION.md) exercise synthetic
and mocked code paths. They do not verify model checkpoints, GPU throughput,
deployed code, production quota or musical accuracy. Inspect actual code/model
hashes and active work before changing a serving PVC or Pod. Record deployment
with [record_deploy.sh](sgs/record_deploy.sh), backup and rollback scope.

The example files under `sgs/` are environment-specific references, not commands
to apply unchanged. `sgs/legacy/` is historical. A source checkout does not create
resources or deploy the service.

Detailed component notes: [keyboard arrangement](keyboard_arrangement/README.md),
[guitar-count models](GUITAR_COUNT_MODELS.md),
[guitar/bass TAB](../guitar_tab/README.md),
[historical pipeline setup and benchmarks](README-legacy.md).

The legacy guide retains older Demucs/demo/three-arm descriptions for provenance.
Use this guide and current source for the integrated default behavior. Scores
remain practice drafts; a valid MIDI/PDF or playable fingering does not establish
correct transcription.
