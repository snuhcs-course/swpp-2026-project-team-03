# Piano and synth arrangement: soft chord

This is the selected **all labels merged, soft chord score** arrangement. It is used by `ml/pipeline/unified.py` when the keyboard stem is transcribed. The source is the GPU experiment's `soft_chord` path; the alternative hard filter is excluded.

## Input and output

The pipeline adds the separated `piano.wav` and `other.wav` sample by sample as floating point audio. MuScriptor receives that WAV with `acoustic_piano,electric_piano,organ,synth_strings,synth_lead,synth_pad,brass_section`. Its seven labeled tracks pass the existing note gate. The band MIDI and a keyboard-only copy are aligned with Beat This! and drum timing. `arrange(raw_keyboard.mid, aligned_keyboard.mid, duration_sec, output.mid)` reads the gated pre-alignment and aligned keyboard copies. It writes one playable GM program 0 piano track and a JSON-compatible report with input and output hashes, coverage, filtering, chord evidence, and reduction counts. If no keyboard notes remain, it writes an empty MIDI so the existing MIDI-GPT missing-part path can run.

The arrangement groups acoustic and electric piano, removes isolated short attacks, merges per-label duplicates and reattacks, and protects dense or repeated riff cells. Every remaining label contributes note candidates. Each candidate is scored by whole-song sounding duration, the current bar, the surrounding two bars, repeated melodic phrases, riff evidence, cross-label agreement, and compatibility with chords inferred from all candidates. Lower-scoring notes are removed when notes collide or violate two hands, five notes per hand, or fourteen semitones per hand. Chord incompatibility reduces a score; it does not delete a note outright.

`aligned_arranged.mid` replaces the seven source labels with this single keyboard track while keeping the other aligned parts. Downstream TAB, missing-part generation, full-score assembly, and publication read this file. Assembly skips a second keyboard reduction because this track has already passed the selected arrangement's playable-note audit.

If an original lineup explicitly excludes keyboard, MuScriptor skips this stem
and MIDI-GPT supplies a requested keyboard. Unexpected GM piano (0–7) or organ
(16–23) programs in a keyboard transcription are folded into the supported
piano or organ labels before arrangement; the original tracks are all removed
when the arranged track replaces them.

## Deployment checklist

Deploy `unified.py` and the complete `keyboard_arrangement/` directory together
to `/data/pipeline` on each serving PVC. Verify that the seven Python files in
`KEYBOARD_ARRANGEMENT_FILES` are present and match the intended commit before
starting app jobs. The app sends `--original unknown`, so `Runner.__init__`
hashes these files for every app job, including songs with no keyboard; a
missing file fails the job at startup. Keep the previous pipeline version
available for rollback.

## Reproduction and checks

Run the normal `ml/pipeline/unified.py` command on GPU05 in a new output directory. The run manifest records stage completion and prevents resuming an older pipeline contract. Inspect `stems/piano_other.wav`, `stem_midi/piano.mid`, `keyboard_raw.mid`, `keyboard_aligned.mid`, `keyboard_soft_chord.mid`, `keyboard_soft_chord.json`, `aligned_arranged.mid`, and `full_score.mid`. The `keyboard_soft_chord` stage rereads the MIDI and audits the hand limits. Run `pytest ml/pipeline/tests/test_keyboard_soft_chord.py ml/pipeline/tests/test_unified.py ml/pipeline/tests/test_personal_focus.py` in the pipeline environment before deployment.

The prior GPU experiment completed its input/output hash and playable-note audits. Listening UAT favored this soft-chord output over the other arrangements. This PR changes the orchestration, so a fresh GPU05 end-to-end alpha run and listening beta UAT are still required before merging or deploying. Verify a synth-dominant song, a piano-dominant song, an absent-keyboard song, and a personal keyboard request. Compare the published MIDI, PDF, and MP3 and confirm drum alignment and the selected riff parts.

Known follow-up: beat_fix can report `alignment.intro_bars` for an intro in a
different meter, but the arrangement currently derives its bar boundaries from
the aligned MIDI's `get_downbeats()`. Its intro bar context may therefore be
shifted. Check such intros during listening UAT before relying on their local
scores. The current alignment emits one tempo, which the riff, motif, and chord
features use; a future tempo map also requires local beat lengths before use.

Rollback: revert this PR or deploy the preceding pipeline commit, then run affected jobs in new output directories. Previous output directories and PVC data remain untouched. Because the pipeline contract has changed, old runs are not resumed with this code.
