"""One song, all instruments: beat_fix.py's final configuration, then every part on the same beats and bar lines.

    python experiments/beat-fix/run_song.py --midi song.mid --beats beats.json --out-dir out --name "Song"
    python experiments/beat-fix/run_song.py --keys gated.mid --drums drums_gated.mid --beats beats.json ...

1. Split the MuScriptor MIDI (before alignment) into keyboard parts (piano, organ, synth, string/brass
   ensembles: KEY_PROGRAMS), the other parts (guitar, bass, ...) and drums.
2. Beats and bar phase come from beat_fix.py:
   - keyboard has KEYS_MIN+ notes: the keyboard run with the full configuration (FULL); guitar/bass onsets count
     for the intro fix (--other);
   - otherwise guitar/bass decide the beats (BEATS_ONLY: beat and bar fixes, no note fixes on them).
3. The other parts (and drums, for drum sync) are aligned by align.py on those beats and that bar phase.
   No note-level fixes for them: strum grouping, bass-to-kick anchoring and late-bass pulls were tried on
   guitar/bass and left out (2026-11-29 listening tests).
4. Intro meters (e.g. a 3/4 intro) and the optional tempo map are applied to the merged file.

Output: <name> - final.mid (all parts), <name> - report.json (beat_fix.py's report + the split),
and with --tempo-map <name> - final+tempo.mid. align_song() is the same as a function, for ml/pipeline/unified.py.

Written with Claude (AI); reviewed by Soobin Jo.
"""
import argparse
import copy
import json
import subprocess
import sys
from pathlib import Path

import mido
import pretty_midi

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
KEYS_MIN = 100          # fewer keyboard notes (a few synth/string notes) do not decide the beats
FULL = ["--crash-phase", "--tempo-gaps", "--short-beats", "--check-beats", "--triplets", "--keep-runs",
        "--late-runs", "--bass-anchor"]
BEATS_ONLY = ["--crash-phase", "--tempo-gaps", "--short-beats", "--check-beats"]


def is_key(program):
    return (0 <= program <= 7) or (16 <= program <= 23) or (48 <= program <= 51) or (55 <= program <= 63) \
        or (80 <= program <= 103)


RESOLUTION = 480   # MuScriptor's ticks per beat at 120 bpm; pretty_midi's default (220) rounds note times by up to
                   # ~1 ms, enough to change decisions near thresholds (chord grouping, run detection)


def write_parts(insts, path):
    m = pretty_midi.PrettyMIDI(resolution=RESOLUTION, initial_tempo=120.0)
    m.instruments = [copy.deepcopy(i) for i in insts]
    m.write(str(path))
    return path


def note_tracks(path):
    """Tracks of a MIDI file that hold notes (drop the meta-only conductor track)."""
    return [t for t in mido.MidiFile(str(path)).tracks if any(m.type == "note_on" for m in t)]


def is_drum_track(track):
    return any(m.type == "note_on" and m.channel == 9 for m in track)


def merge(keys_path, band_path, out_path):
    """Keyboard result (its meta track: tempo, meters) + the band's tracks, by ticks (a tempo map stays valid)."""
    k, b = mido.MidiFile(str(keys_path)), mido.MidiFile(str(band_path))
    if k.ticks_per_beat != b.ticks_per_beat:
        raise RuntimeError(f"ticks per beat differ: {k.ticks_per_beat} vs {b.ticks_per_beat}")
    out = mido.MidiFile(ticks_per_beat=k.ticks_per_beat)
    out.tracks = [k.tracks[0]] + [t for t in k.tracks[1:] if not is_drum_track(t)] + note_tracks(band_path)
    out.save(str(out_path))


