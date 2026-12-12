from pathlib import Path
import json
import shutil
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
import xml.etree.ElementTree as ET

import numpy as np
import pretty_midi
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from unified import Runner, STEMS, TRANSCRIBE_STEMS, assemble, cli, describe_tracks, guitar_case, guitars_to_make, guide_generated_piano, merge_stem_midis, merge_tracks, normalize_generated, parse_lineup, present_parts, tab_ready  # noqa: E402
from publish_scores import publication_ready, publish, transcribed_only_score  # noqa: E402


def instrument(program, name, *, drum=False):
    inst = pretty_midi.Instrument(program, is_drum=drum, name=name)
    inst.notes.append(pretty_midi.Note(100, 60 if not drum else 36, 0.0, 0.4))
    return inst


def fake_score_export(cmd):
    # musescore3 [-M options.xml] -o target source; node convert.js source target
    target = Path(cmd[cmd.index("-o") + 1] if cmd[0] == "musescore3" else cmd[3])
    if target.suffix == ".mscx":
        count = len([track for track in pretty_midi.PrettyMIDI(cmd[-1]).instruments if track.notes])
        parts = "".join(f"<Part><Staff id='{i}'/><trackName>old</trackName><Instrument><longName>old</longName>"
                        "<shortName>old</shortName><trackName>old</trackName></Instrument></Part>"
                        for i in range(1, count + 1))
        staves = "".join(f"<Staff id='{i}'><Measure><voice/></Measure></Staff>" for i in range(1, count + 1))
        target.write_text(f"<museScore><Score>{parts}{staves}</Score></museScore>", encoding="utf-8")
    else:
        target.write_bytes((b"ID3" if target.suffix == ".mp3" else b"%PDF-1.7\n") + b"\0" * 1100)


def fake_gp5_score(source, target, parts, *, force=False, keep_track=None, chords=None, score_bars=None,
                   score_meters=None):
    shutil.copyfile(source, target)


def test_transcribed_only_score_excludes_generated_second_guitar():
    score = pretty_midi.PrettyMIDI()
    score.instruments = [instrument(26, "Guitar 1"),
                         instrument(26, "Guitar 2 (AI generated)"),
                         instrument(33, "Bass")]
    result = transcribed_only_score(score, {"generated_targets": ["guitar"],
                                           "guitar_extra_dir": "guitar_generated"})
    assert [track.name for track in result.instruments] == ["Guitar 1", "Bass"]
    assert transcribed_only_score(score, {"generated_targets": []}) is None
    generated_only = pretty_midi.PrettyMIDI()
    generated_only.instruments = [instrument(0, "AI generated piano")]
    assert transcribed_only_score(generated_only, {"generated_targets": ["piano"]}) is None
    score.instruments[1].name = "Guitar 2"
    with pytest.raises(ValueError, match="Cannot identify"):
        transcribed_only_score(score, {"generated_targets": ["guitar"],
                                       "guitar_extra_dir": "guitar_generated"})


def test_merge_keeps_only_four_band_stems(tmp_path):
    programs = {"vocals": 29, "drums": 0, "bass": 33, "guitar": 29, "piano": 0, "other": 48}
    paths = {}
    for stem in STEMS:
        midi = pretty_midi.PrettyMIDI()
        midi.instruments.append(instrument(programs[stem], stem, drum=stem == "drums"))
        path = tmp_path / f"{stem}.mid"
        midi.write(str(path))
        paths[stem] = path
    out = tmp_path / "merged.mid"
    merged = merge_stem_midis(paths, out)
    assert out.is_file()
    assert len(STEMS) == 6 and len(TRANSCRIBE_STEMS) == 4
    assert len(merged.instruments) == 4
    assert sum(len(i.notes) for i in merged.instruments) == 4
    assert all(not i.name.startswith(("vocals:", "other:")) for i in merged.instruments)
    assert present_parts(merged) == {"piano", "guitar", "bass", "drums"}


def test_piano_stem_tracks_become_one_piano_track(tmp_path):
    paths = {}
    for stem in STEMS:
        midi = pretty_midi.PrettyMIDI()
        if stem == "piano":
            for program, notes in ((0, [(60, 0.0, 1.0)]),
                                   (2, [(60, 0.02, 1.5), (64, 2.0, 3.0)]),
                                   (16, [(67, 4.0, 5.0)])):
                track = pretty_midi.Instrument(program)
                track.notes = [pretty_midi.Note(90, pitch, start, end)
                               for pitch, start, end in notes]
                midi.instruments.append(track)
            midi.instruments.append(instrument(26, "wrong guitar in piano stem"))
        else:
            midi.instruments.append(instrument({"drums": 0, "bass": 33}.get(stem, 29),
                                               stem, drum=stem == "drums"))
        path = tmp_path / f"{stem}.mid"
        midi.write(str(path))
        paths[stem] = path
    merged = merge_stem_midis(paths, tmp_path / "merged.mid")
    pianos = [track for track in merged.instruments if track.name.startswith("piano:")]
    assert [(track.name, track.program) for track in pianos] == [("piano: piano", 0)]
    assert [(note.pitch, note.start, note.end) for note in pianos[0].notes] == [
        (60, 0.0, 1.5), (64, 2.0, 3.0), (67, 4.0, 5.0)]
    assert len(merged.instruments) == 4
    assert present_parts(merged) == {"piano", "guitar", "bass", "drums"}


