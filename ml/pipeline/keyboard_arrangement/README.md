# Piano and synth arrangement: audio chord prior

The unified pipeline arranges the seven MuScriptor keyboard labels into one playable GM program 0 part. It first estimates chords from the **piano+other WAV**, independently of the transcription, then uses those chords to guide note reduction. The team's listening review preferred the corresponding GPU experiment for retaining the main melody while removing most audible stray notes. The integrated pipeline still needs its own end-to-end listening check.

## Input and output

`piano.wav` and `other.wav` are added sample by sample. MuScriptor receives the combined WAV with `acoustic_piano,electric_piano,organ,synth_strings,synth_lead,synth_pad,brass_section` hints. The existing note gate and drum-synced Beat This! alignment produce `keyboard_raw.mid` and `keyboard_aligned.mid`. `audio_chord.arrange(raw_midi, aligned_midi, combined_wav, duration_seconds, output_midi)` writes one playable piano track and a JSON-compatible report.

The pipeline stores `keyboard_audio_chord.mid`, `keyboard_audio_chord.json`, and `keyboard_chord_chart.txt`. The JSON report includes source hashes, per-bar audio chord symbols, confidence values, MIDI chord fallback evidence, rejected-note counts, and the two-hand audit. The text chart uses one-based bar numbers; `-` means the audio chord was not confident enough, so the MIDI-derived prior may have been used for reduction. An empty keyboard transcription yields an empty MIDI and lets the existing MIDI-GPT missing-part path run.

`aligned_arranged.mid` replaces the seven source labels with the single keyboard track while retaining all other aligned parts. Downstream TAB, missing-part generation, full-score assembly, and publication use that file. Assembly skips another keyboard reduction because this track has already passed the playable-note audit.

## Note selection

The WAV is converted to mono 11,025 Hz. Bar-wise chroma from 75–1,600 Hz is compared with major, minor, power, dominant-seven, major-seven, and minor-seven templates. An audio chord is adopted only when similarity is at least 0.70 and the margin over another root is at least 0.045. Other bars use the existing MIDI-derived chord prior.

The prior arrangement's acoustic/electric piano grouping, isolated-burst removal, per-label duplicate and reattack cleanup, whole-song and local sounding duration, repeated melodic phrase evidence, riff protection, cross-label support, and two-hand/five-notes-per-hand/fourteen-semitone-per-hand limits remain. On an audio-confident bar, a chord tone receives +0.18 and a non-chord tone -0.20 in the ranking score. On a fallback bar the old +0.10/-0.12 values remain. Only a non-chord note shorter than half a beat with no repetition, protected riff, local support, or cross-label copy is removed before ranking. Thus an intentional passing tone is not automatically deleted merely for lying outside the inferred chord.

If an original lineup explicitly excludes keyboard, MuScriptor skips this stem and MIDI-GPT supplies a requested keyboard. Unexpected GM piano (0–7) or organ (16–23) programs in a keyboard transcription are folded into supported labels before arrangement.

## Deployment, verification, and rollback

Deploy `unified.py` and the complete `keyboard_arrangement/` directory together to `/data/pipeline` on each serving PVC. `KEYBOARD_ARRANGEMENT_FILES` hashes all arrangement modules, including `audio_chord.py` and `audio_chords.py`, in the job manifest. The pipeline contract was bumped, so old run directories are not resumed with this code. The model environment needs the existing `numpy`, `scipy`, `soundfile`, and `pretty_midi` packages.

Run the focused arrangement, routing, and personal-mode tests before deployment. Reproduce an app job in a new GPU output directory and inspect `stems/piano_other.wav`, `keyboard_raw.mid`, `keyboard_aligned.mid`, `keyboard_audio_chord.mid`, its JSON and text chart, `aligned_arranged.mid`, and the published MIDI/PDF/MP3. Check synth-dominant, piano-dominant, absent-keyboard, and personal-keyboard cases, including drum alignment, preserved riffs, and the playable-note audit. The previous GPU experiment passed input/output hash and MIDI hand-limit checks; this PR's integrated orchestration has not yet been run end to end on GPU05 or GPU22.

Rollback by deploying the preceding pipeline commit and starting affected jobs in new output directories. Existing PVC results and app data are untouched. The current bar context follows aligned MIDI downbeats; an intro in a different meter and any future variable tempo map still need focused listening and timing checks.