def align_song(beats, out_dir, name="song", midi=None, keys=None, other=None, drums=None, tempo_map=False,
               compound_as_4=False, align_dir=None):
    """Run one song (see the module docstring). Returns a summary for the pipeline manifest: final (path),
    bpm, meter, note_count, drum_sync_moved, beats_per_bar, beat_offset, beat_period, beat_times, intro_bars.
    Score beat k sits at original beat k - beat_offset, except that the first len(intro_bars) bars have the
    lengths in intro_bars (then beat_offset is 0)."""
    align_dir = Path(align_dir) if align_dir else ROOT / "ml" / "beat_align"
    sys.path.insert(0, str(align_dir))
    sys.path.insert(0, str(HERE))
    import align
    import beat_fix as BF

    out, tmp = Path(out_dir), Path(out_dir) / "_parts"
    tmp.mkdir(parents=True, exist_ok=True)
    if midi:
        full = pretty_midi.PrettyMIDI(str(midi)).instruments
    else:
        full = pretty_midi.PrettyMIDI(str(keys)).instruments
        for extra in (other, drums):
            if extra:
                full += pretty_midi.PrettyMIDI(str(extra)).instruments
    drum_parts = [i for i in full if i.is_drum]
    key_parts = [i for i in full if not i.is_drum and is_key(i.program)]
    if sum(len(i.notes) for i in key_parts) < KEYS_MIN:
        key_parts = []
    rest = [i for i in full if not i.is_drum and not any(i is k for k in key_parts)]
    bj = json.load(open(beats))

    cmd = [sys.executable, str(HERE / "beat_fix.py"), "--beats", str(beats), "--name", name,
           "--out-dir", str(tmp / "beat_fix"), "--align-dir", str(align_dir)]
    if key_parts:
        cmd += ["--keys", str(write_parts(key_parts, tmp / "keys.mid"))] + FULL
        if rest:
            cmd += ["--other", str(write_parts(rest, tmp / "other.mid"))]
    else:
        cmd += ["--keys", str(write_parts(rest, tmp / "guitar_bass.mid"))] + BEATS_ONLY
    if drum_parts:
        cmd += ["--drums", str(write_parts(drum_parts, tmp / "drums.mid"))]
    if compound_as_4:
        cmd += ["--compound-as-4"]
    run = subprocess.run(cmd, capture_output=True, text=True)
    if run.returncode:
        raise RuntimeError(f"beat_fix.py failed: {run.stderr[-2000:]}")
    rep = json.load(open(tmp / "beat_fix" / f"{name} - report.json"))
    beat_list, phase = rep["beat_times"], rep["beats_fix"]["bar_phase"]

    # meter (compound or not) from the raw Beat This! beats and all notes, as align.py decides it
    sub = BF.grid(align, bj["beats"], bj["downbeats"], [n.start for i in full for n in i.notes])[1]
    band_in = write_parts(rest + drum_parts, tmp / "band.mid")
    _, _, bpb, det = BF.grid(align, beat_list, bj["downbeats"],
                             [n.start for i in rest + drum_parts for n in i.notes])
    res = align.align_midi(str(band_in), str(tmp / "band_aligned.mid"), beats=beat_list,
                           downbeats=bj["downbeats"], downbeat_shift=BF._signed((det - phase) % bpb, bpb),
                           compound=(sub == 6))
    if res.beat_offset != phase:
        raise RuntimeError(f"band aligned on bar phase {res.beat_offset}, keyboard on {phase}")
    band = tmp / "band_aligned.mid"
    meter = (rep.get("intro_meter") or {}).get("bars")
    if meter and BF.apply_intro_bars(str(band), str(tmp / "band_meter.mid"), meter, res.beat_offset, bpb):
        band = tmp / "band_meter.mid"
    else:
        meter = None

    final = out / f"{name} - final.mid"
    if key_parts:
        key_out = next((tmp / "beat_fix").glob(f"{name} - 9_*.mid"))   # the one beat_fix.py result
        merge(key_out, band, final)
    else:
        final.write_bytes(band.read_bytes())
    offset = 0 if meter else res.beat_offset
    if tempo_map:
        rep["tempo_map"] = BF.add_tempo_map(str(final), str(out / f"{name} - final+tempo.mid"), res.beat_times,
                                            offset, bpb, res.compound)
    rep["parts"] = {"beats_from": "keyboard" if key_parts else "guitar/bass",
                    "keyboard": [i.name for i in key_parts], "aligned_only": [i.name for i in rest],
                    "drums": len(drum_parts) > 0}
    json.dump(rep, open(out / f"{name} - report.json", "w"), indent=1, ensure_ascii=False)
    return {"final": str(final), "bpm": res.bpm, "meter": res.meter,
            "note_count": sum(len(i.notes) for i in pretty_midi.PrettyMIDI(str(final)).instruments),
            "drum_sync_moved": res.drum_sync.moved_notes if res.drum_sync else 0,
            "beats_per_bar": res.beats_per_bar, "beat_offset": int(offset), "beat_period": res.beat_period,
            "beat_times": list(res.beat_times), "intro_bars": [int(k) for k in meter] if meter else [],
            "beats_from": rep["parts"]["beats_from"]}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--midi", help="whole MuScriptor MIDI before alignment (all parts, drums included)")
    ap.add_argument("--keys", help="keyboard MIDI before alignment (instead of --midi)")
    ap.add_argument("--other", help="guitar/bass/... MIDI before alignment (with --keys)")
    ap.add_argument("--drums", help="drum MIDI before alignment (with --keys)")
    ap.add_argument("--beats", required=True, help="Beat This! JSON")
    ap.add_argument("--out-dir", required=True, type=Path)
    ap.add_argument("--name", required=True)
    ap.add_argument("--tempo-map", action="store_true", help="also write <name> - final+tempo.mid")
    ap.add_argument("--compound-as-4", action="store_true", help="passed to beat_fix.py (e.g. Beautiful Things)")
    ap.add_argument("--align-dir", help="folder with align.py (default: ml/beat_align of this repository)")
    a = ap.parse_args(argv)
    if not (a.midi or a.keys):
        ap.error("give --midi or --keys")
    return align_song(a.beats, a.out_dir, a.name, midi=a.midi, keys=a.keys, other=a.other, drums=a.drums,
                      tempo_map=a.tempo_map, compound_as_4=a.compound_as_4, align_dir=a.align_dir)


if __name__ == "__main__":
    main()