def test_merge_tracks_cuts_overlapping_same_pitch_and_keeps_retriggers():
    first, second = pretty_midi.Instrument(0), pretty_midi.Instrument(2)
    first.notes = [pretty_midi.Note(80, 60, 0.0, 2.0),
                   pretty_midi.Note(75, 60, 0.04, 1.5)]
    second.notes = [pretty_midi.Note(100, 60, 1.0, 3.0)]
    out = merge_tracks([first, second], 0, "piano: piano")
    assert [(note.start, note.end) for note in out.notes] == [
        (0.0, 0.04), (0.04, 1.0), (1.0, 3.0)]


def test_user_lineups_and_four_guitar_cases():
    assert parse_lineup("unknown", original=True) == (set(), 0, True)
    assert parse_lineup("keyboard,bass,guitar2,drums", original=True) == (
        {"piano", "bass", "guitar", "drums"}, 2, False)
    assert parse_lineup("keyboard,guitar1", original=False) == ({"piano", "guitar"}, 1, False)
    assert guitar_case(2, 2) == ("always", False)
    assert guitar_case(2, 1) == ("never", False)
    assert guitar_case(1, 1) == ("never", False)
    assert guitar_case(1, 2) == ("never", True)
    assert guitar_case(0, 1) == (None, True)
    with pytest.raises(ValueError, match="not supported"):
        guitar_case(0, 2)
    with pytest.raises(ValueError, match="exactly one guitar count"):
        parse_lineup("guitar1,guitar2", original=False)


def test_no_guitar_heard_but_two_requested_makes_one():
    assert guitars_to_make(0, 2, original_unknown=True) == 1
    assert guitar_case(0, guitars_to_make(0, 2, original_unknown=True)) == (None, True)
    assert guitars_to_make(1, 2, original_unknown=True) == 2
    assert guitars_to_make(2, 2, original_unknown=True) == 2
    assert guitars_to_make(0, 1, original_unknown=True) == 1
    assert guitars_to_make(0, 2, original_unknown=False) == 2  # declared: still rejected by guitar_case


def test_known_absent_stems_are_not_merged_or_used_as_gpt_context(tmp_path):
    paths = {}
    for stem, program in (("drums", 0), ("bass", 33), ("guitar", 26), ("piano", 0)):
        midi = pretty_midi.PrettyMIDI()
        midi.instruments.append(instrument(program, stem, drum=stem == "drums"))
        if stem == "piano":
            midi.instruments.append(instrument(26, "wrong guitar in piano stem"))
        paths[stem] = tmp_path / f"{stem}.mid"
        midi.write(str(paths[stem]))
    merged = merge_stem_midis(paths, tmp_path / "merged.mid", ("drums", "piano"))
    assert present_parts(merged) == {"drums", "piano"}
    assert len(merged.instruments) == 2


def test_additional_guitar_stays_separate_and_unrequested_part_is_removed(tmp_path, monkeypatch):
    aligned = pretty_midi.PrettyMIDI()
    aligned.instruments = [instrument(26, "original guitar"), instrument(0, "piano context")]
    aligned_path = tmp_path / "aligned.mid"
    aligned.write(str(aligned_path))
    original_dir, generated_dir = tmp_path / "guitar", tmp_path / "guitar_generated"
    original_dir.mkdir()
    generated_dir.mkdir()
    first = pretty_midi.PrettyMIDI()
    first.instruments = [instrument(26, "original processed")]
    first.write(str(original_dir / "guitar.mid"))
    second = pretty_midi.PrettyMIDI()
    second.instruments = [instrument(29, "new processed")]
    second.write(str(generated_dir / "guitar.mid"))
    generated_path = tmp_path / "generated_guitar.mid"
    second.write(str(generated_path))

    def fake_build(source, guitars, basses):
        score = pretty_midi.PrettyMIDI()
        score.instruments = guitars + basses + [i for i in source.instruments if i.program == 0]
        return score

    monkeypatch.setitem(sys.modules, "full_score", SimpleNamespace(
        build=fake_build,
        guitar_tracks=lambda directory: pretty_midi.PrettyMIDI(str(Path(directory) / "guitar.mid")).instruments))
    output = tmp_path / "full_score.mid"
    result = assemble(aligned_path, original_dir, tmp_path / "bass", {"guitar": generated_path},
                      output, tmp_path, {"guitar"}, generated_dir)
    assert output.is_file()
    assert len(result.instruments) == 2
    assert all(i.program in range(24, 32) for i in result.instruments)
    assert "AI generated" not in result.instruments[0].name
    assert "AI generated" in result.instruments[1].name


