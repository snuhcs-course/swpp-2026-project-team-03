"""Smoke tests for run_song.align_song, which ml/pipeline/unified.py calls in the align stage.

The pipeline transcribes only some stems for solo practice (the chosen part and drums), so the song may have
no keyboard, no guitar/bass or no drums. Each case must finish, keep every note, and say where the beats
came from.

    python -m pytest experiments/beat-fix/tests
"""
import json
import sys
from pathlib import Path

import pretty_midi
import pytest

HERE = Path(__file__).resolve().parents[1]
ALIGN_DIR = HERE.parents[1] / "ml" / "beat_align"
sys.path.insert(0, str(HERE))
import run_song  # noqa: E402

BEAT = 0.5   # 120 bpm


def song(parts):
    pm = pretty_midi.PrettyMIDI()
    if "drums" in parts:
        d = pretty_midi.Instrument(0, is_drum=True, name="Drums")
        d.notes = [pretty_midi.Note(100, 36 if i % 2 == 0 else 38, BEAT * i + 0.01, BEAT * i + 0.1) for i in range(60)]
        pm.instruments.append(d)
    if "bass" in parts:
        b = pretty_midi.Instrument(33, name="Bass")
        b.notes = [pretty_midi.Note(100, 40, BEAT * i, BEAT * i + 0.4) for i in range(60)]
        pm.instruments.append(b)
    if "piano" in parts:   # more than KEYS_MIN notes, so the keyboard decides the beats
        p = pretty_midi.Instrument(0, name="Piano")
        p.notes = [pretty_midi.Note(90, 60 + i % 12, BEAT / 2 * i, BEAT / 2 * i + 0.2) for i in range(120)]
        pm.instruments.append(p)
    return pm


@pytest.mark.parametrize("parts, beats_from", [
    (("piano", "bass", "drums"), "keyboard"),
    (("piano",), "keyboard"),
    (("bass", "drums"), "guitar/bass"),
    (("bass",), "guitar/bass"),
    (("drums",), "guitar/bass"),
])
def test_align_song_finishes_for_every_part_mix(tmp_path, parts, beats_from):
    beats = [BEAT * i for i in range(64)]
    (tmp_path / "beats.json").write_text(json.dumps({"beats": beats, "downbeats": beats[::4]}))
    midi = tmp_path / "raw.mid"
    raw = song(parts)
    raw.write(str(midi))

    r = run_song.align_song(tmp_path / "beats.json", tmp_path / "out", "song", midi=midi, align_dir=ALIGN_DIR)

    assert Path(r["final"]).is_file()
    assert r["beats_from"] == beats_from
    assert r["note_count"] == sum(len(i.notes) for i in raw.instruments)
    assert r["meter"] == "4/4" and r["beats_per_bar"] == 4 and r["intro_bars"] == []
    assert r["bpm"] == pytest.approx(120, abs=1)
    assert len(r["beat_times"]) >= 2
