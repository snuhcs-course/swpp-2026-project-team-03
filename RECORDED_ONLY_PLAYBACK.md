# Transcribed-only playback

## Reproduce and expected behavior

Create a band score with at least one transcribed part and one AI-generated part. Open the full-band score and play it: the unchecked option plays `band.mp3`. Check **Play without AI-generated parts**: playback continues near the same position using `transcribed_only.mp3`. A bar tap and a paused seek must use the selected mix. Individual instrument scores continue to use their own MP3. Unchecking restores the full-band mix. The option is absent for older results and jobs with no transcribed-only MP3.

## Input/output contract

The pipeline reads `full_score.mid` and `manifest.json` (`generated_targets`, plus `guitar_extra_dir` for an AI second guitar). Publication contract v7 optionally adds `audio.transcribed_only` with `scores/transcribed_only.mid` and `scores/transcribed_only.mp3`; the MIDI retains only transcribed tracks. The server exposes its MP3 as optional `transcribed_only_mp3` in the normal and transposed result, and allows download while audio is available. The app downloads and stores it with the other result files. No new endpoint or user-upload format is required.

## Impact, verification, rollback

Eligible jobs render and store one extra synthesized MP3. It follows the existing 24-hour MP3 expiry; publication and key transposition need the pipeline change, while server and app need the optional result field. There is no migration of old results. Pipeline publication tests cover generated piano, generated second guitar, no transcribed tracks, and contract validation (20 passed); server API/progress/expiry tests passed (67); the Android `AudioExpiryTest` and Kotlin build passed. Real MuseScore export and on-device listening have not been exercised for this change.

Roll back the app/server branch and the pipeline branch together, then deploy their preceding versions for new jobs. Existing extra files can expire under the normal audio cleanup; do not delete or rewrite existing jobs as part of rollback. No operating Pod, PVC, database, Secret, or public route was changed in this local implementation.