def test_final_track_metadata_accepts_numpy_programs():
    midi = pretty_midi.PrettyMIDI()
    inst = instrument(33, "AI bass")
    inst.program = np.int64(33)
    midi.instruments.append(inst)
    assert json.loads(json.dumps(describe_tracks(midi))) == [
        {"name": "AI bass", "program": 33, "is_drum": False, "notes": 1}]


def test_generated_notes_are_clipped_to_song_duration(tmp_path):
    aligned = pretty_midi.PrettyMIDI(initial_tempo=90)
    aligned.time_signature_changes = [pretty_midi.TimeSignature(6, 8, 0)]
    raw = pretty_midi.PrettyMIDI(initial_tempo=90)
    inst = pretty_midi.Instrument(0)
    inst.notes = [pretty_midi.Note(100, 60, 1, 2),
                  pretty_midi.Note(100, 62, 11, 13),
                  pretty_midi.Note(100, 64, 13, 14)]
    raw.instruments.append(inst)
    source, output = tmp_path / "raw.mid", tmp_path / "normalized.mid"
    raw.write(str(source))
    stats = normalize_generated(source, "piano", aligned, 12, output)
    result = pretty_midi.PrettyMIDI(str(output))
    assert stats == {"raw_notes": 3, "kept_notes": 2, "dropped_after_end": 1,
                     "clipped_at_end": 1, "duration_sec": 12}
    assert result.get_end_time() == pytest.approx(12)
    assert [(x.numerator, x.denominator) for x in result.time_signature_changes] == [(6, 8)]


@pytest.mark.parametrize("failure", ("raises", "invalid_output"))
def test_generated_piano_harmony_error_keeps_normalized_midi(tmp_path, monkeypatch, failure):
    import generated_piano_harmony as harmony

    normalized = tmp_path / "normalized.mid"
    score = pretty_midi.PrettyMIDI()
    score.instruments.append(instrument(0, "generated piano"))
    score.write(str(normalized))
    guided = tmp_path / "harmony" / "piano.mid"
    report = guided.with_suffix(".json")
    chart = guided.with_suffix(".chords.tsv")

    def broken_process(_source, _backing, _audio, output, audit, chords):
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"partial MIDI")
        audit.write_text("partial audit", encoding="utf-8")
        chords.write_text("partial chart", encoding="utf-8")
        if failure == "raises":
            raise ValueError("invalid chord grid")

    monkeypatch.setattr(harmony, "process", broken_process)
    guide_generated_piano(normalized, tmp_path / "aligned.mid", tmp_path / "input.wav",
                          guided, report, chart)
    audit = json.loads(report.read_text(encoding="utf-8"))
    assert guided.read_bytes() == normalized.read_bytes()
    assert audit["status"] == "skipped" and audit["reason"] == "error"
    assert audit["error"].startswith("ValueError:")
    assert chart.read_text(encoding="utf-8") == "status\treason\nskipped\terror\n"


def test_tab_resume_requires_gp5_and_processed_midi(tmp_path):
    midi = tmp_path / "guitar.mid"
    gp5 = tmp_path / "song.gp5"
    midi.write_bytes(b"midi")
    assert not tab_ready(tmp_path, ("guitar.mid", "skyline_lead_rhythm.mid"))
    gp5.write_bytes(b"gp5")
    assert tab_ready(tmp_path, ("guitar.mid", "skyline_lead_rhythm.mid"))
    midi.unlink()
    assert not tab_ready(tmp_path, ("guitar.mid", "skyline_lead_rhythm.mid"))


def test_stage_failure_is_recorded_and_resume_checks_same_input(tmp_path):
    audio = tmp_path / "song.wav"
    audio.write_bytes(b"fixture")
    args = SimpleNamespace(audio=audio, output_dir=tmp_path / "out", requested=[],
                           model="model", midigpt_model="yellow_medium", device="cpu",
                           beat_checkpoint="checkpoint", seed=0, resume=False,
                           modules_root=tmp_path, model_python=Path(sys.executable),
                           tab_python=Path(sys.executable), bsroformer_models_dir=tmp_path / "models",
                           bsroformer_lib_dir=tmp_path / "pylib")
    runner = Runner(args)
    assert runner.config["pipeline_contract"] == 19
    assert runner.config["beat_mix_stems"] == ["drums", "bass", "guitar", "piano", "other"]
    assert runner.config["separator"].endswith("BS-RoFormer-SW-6stem")
    output = runner.out / "result.mid"
    with pytest.raises(RuntimeError, match="missing, empty, or invalid"):
        runner.stage("broken", [output], lambda: None)
    assert runner.manifest["status"] == "failed"
    assert runner.manifest["stage_seconds"]["broken"] >= 0
    failed = runner.manifest["stage_times"]["broken"]
    assert failed["status"] == "failed"
    assert failed["started_at"] <= failed["finished_at"]
    assert "broken" not in runner.manifest["completed"]
    args.resume = True
    resumed = Runner(args)
    def finish():
        running = json.loads(resumed.manifest_path.read_text(encoding="utf-8"))
        assert running["stage_times"]["broken"]["status"] == "running"
        assert running["stage_times"]["broken"]["finished_at"] is None
        output.write_bytes(b"midi")
    resumed.stage("broken", [output], finish)
    assert "broken" in resumed.manifest["completed"]
    assert resumed.manifest["stage_seconds"]["broken"] >= 0
    finished = resumed.manifest["stage_times"]["broken"]
    assert finished["status"] == "complete"
    assert failed["finished_at"] <= finished["started_at"] <= finished["finished_at"]
    resumed.stage("broken", [output], lambda: pytest.fail("completed stage should be skipped"))
    assert resumed.manifest["stage_times"]["broken"] == finished
    args.seed = 1
    with pytest.raises(ValueError, match="configuration differs"):
        Runner(args)
    args.seed = 0
    old_manifest = json.loads(runner.manifest_path.read_text(encoding="utf-8"))
    old_manifest["config"]["pipeline_contract"] = 8
    runner.manifest_path.write_text(json.dumps(old_manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="configuration differs"):
        Runner(args)


def test_publication_adds_demo_audio_and_scores_to_completed_run(tmp_path, monkeypatch):
    audio = tmp_path / "song.wav"
    audio.write_bytes(b"fixture")
    args = SimpleNamespace(audio=audio, output_dir=tmp_path / "run", requested=[],
                           model="model", midigpt_model="yellow_medium", device="cpu",
                           beat_checkpoint="checkpoint", seed=0, resume=False,
                           modules_root=tmp_path, model_python=Path(sys.executable),
                           tab_python=Path(sys.executable), musescore="musescore3",
                           node="node", gp5_converter=tmp_path / "convert.js", pdfinfo="pdfinfo",
                           bsroformer_models_dir=tmp_path / "models", bsroformer_lib_dir=tmp_path / "pylib")
    args.gp5_converter.write_text("// stub", encoding="utf-8")
    runner = Runner(args)
    score = pretty_midi.PrettyMIDI(initial_tempo=110)
    for program, name, drum in ((26, "Guitar", False), (33, "Bass", False),
                                (0, "piano: acoustic piano", False),
                                (2, "piano: electric piano", False),
                                (16, "piano: organ", False), (0, "drums: drums", True)):
        score.instruments.append(instrument(program, name, drum=drum))
    score.instruments[2].notes.append(pretty_midi.Note(100, 36, 0.0, 0.4))  # a left hand for the two-hand part
    score.write(str(runner.out / "full_score.mid"))
    for part in ("guitar", "bass"):
        directory = runner.out / part
        directory.mkdir()
        (directory / f"{part}.gp5").write_bytes(b"GP5 fixture")
    runner.manifest["status"] = "complete"
    runner.manifest["completed"] = ["assemble"]
    runner.manifest_path.write_text(json.dumps(runner.manifest), encoding="utf-8")

    calls = []

    def fake_converter(cmd, **kwargs):
        calls.append(cmd)
        if cmd[0] == "pdfinfo":
            return subprocess.CompletedProcess(cmd, 0, stdout="Pages: 1\n")
        fake_score_export(cmd)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr("publish_scores.subprocess.run", fake_converter)
    monkeypatch.setattr("publish_scores.shutil.which", lambda executable: executable)
    monkeypatch.setattr("publish_scores.gp5_score", fake_gp5_score)
    runner.publish_outputs()
    contract = json.loads((runner.out / "scores" / "score_outputs.json").read_text(encoding="utf-8"))
    assert contract["version"] == 7
    assert contract["audio"]["full_band"]["mp3"] == "scores/band.mp3"
    assert set(contract["audio"]["instruments"]) == {"guitar", "bass", "piano", "drums"}
    assert contract["audio"]["instruments"]["guitar"]["source"] == "scores/guitar_audio.mscx"
    assert contract["audio"]["instruments"]["guitar"]["midi_source"] == "scores/guitar.mid"
    assert contract["audio"]["full_band"]["source"] == "scores/band_audio.mscx"
    assert contract["audio"]["full_band"]["midi_source"] == "scores/band.mid"
    assert [track.program for track in pretty_midi.PrettyMIDI(str(runner.out / "scores" / "guitar.mid")).instruments] == [26]
    assert [track.program for track in pretty_midi.PrettyMIDI(str(runner.out / "scores" / "bass.mid")).instruments] == [33]
    assert [track.program for track in pretty_midi.PrettyMIDI(str(runner.out / "scores" / "band.mid")).instruments] == [26, 33, 0, 2, 16, 0]
    names = [part.findtext("Instrument/longName") for part in
             ET.parse(runner.out / "scores" / "full_band_render.mscx").getroot().findall("Score/Part")]
    # the three keyboard tracks are one two-hand piano part, as in piano.pdf
    assert names == ["Electric Guitar", "Electric Bass", "Piano", "Drum Set"]
    assert set(contract["instruments"]) == {"guitar", "bass", "piano", "drums"}
    assert all((runner.out / "scores" / f"{part}.mid").is_file()
               for part in ("guitar", "bass", "piano", "drums"))
    assert len([cmd for cmd in calls if cmd[0] == "node"]) == 2
    assert len([cmd for cmd in calls if cmd[0] == "musescore3" and cmd[2].endswith(".pdf")]) == 3
    assert len([cmd for cmd in calls if cmd[0] == "musescore3" and cmd[2].endswith(".mp3")]) == 5
    assert all(cmd[3].endswith(".mscx") for cmd in calls
               if cmd[0] == "musescore3" and cmd[2].endswith(".mp3"))
    assert publication_ready(runner.out)
    assert runner.manifest["status"] == runner.manifest["score_publication"] == "complete"

    # A completed Tabtify publication must be replaced even if its GP5 inputs
    # are unchanged; otherwise --resume would serve the old PDFs indefinitely.
    for part in ("guitar", "bass"):
        contract["instruments"][part]["converter"] = "gp5-to-pdf"
    (runner.out / "scores" / "score_outputs.json").write_text(json.dumps(contract), encoding="utf-8")
    assert not publication_ready(runner.out)
    calls.clear()
    runner.publish_outputs()
    assert {Path(cmd[3]).name for cmd in calls if cmd[0] == "node"} == {"guitar.pdf", "bass.pdf"}
    assert publication_ready(runner.out)

    (runner.out / "scores" / "guitar.mp3").unlink()
    assert not publication_ready(runner.out)
    args.resume = True
    resumed = Runner(args)
    calls.clear()
    resumed.publish_outputs()
    assert publication_ready(resumed.out)
    assert [Path(cmd[2]).name for cmd in calls if cmd[0] == "musescore3"] == ["guitar.mp3"]
    assert not any(cmd[0] == "node" for cmd in calls)

    (resumed.out / "guitar" / "guitar.gp5").write_bytes(b"corrected GP5")
    assert not publication_ready(resumed.out)
    calls.clear()
    Runner(args).publish_outputs()
    assert publication_ready(resumed.out)
    assert [Path(cmd[3]).name for cmd in calls if cmd[0] == "node"] == ["guitar.pdf"]

    # The optional mix retains only recorded tracks and is part of the resume contract.
    runner.manifest["generated_targets"] = ["piano"]
    runner.manifest_path.write_text(json.dumps(runner.manifest), encoding="utf-8")
    assert not publication_ready(runner.out)
    publish(runner.out, "musescore3", "node", args.gp5_converter, "pdfinfo", force=False)
    contract = json.loads((runner.out / "scores" / "score_outputs.json").read_text(encoding="utf-8"))
    assert contract["audio"]["transcribed_only"]["mp3"] == "scores/transcribed_only.mp3"
    kept = pretty_midi.PrettyMIDI(str(runner.out / "scores" / "transcribed_only.mid")).instruments
    assert [part.program for part in kept] == [26, 33, 0]  # drum is program 0
    assert kept[-1].is_drum
    assert publication_ready(runner.out)
    (runner.out / "scores" / "transcribed_only.mp3").unlink()
    assert not publication_ready(runner.out)


def test_auto_publication_checks_tools_before_creating_run(tmp_path):
    audio = tmp_path / "song.wav"
    audio.write_bytes(b"fixture")
    output = tmp_path / "run"
    with pytest.raises(FileNotFoundError, match="MuseScore executable not found"):
        cli([str(audio), str(output), "--requested", "keyboard",
             "--musescore", "missing-rocky-musescore-executable"])
    assert not output.exists()


def test_publication_uses_bounded_parallel_exports(tmp_path, monkeypatch):
    run = tmp_path / "run"
    run.mkdir()
    score = pretty_midi.PrettyMIDI()
    score.instruments.append(instrument(0, "piano: piano"))
    score.write(str(run / "full_score.mid"))
    (run / "manifest.json").write_text(json.dumps({"status": "complete"}), encoding="utf-8")
    active = peak = 0
    lock = threading.Lock()

    def converter(cmd, **kwargs):
        nonlocal active, peak
        if cmd[0] == "pdfinfo":
            return subprocess.CompletedProcess(cmd, 0, stdout="Pages: 1\n")
        target = Path(cmd[2])
        if target.suffix in {".pdf", ".mp3"}:
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.03)
        try:
            fake_score_export(cmd)
        finally:
            if target.suffix in {".pdf", ".mp3"}:
                with lock:
                    active -= 1
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr("publish_scores.subprocess.run", converter)
    monkeypatch.setattr("publish_scores.shutil.which", lambda executable: executable)
    result = publish(run, "musescore3", "node", tmp_path / "unused.js", "pdfinfo",
                     force=False, render_workers=2)
    assert peak == 2
    assert set(result["instruments"]) == {"piano"}
    assert publication_ready(run)
    serial = publish(run, "musescore3", "node", tmp_path / "unused.js", "pdfinfo",
                     force=True, render_workers=1)
    assert result == serial
    real_ready = publication_ready
    readiness_checks = []

    def delayed_ready(path):
        readiness_checks.append(path)
        return len(readiness_checks) > 2 and real_ready(path)

    monkeypatch.setattr("publish_scores.publication_ready", delayed_ready)
    monkeypatch.setattr("publish_scores.time.sleep", lambda _: None)
    assert publish(run, "musescore3", "node", tmp_path / "unused.js", "pdfinfo",
                   force=False, render_workers=2) == result
    assert len(readiness_checks) == 3


def test_publication_exports_both_guitars_when_second_is_generated(tmp_path, monkeypatch):
    audio = tmp_path / "song.wav"
    audio.write_bytes(b"fixture")
    args = SimpleNamespace(audio=audio, output_dir=tmp_path / "run", original="guitar1",
                           requested="guitar2", model="model", midigpt_model="yellow_medium",
                           device="cpu", beat_checkpoint="checkpoint", seed=0, resume=False,
                           modules_root=tmp_path, model_python=Path(sys.executable),
                           tab_python=Path(sys.executable), musescore="musescore3", node="node",
                           gp5_converter=tmp_path / "convert.js", pdfinfo="pdfinfo",
                           bsroformer_models_dir=tmp_path / "models", bsroformer_lib_dir=tmp_path / "pylib")
    args.gp5_converter.write_text("// stub", encoding="utf-8")
    runner = Runner(args)
    score = pretty_midi.PrettyMIDI()
    score.instruments = [instrument(26, "Guitar 1"), instrument(29, "Guitar 2 (AI generated)")]
    score.write(str(runner.out / "full_score.mid"))
    for directory in ("guitar", "guitar_generated"):
        path = runner.out / directory
        path.mkdir()
        (path / "guitar.gp5").write_bytes(b"GP5 fixture")
    runner.manifest.update(status="complete", completed=["assemble"],
                           guitar_score_dir="guitar", guitar_extra_dir="guitar_generated")
    runner.manifest_path.write_text(json.dumps(runner.manifest), encoding="utf-8")
    calls = []

    def fake_converter(cmd, **kwargs):
        calls.append(cmd)
        if cmd[0] == "pdfinfo":
            return subprocess.CompletedProcess(cmd, 0, stdout="Pages: 1\n")
        fake_score_export(cmd)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr("publish_scores.subprocess.run", fake_converter)
    monkeypatch.setattr("publish_scores.shutil.which", lambda executable: executable)
    monkeypatch.setattr("publish_scores.gp5_score", fake_gp5_score)
    runner.publish_outputs()
    contract = json.loads((runner.out / "scores" / "score_outputs.json").read_text(encoding="utf-8"))
    assert contract["version"] == 7
    assert set(contract["instruments"]) == {"guitar", "guitar_1", "guitar_2"}
    assert contract["instruments"]["guitar"]["converter"] == "musescore-score"
    assert contract["instruments"]["guitar_1"]["converter"] == "gp5-alphatab"
    assert contract["instruments"]["guitar_2"]["source"] == "scores/guitar_2_render.gp5"
    assert len(pretty_midi.PrettyMIDI(str(runner.out / "scores" / "guitar_2.mid")).instruments) == 1
    assert {Path(cmd[3]).name for cmd in calls if cmd[0] == "node"} == {"guitar_1.pdf", "guitar_2.pdf"}
    assert publication_ready(runner.out)


def test_band_of_two_guitars_on_a_song_without_guitar_gets_one_generated_guitar(tmp_path, monkeypatch):
    """Whole run: silent guitar stem, other band stems sound. Real input check and note gate decide
    there is no guitar; the run generates one guitar, the final score has one guitar track and the
    manifest says guitars_delivered=1 (the server passes it on, the app shows the notice)."""
    import soundfile as sf
    import unified

    sr, seconds = 22050, 40
    t = np.arange(sr * seconds) / sr
    rng = np.random.default_rng(0)
    pulse = (np.sin(2 * np.pi * 2 * t) > 0.95).astype(float)
    audio_by_stem = {
        "drums": 0.5 * rng.standard_normal(t.size) * pulse,
        "bass": 0.4 * np.sin(2 * np.pi * 82.4 * t),
        "guitar": np.zeros(t.size),  # the song has no guitar
        "piano": 0.3 * np.sin(2 * np.pi * 440 * t),
        "vocals": 0.2 * np.sin(2 * np.pi * 300 * t),
        "other": 0.01 * np.sin(2 * np.pi * 660 * t),
    }
    song = tmp_path / "song.wav"
    sf.write(str(song), np.stack([sum(audio_by_stem.values())] * 2, axis=1), sr)

    def notes_midi(program, pitches, path, *, drum=False, step=0.5):
        midi = pretty_midi.PrettyMIDI()
        inst = pretty_midi.Instrument(program, is_drum=drum, name=path.stem)
        for k, start in enumerate(np.arange(0.0, seconds - 1, step)):
            inst.notes.append(pretty_midi.Note(90, pitches[k % len(pitches)], float(start), float(start) + 0.4))
        midi.instruments.append(inst)
        path.parent.mkdir(parents=True, exist_ok=True)
        midi.write(str(path))

    calls = []

    def fake_command(self, stage, cmd, env=None):
        calls.append(stage)
        if stage == "bs_roformer":
            out = Path(cmd[3])
            out.mkdir(parents=True, exist_ok=True)
            for stem, wave in audio_by_stem.items():
                sf.write(str(out / f"{stem}.wav"), np.stack([wave, wave], axis=1), sr)
            mix = sum(audio_by_stem[s] for s in ("drums", "bass", "guitar", "piano", "other"))
            sf.write(str(out / "no_vocals.wav"), np.stack([mix, mix], axis=1), sr)
        elif stage.startswith("muscriptor_"):
            stem = stage.removeprefix("muscriptor_")
            out = Path(cmd[3])
            if stem == "guitar":
                # residue from the silent stem: a few notes the note gate must drop
                midi = pretty_midi.PrettyMIDI()
                inst = pretty_midi.Instrument(29, name="guitar residue")
                inst.notes = [pretty_midi.Note(60, 64, s, s + 0.2) for s in (1.0, 7.0, 13.0)]
                midi.instruments.append(inst)
                midi.write(str(out))
            else:
                program, pitches, drum = {"bass": (33, [40, 43], False), "piano": (0, [69, 72, 76], False),
                                          "drums": (0, [36, 38, 42], True)}[stem]
                notes_midi(program, pitches, out, drum=drum)
        elif stage == "guitar_tab":
            raise AssertionError("no guitar was heard, so there is no transcribed guitar to TAB")
        elif stage == "bass_tab":
            out = Path(cmd[-1])
            notes_midi(33, [40, 43], out / "bass.mid")
            (out / "bass.gp5").write_bytes(b"gp5")
        elif stage == "midigpt":
            gen_dir = Path(cmd[cmd.index("--out") + 1])
            assert cmd[3:cmd.index("--out")] == ["guitar"], "only the guitar is missing"
            notes_midi(29, [52, 55, 59], unified.generated_only(gen_dir, Path(cmd[2]), "guitar"))
        elif stage == "generated_guitar_tab":
            out = Path(cmd[3])
            out.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(cmd[2], out / "guitar.mid")
            (out / "guitar.gp5").write_bytes(b"gp5")
        else:
            raise AssertionError(f"unexpected command {stage}")

    monkeypatch.setattr(Runner, "command", fake_command)

    def detect_beats(path, device=None, checkpoint=None):
        return list(np.arange(0.0, seconds, 0.5)), list(np.arange(0.0, seconds, 2.0))

    def save_beats(path, beats, downbeats):
        Path(path).write_text(json.dumps({"beats": list(map(float, beats)),
                                          "downbeats": list(map(float, downbeats))}), encoding="utf-8")

    def load_beats(path):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data["beats"], data["downbeats"]

    def align_midi(raw, aligned, beats=None, downbeats=None, drum_sync=True):
        shutil.copyfile(raw, aligned)
        count = sum(len(i.notes) for i in pretty_midi.PrettyMIDI(str(aligned)).instruments)
        return SimpleNamespace(bpm=120.0, meter="4/4", note_count=count, drum_sync=None,
                               beats_per_bar=4, beat_offset=0, beat_period=0.5, beat_times=list(beats))

    monkeypatch.setitem(sys.modules, "align", SimpleNamespace(
        detect_beats=detect_beats, save_beats=save_beats, load_beats=load_beats, align_midi=align_midi,
        snap_to_reference=lambda midi, aligned: (midi, {"moved": 0})))

    def fake_build(source, guitars, basses, keyboard_limit=True):
        score = pretty_midi.PrettyMIDI()
        score.instruments = [i for i in source.instruments if family_of(i) not in {"guitar", "bass"}] + guitars + basses
        return score

    from unified import family as family_of
    monkeypatch.setitem(sys.modules, "full_score", SimpleNamespace(
        build=fake_build,
        guitar_tracks=lambda directory: pretty_midi.PrettyMIDI(str(Path(directory) / "guitar.mid")).instruments))

    args = SimpleNamespace(audio=song, output_dir=tmp_path / "out", original="unknown",
                           requested=["keyboard", "bass", "guitar2", "drums"],
                           model="model", midigpt_model="yellow_medium", device="cpu",
                           beat_checkpoint="checkpoint", seed=0, resume=False, no_publish=True,
                           modules_root=tmp_path, model_python=Path(sys.executable),
                           tab_python=Path(sys.executable), bsroformer_models_dir=tmp_path / "models",
                           bsroformer_lib_dir=tmp_path / "pylib", transcription_workers=2)
    runner = Runner(args)
    runner.run()

    manifest = json.loads((tmp_path / "out" / "manifest.json").read_text(encoding="utf-8"))
    gate = json.loads((tmp_path / "out" / "note_gate.json").read_text(encoding="utf-8"))["stems"]
    assert gate["guitar"]["notes_final"] == 0                      # the real note gate dropped the residue
    assert all(gate[s]["notes_final"] > 0 for s in ("bass", "piano", "drums"))
    assert "guitar" not in manifest["transcribed_parts"]
    assert manifest["status"] == "complete"
    assert manifest["original_guitars_inferred"] == 0
    assert manifest["generated_targets"] == ["guitar"]
    assert manifest["guitars_delivered"] == 1                      # what the server sends to the app
    assert manifest["guitar_score_dir"] == "guitar"                # the generated guitar is the only guitar
    assert "guitar_tab" not in calls and calls.count("generated_guitar_tab") == 1
    final = pretty_midi.PrettyMIDI(str(tmp_path / "out" / "full_score.mid"))
    guitars = [i for i in final.instruments if family_of(i) == "guitar"]
    assert len(guitars) == 1 and guitars[0].notes
    assert "AI generated" in guitars[0].name
    assert present_parts(final) == {"piano", "bass", "guitar", "drums"}


def test_align_stage_uses_beat_fix_when_it_is_deployed(tmp_path, monkeypatch):
    """modules_root/beat_fix/run_song.py present: the align stage writes beat_fix's final MIDI and keeps
    the fields publish_scores needs (plus intro_bars); --beat-fix off or no module: align.py alone."""
    import unified

    module = tmp_path / "modules" / "beat_fix"
    module.mkdir(parents=True)
    (module / "run_song.py").write_text(
        "from pathlib import Path\n"
        "def align_song(beats, out_dir, name='song', midi=None, align_dir=None, **kw):\n"
        "    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)\n"
        "    final = out / f'{name} - final.mid'\n"
        "    final.write_bytes(Path(midi).read_bytes())\n"
        "    return {'final': str(final), 'bpm': 89.0, 'meter': '4/4', 'note_count': 1,\n"
        "            'drum_sync_moved': 0, 'beats_per_bar': 4, 'beat_offset': 0, 'beat_period': 0.68,\n"
        "            'beat_times': [0.4, 1.1], 'intro_bars': [3, 3, 3], 'beats_from': 'keyboard'}\n",
        encoding="utf-8")
    monkeypatch.delitem(sys.modules, "run_song", raising=False)
    raw = tmp_path / "raw.mid"
    pm = pretty_midi.PrettyMIDI()
    inst = pretty_midi.Instrument(program=0)
    inst.notes.append(pretty_midi.Note(100, 60, 0.4, 1.0))
    pm.instruments.append(inst)
    pm.write(str(raw))

    runner = SimpleNamespace(modules=tmp_path / "modules", out=tmp_path / "out",
                             args=SimpleNamespace(beat_fix="auto"))
    runner.beat_fix_module = lambda: unified.Runner.beat_fix_module(runner)
    assert runner.beat_fix_module() == module / "run_song.py"
    aligned = tmp_path / "aligned.mid"
    entry = unified.Runner.align_with_beat_fix(runner, raw, tmp_path / "beats.json", aligned)
    assert aligned.read_bytes() == raw.read_bytes()
    assert entry["method"] == "beat_fix" and entry["intro_bars"] == [3, 3, 3]
    assert {"bpm", "meter", "beats_per_bar", "beat_offset", "beat_period", "beat_times"} <= set(entry)

    runner.args.beat_fix = "off"
    assert runner.beat_fix_module() is None
    runner.args.beat_fix = "auto"
    runner.modules = tmp_path / "elsewhere"
    assert runner.beat_fix_module() is None
