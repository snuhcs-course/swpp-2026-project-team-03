#!/usr/bin/env python3
"""Run one ROCKY song through transcription, arrangement, PDF and MP3 publication.

The script runs in the common model Python environment. Guitar and bass TAB
use their isolated Python 3.10 environment via subprocess. Every completed
stage has a checked output and is recorded in manifest.json for --resume.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import copy
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Callable

import pretty_midi
import numpy as np
from rule_gates import GateConfig, InputRejected, check_input, gate_stem, guitar_stereo
from separate_bs_roformer import (CHECKPOINT_SHA256, CONFIG_SHA256, NONVOCAL_STEMS,
                                  PACKAGE_VERSION, STEMS, valid_stems)


TRANSCRIBE_STEMS = ("drums", "bass", "guitar", "piano")
ALPHA_ARMS = ("fusion_extra_trees", "fusion_rbf_svm", "fusion_stem_extra_trees")
HINTS = {
    "drums": "drums",
    "bass": "acoustic_bass,electric_bass",
    "guitar": "acoustic_guitar,clean_electric_guitar,distorted_electric_guitar",
    "piano": "acoustic_piano,electric_piano,organ,synth_strings,synth_lead,synth_pad,brass_section",
}
KEYBOARD_PROGRAMS = frozenset((0, 2, 16, 50, 61, 80, 88))
KEYBOARD_ARRANGEMENT_FILES = ("audio_chord.py", "audio_chords.py", "note_limits.py", "core_base.py",
                              "bar_base.py", "riff_base.py", "onset_base.py", "melody_motifs.py")
TARGETS = ("piano", "guitar", "bass", "drums")
PIANO_STEM_PROGRAM = 0  # one acoustic-grand track for piano/electric-piano/organ labels
SAME_NOTE_WINDOW = 0.05  # cross-track copies within 50 ms represent one onset
REJECTED_EXIT = 3  # input_check refused the song; manifest.json has `rejection`


def parse_lineup(raw: str | list[str], *, original: bool) -> tuple[set[str], int, bool]:
    """Parse the app's instrument selection; guitar1/guitar2 are counts."""
    tokens = [s.strip().lower() for s in (raw.split(",") if isinstance(raw, str) else raw) if s.strip()]
    if original and tokens in (["unknown"], ["모름"]):
        return set(), 0, True
    aliases = {"keyboard": "piano", "piano": "piano", "bass": "bass",
               "drums": "drums", "guitar": "guitar1", "guitar1": "guitar1",
               "guitar2": "guitar2"}
    if any(token not in aliases for token in tokens) or len(tokens) != len(set(tokens)):
        raise ValueError("Select keyboard,bass,guitar1 or guitar2,drums; original may be unknown")
    selected = {aliases[token] for token in tokens}
    if len(selected) != len(tokens) or {"guitar1", "guitar2"} <= selected:
        raise ValueError("Select exactly one guitar count: guitar1 or guitar2")
    guitars = 2 if "guitar2" in selected else 1 if "guitar1" in selected else 0
    parts = {"guitar" if token.startswith("guitar") else token for token in selected}
    return parts, guitars, False


def guitar_case(original_guitars: int, requested_guitars: int) -> tuple[str | None, bool]:
    """Return skyline split mode and whether one new guitar must be generated."""
    if original_guitars == 0 and requested_guitars == 2:
        raise ValueError("Generating two guitars from zero original guitars is not supported")
    if requested_guitars == 0 or original_guitars == 0:
        return None, requested_guitars > original_guitars
    split = "always" if original_guitars == requested_guitars == 2 else "never"
    return split, requested_guitars > original_guitars


def guitars_to_make(source_guitars: int, requested_guitars: int, original_unknown: bool) -> int:
    """Guitar parts the run will deliver.

    When the model decides the song has no guitar but the band asked for two, only one guitar is
    generated (two guitars from nothing is not supported). The app tells the user why. A declared
    original with no guitar and two requested is still rejected up front (guitar_case).
    """
    if original_unknown and source_guitars == 0 and requested_guitars == 2:
        return 1
    return requested_guitars


def digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            sha.update(block)
    return sha.hexdigest()


def valid_feature(path: Path, width: int) -> bool:
    try:
        with np.load(path, allow_pickle=False) as archive:
            value = archive["feature"]
        return value.shape == (width,) and bool(np.isfinite(value).all())
    except (OSError, ValueError, KeyError, EOFError):
        return False


def atomic_json(path: Path, value: dict | list) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def valid_midi(path: Path) -> bool:
    if not path.is_file() or path.stat().st_size == 0:
        return False
    try:
        pretty_midi.PrettyMIDI(str(path))
    except (OSError, ValueError, EOFError):
        return False
    return True


def family(inst: pretty_midi.Instrument) -> str | None:
    if inst.is_drum:
        return "drums"
    if 0 <= inst.program <= 7 or 16 <= inst.program <= 23:
        return "piano"
    if 24 <= inst.program <= 31:
        return "guitar"
    if 32 <= inst.program <= 39:
        return "bass"
    return None


def transcription_family(inst: pretty_midi.Instrument) -> str | None:
    if not inst.is_drum and keyboard_program(inst.program):
        return "piano"
    return family(inst)


def keyboard_program(program: int) -> bool:
    return program in KEYBOARD_PROGRAMS or 0 <= program <= 7 or 16 <= program <= 23


def canonical_keyboard_program(program: int) -> int:
    if program in KEYBOARD_PROGRAMS:
        return program
    return 16 if 16 <= program <= 23 else 0


def mix_keyboard_stem(piano: Path, other: Path, output: Path) -> None:
    """Add the existing separated samples without clipping or resampling."""
    import soundfile as sf
    with sf.SoundFile(str(piano)) as left, sf.SoundFile(str(other)) as right:
        if (left.samplerate, left.channels, left.frames) != (right.samplerate, right.channels, right.frames):
            raise ValueError("Piano and other stems must have identical audio shapes")
        output.parent.mkdir(parents=True, exist_ok=True)
        with sf.SoundFile(str(output), mode="w", samplerate=left.samplerate,
                          channels=left.channels, subtype="FLOAT") as target:
            while True:
                a = left.read(65536, dtype="float32", always_2d=True)
                if not len(a):
                    break
                b = right.read(len(a), dtype="float32", always_2d=True)
                target.write(a + b)


def keyboard_only(source: Path, output: Path) -> None:
    midi = pretty_midi.PrettyMIDI(str(source))
    midi.instruments = [copy.deepcopy(inst) for inst in midi.instruments
                        if not inst.is_drum and keyboard_program(inst.program) and inst.notes]
    for inst in midi.instruments:
        inst.program = canonical_keyboard_program(inst.program)
    output.parent.mkdir(parents=True, exist_ok=True)
    midi.write(str(output))


def replace_keyboard(source: Path, arranged: Path, output: Path) -> None:
    midi = pretty_midi.PrettyMIDI(str(source))
    keyboard = pretty_midi.PrettyMIDI(str(arranged)).instruments
    if len(keyboard) > 1 or (keyboard and keyboard[0].program != 0):
        raise ValueError("Expected at most one arranged GM0 keyboard track")
    midi.instruments = [inst for inst in midi.instruments
                        if inst.is_drum or not keyboard_program(inst.program)]
    if keyboard and keyboard[0].notes:
        midi.instruments.append(copy.deepcopy(keyboard[0]))
    midi.write(str(output))


def present_parts(midi: pretty_midi.PrettyMIDI) -> set[str]:
    return {part for inst in midi.instruments
            if inst.notes
            if (part := family(inst)) is not None}


def tab_ready(directory: Path, midi_names: tuple[str, ...]) -> bool:
    return (any((directory / name).is_file() and (directory / name).stat().st_size > 0
                for name in midi_names)
            and any(p.is_file() and p.stat().st_size > 0 for p in directory.glob("*.gp5")))


def merge_tracks(tracks: list[pretty_midi.Instrument], program: int, name: str) -> pretty_midi.Instrument:
    """Join piano-label tracks, deduplicating near-identical cross-track notes.

    A later end and stronger velocity win for duplicate onsets. Separate
    same-pitch onsets truncate the preceding note to avoid overlapping note
    pairs in the resulting MIDI.
    """
    events = sorted(((index, copy.copy(note)) for index, track in enumerate(tracks)
                     for note in track.notes),
                    key=lambda item: (item[1].pitch, item[1].start, -item[1].end))
    notes: list[pretty_midi.Note] = []
    sources: list[set[int]] = []
    for source, note in events:
        previous = notes[-1] if notes and notes[-1].pitch == note.pitch else None
        if (previous is not None and note.start - previous.start < SAME_NOTE_WINDOW
                and (source not in sources[-1] or note.start == previous.start)):
            previous.end = max(previous.end, note.end)
            previous.velocity = max(previous.velocity, note.velocity)
            sources[-1].add(source)
            continue
        if previous is not None and previous.end > note.start:
            previous.end = note.start
        notes.append(note)
        sources.append({source})
    merged = pretty_midi.Instrument(program=program, name=name)
    merged.notes = sorted(notes, key=lambda note: (note.start, note.pitch))
    return merged


def merge_stem_midis(paths: dict[str, Path], output: Path,
                     selected: tuple[str, ...] = TRANSCRIBE_STEMS,
                     keyboard_labels: bool = False) -> pretty_midi.PrettyMIDI:
    """Keep selected original instruments and combine piano-stem keyboard labels."""
    merged = pretty_midi.PrettyMIDI(initial_tempo=120, resolution=480)
    for stem in selected:
        midi = pretty_midi.PrettyMIDI(str(paths[stem]))
        tracks = [inst for inst in midi.instruments
                  if inst.notes and (transcription_family(inst) if keyboard_labels else family(inst)) == stem]
        if stem == "piano" and tracks and not keyboard_labels:
            merged.instruments.append(merge_tracks(tracks, PIANO_STEM_PROGRAM, "piano: piano"))
            continue
        for inst in tracks:
            track = copy.deepcopy(inst)
            if stem == "piano" and keyboard_labels:
                track.program = canonical_keyboard_program(track.program)
            track.name = f"{stem}: {inst.name or pretty_midi.program_to_instrument_name(inst.program)}"
            merged.instruments.append(track)
    if not merged.instruments:
        raise ValueError("Selected original instrument MuScriptor outputs are empty")
    merged.write(str(output))
    return merged


def generated_only(output_dir: Path, aligned: Path, target: str) -> Path:
    return output_dir / f"{aligned.stem}__+{target}_only.mid"


def guide_generated_piano(normalized: Path, backing: Path, audio: Path,
                          output: Path, report: Path, chart: Path) -> None:
    """Keep the normalized generated piano when optional harmony guidance fails."""
    try:
        from generated_piano_harmony import process
        process(normalized, backing, audio, output, report, chart)
        if not (valid_midi(output) and report.is_file() and report.stat().st_size
                and chart.is_file() and chart.stat().st_size):
            raise ValueError("generated piano harmony outputs are incomplete")
    except Exception as exc:
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(normalized, output)
        atomic_json(report, {"status": "skipped", "reason": "error",
                             "error": f"{type(exc).__name__}: {exc}",
                             "input_sha256": digest(normalized), "output_sha256": digest(output)})
        chart.write_text("status\treason\nskipped\terror\n", encoding="utf-8")


def transcribed_instruments(aligned: pretty_midi.PrettyMIDI, guitar_split: Path) -> list[pretty_midi.Instrument]:
    """One track per instrument transcribed from the song, for the generated-rest rule.

    Every transcribed part counts, also one the user did not pick for the score. The aligned
    MIDI holds every guitar in one track; when the TAB stage heard and split two guitars
    (``guitar_split`` exists), those count as two instruments."""
    tracks = [inst for inst in aligned.instruments if inst.notes and family(inst) is not None]
    if guitar_split.is_file():
        split = [inst for inst in pretty_midi.PrettyMIDI(str(guitar_split)).instruments
                 if inst.notes and family(inst) == "guitar"]
        if len(split) > 1:
            tracks = [inst for inst in tracks if family(inst) != "guitar"] + split
    return tracks


def rest_generated(band: list[pretty_midi.Instrument], reference: pretty_midi.PrettyMIDI,
                   source: Path, output: Path) -> dict:
    """Apply the optional quiet-bar rests; on any error keep the normalized part unchanged."""
    try:
        from generated_rests import apply
        report = apply(band, reference, source, output)
        if not valid_midi(output):
            raise ValueError("generated rests output is not a valid MIDI")
        return report
    except Exception as exc:
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, output)
        return {"status": "error", "error": f"{type(exc).__name__}: {exc}"}


def describe_tracks(score: pretty_midi.PrettyMIDI) -> list[dict]:
    """Return JSON-safe track metadata (model outputs may use NumPy scalars)."""
    return [dict(name=str(i.name), program=int(i.program),
                 is_drum=bool(i.is_drum), notes=int(len(i.notes)))
            for i in score.instruments]


def normalize_generated(source: Path, target: str, aligned: pretty_midi.PrettyMIDI,
                        duration: float, output: Path, snap: Callable | None = None) -> dict:
    """Keep only the requested generated part within the input song's length.

    snap: beat_align.align.snap_to_reference. When given, the generated notes are first put on the
    aligned MIDI's 16th grid (MIDI-GPT output skips beat alignment)."""
    original = pretty_midi.PrettyMIDI(str(source))
    snap_stats = None
    if snap is not None:
        original, snap_stats = snap(original, aligned)
    result = pretty_midi.PrettyMIDI(initial_tempo=float(aligned.get_tempo_changes()[1][0]),
                                   resolution=aligned.resolution)
    result.time_signature_changes = copy.deepcopy(aligned.time_signature_changes)
    result.key_signature_changes = copy.deepcopy(aligned.key_signature_changes)
    kept = dropped = clipped = 0
    for inst in original.instruments:
        if family(inst) != target:
            raise ValueError(f"Unexpected track in generated {target} MIDI: {source}")
        new = copy.deepcopy(inst)
        new.notes = []
        for note in inst.notes:
            if note.start >= duration:
                dropped += 1
                continue
            n = copy.deepcopy(note)
            if n.end > duration:
                n.end = duration
                clipped += 1
            if n.end <= n.start:
                dropped += 1
                continue
            new.notes.append(n)
            kept += 1
        if new.notes:
            result.instruments.append(new)
    if not kept:
        raise ValueError(f"Generated {target} has no notes inside the song duration")
    output.parent.mkdir(parents=True, exist_ok=True)
    result.write(str(output))
    return {"raw_notes": sum(len(i.notes) for i in original.instruments),
            "kept_notes": kept, "dropped_after_end": dropped,
            "clipped_at_end": clipped, "duration_sec": round(duration, 3),
            **({"snap": snap_stats} if snap_stats is not None else {})}


def combine_for_tab(aligned: pretty_midi.PrettyMIDI, parts: list[Path], output: Path) -> None:
    combined = copy.deepcopy(aligned)
    for path in parts:
        combined.instruments.extend(copy.deepcopy(pretty_midi.PrettyMIDI(str(path)).instruments))
    combined.write(str(output))


def assemble(aligned_path: Path, guitar_dir: Path, bass_dir: Path,
             generated: dict[str, Path], output: Path, guitar_code: Path,
             requested: set[str] | None = None,
             generated_guitar_dir: Path | None = None,
             keyboard_arranged: bool = False) -> pretty_midi.PrettyMIDI:
    """Replace raw string tracks and add only generated tracks, not GPT band copies."""
    aligned = pretty_midi.PrettyMIDI(str(aligned_path))
    sys.path.insert(0, str(guitar_code))
    from full_score import build, guitar_tracks  # imported in the common env

    guitars = guitar_tracks(guitar_dir) if any((guitar_dir / n).is_file()
                                           for n in ("guitar.mid", "skyline_lead_rhythm.mid")) else []
    if generated_guitar_dir is not None:
        extra = guitar_tracks(generated_guitar_dir)
        for inst in extra:
            inst.name = f"Guitar {len(guitars) + 1} (AI generated)"
            guitars.append(inst)
    bass_file = bass_dir / "bass.mid"
    basses = pretty_midi.PrettyMIDI(str(bass_file)).instruments if bass_file.is_file() else []
    result = (build(aligned, guitars, basses, keyboard_limit=False) if keyboard_arranged
              else build(aligned, guitars, basses))
    for target in ("guitar", "bass"):
        if target in generated and not (target == "guitar" and generated_guitar_dir is not None):
            for inst in result.instruments:
                if family(inst) == target:
                    inst.name = f"AI generated {target}: {inst.name}"
    additions = []
    for target, path in generated.items():
        if target in {"guitar", "bass"}:
            continue  # the processed TAB MIDI replaced this generated part
        part_midi = pretty_midi.PrettyMIDI(str(path))
        if target == "piano":
            # generated keyboard skips build(): give it the same two-hand limits as a transcribed one
            import piano_playable  # ml/guitar_tab, next to full_score
            part_midi, _ = piano_playable.process(part_midi)
        for inst in part_midi.instruments:
            if inst.notes:
                if family(inst) != target:
                    raise ValueError(f"Generated {target} track has unexpected GM program: {path}")
                new = copy.deepcopy(inst)
                new.name = f"AI generated {target}: {inst.name}"
                additions.append(new)
    result.instruments = ([i for i in result.instruments if not i.is_drum]
                          + [i for i in additions if not i.is_drum]
                          + [i for i in result.instruments if i.is_drum]
                          + [i for i in additions if i.is_drum])
    if requested is not None:
        result.instruments = [i for i in result.instruments if family(i) in requested and i.notes]
        missing = requested - present_parts(result)
        if missing:
            raise ValueError(f"Requested instruments missing from final score: {sorted(missing)}")
    output.parent.mkdir(parents=True, exist_ok=True)
    result.write(str(output))
    return result


class Runner:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.original_parts, self.original_guitars, self.original_unknown = parse_lineup(
            getattr(args, "original", "unknown"), original=True)
        self.requested_parts, self.requested_guitars, _ = parse_lineup(args.requested, original=False)
        if not self.original_unknown and not self.original_parts:
            raise ValueError("Known original needs at least one band instrument for Beat This! and MIDI-GPT")
        if not self.original_unknown:
            guitar_case(self.original_guitars, self.requested_guitars)
        # Solo practice (--personal): one requested instrument and an unknown
        # original. A bass, keyboard or drums solo transcribes its stem (and drums)
        # first; see probe_requested. Guitar solos and band runs transcribe every
        # stem as before, so the app's guitar-count redo gets the whole band.
        self.personal = bool(getattr(args, "personal", False))
        if self.personal and (not self.original_unknown or len(self.requested_parts) != 1):
            raise ValueError("--personal takes an unknown original and exactly one requested instrument")
        self.audio = args.audio.resolve(strict=True)
        self.out = args.output_dir.resolve()
        self.pipeline = Path(__file__).resolve().parent
        self.modules = args.modules_root.resolve()
        self.guitar_count_classifier = getattr(args, "guitar_count_classifier", "extra_trees")
        self.guitar_count_model = getattr(
            args, "guitar_count_model", self.pipeline / "guitar_count_extra_trees_v1.json")
        self.alpha_enabled = (self.guitar_count_classifier == "alpha_three_arm"
                              and self.original_unknown and bool(self.requested_guitars))
        self.alpha_models_dir = getattr(args, "alpha_models_dir",
                                        self.pipeline / "guitar_count_alpha_models")
        self.manifest_path = self.out / "manifest.json"
        self.alpha_arm = None
        self.alpha_models_sha256 = None
        if self.alpha_enabled:
            self.alpha_models_dir = self.alpha_models_dir.resolve()
            try:
                self.alpha_models_sha256 = digest(self.alpha_models_dir / "manifest.json")
            except OSError:
                # Preserve the assignment and let the model stage use the rule.
                pass
            if args.resume and self.manifest_path.exists():
                saved = json.loads(self.manifest_path.read_text(encoding="utf-8"))
                if self.is_unfinished_pre_alpha_run(saved):
                    # Its stages were made under an older config and cannot be reused.
                    self.clear_output_dir()
                    self.alpha_arm = ALPHA_ARMS[secrets.randbelow(len(ALPHA_ARMS))]
                else:
                    self.alpha_arm = saved.get("config", {}).get("guitar_count_arm")
                    if self.alpha_arm not in ALPHA_ARMS:
                        raise ValueError("Cannot resume without the original alpha assignment")
            else:
                self.alpha_arm = ALPHA_ARMS[secrets.randbelow(len(ALPHA_ARMS))]
        if (self.guitar_count_classifier == "extra_trees" and self.original_unknown
                and self.requested_guitars):
            self.guitar_count_model = self.guitar_count_model.resolve(strict=True)
            self.guitar_count_model_sha256 = digest(self.guitar_count_model)
        else:
            self.guitar_count_model_sha256 = None
        # Do not resolve venv/bin/python symlinks: their location is how Python
        # discovers the virtual environment and its installed packages.
        self.model_python = args.model_python.absolute()
        self.tab_python = args.tab_python.absolute()
        self.gates = GateConfig(
            min_band_ratio=getattr(args, "min_band_ratio", GateConfig.min_band_ratio),
            note_floor_db=getattr(args, "note_floor_db", GateConfig.note_floor_db),
            min_notes_per_minute=getattr(args, "min_notes_per_minute", GateConfig.min_notes_per_minute))
        self.config = {
            "pipeline_contract": 19,
            "audio": str(self.audio), "audio_sha256": digest(self.audio),
            "original": "unknown" if self.original_unknown else sorted(self.original_parts),
            "original_guitars": self.original_guitars,
            "requested": sorted(self.requested_parts), "requested_guitars": self.requested_guitars,
            "personal": self.personal,
            "model": args.model,
            "transcription_workers": getattr(args, "transcription_workers", 2),
            "midigpt_model": args.midigpt_model, "device": args.device,
            "beat_checkpoint": args.beat_checkpoint, "seed": args.seed,
            "beat_fix": getattr(args, "beat_fix", "auto"),
            "separator": PACKAGE_VERSION + "/BS-RoFormer-SW-6stem",
            "separator_checkpoint_sha256": CHECKPOINT_SHA256,
            "separator_config_sha256": CONFIG_SHA256,
            "separator_models_dir": str(args.bsroformer_models_dir.absolute()),
            "beat_mix_stems": list(NONVOCAL_STEMS),
            "rule_gates": self.gates.as_dict(),
            "keyboard_arrangement_sha256": ({
                name: digest(self.pipeline / "keyboard_arrangement" / name)
                for name in KEYBOARD_ARRANGEMENT_FILES}
                if self.original_unknown or "piano" in self.original_parts else {}),
            "generated_piano_harmony_sha256": digest(self.pipeline / "generated_piano_harmony.py"),
            "generated_rests_sha256": digest(self.pipeline / "generated_rests.py"),
            "guitar_count_classifier": self.guitar_count_classifier,
            "guitar_count_model_sha256": self.guitar_count_model_sha256,
            "guitar_count_arm": self.alpha_arm,
            "guitar_count_arm_probability": 1 / 3 if self.alpha_arm else None,
            "guitar_count_alpha_manifest_sha256": self.alpha_models_sha256,
        }
        if self.manifest_path.exists():
            if not args.resume:
                raise FileExistsError(f"{self.manifest_path} exists; pass --resume for the same input/config")
            self.manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            if self.manifest.get("config") != self.config:
                raise ValueError("Existing manifest input or configuration differs; use a new output directory")
        else:
            if self.out.exists() and any(self.out.iterdir()):
                raise FileExistsError(f"{self.out} is not empty")
            self.out.mkdir(parents=True, exist_ok=True)
            self.manifest = {"config": self.config, "completed": [], "status": "running"}
            atomic_json(self.manifest_path, self.manifest)
        (self.out / "logs").mkdir(exist_ok=True)

    def is_unfinished_pre_alpha_run(self, saved: dict) -> bool:
        """A failed run of this same audio from before alpha assignment existed."""
        config = saved.get("config")
        return (isinstance(config, dict) and "guitar_count_arm" not in config
                and saved.get("status") != "complete"
                and config.get("audio_sha256") == digest(self.audio))

    def clear_output_dir(self) -> None:
        """Remove derived files; the input audio must live outside the run folder."""
        out = self.out.resolve()
        if self.audio.resolve().is_relative_to(out):
            raise ValueError("Cannot restart a run whose input audio is inside its output directory")
        for child in out.iterdir():
            shutil.rmtree(child) if child.is_dir() and not child.is_symlink() else child.unlink()

    def command(self, stage: str, cmd: list[str], env: dict | None = None) -> None:
        log_path = self.out / "logs" / f"{stage}.log"
        if cmd and cmd[0] == str(self.tab_python):
            # TAB runs under a separate Python version. Model-only PYTHONPATH
            # additions (for example the alpha sklearn/scipy target) must not
            # shadow its own native packages.
            env = dict(os.environ if env is None else env)
            env.pop("PYTHONPATH", None)
        with log_path.open("a", encoding="utf-8") as log:
            log.write("$ " + " ".join(cmd) + "\n")
            log.flush()
            completed = subprocess.run(cmd, env=env, stdout=log, stderr=subprocess.STDOUT, check=False)
        if completed.returncode:
            raise RuntimeError(f"{stage} exited {completed.returncode}; see {log_path}")

    def stage(self, name: str, outputs: list[Path], action: Callable[[], None],
              validate: Callable[[], bool] | None = None) -> None:
        def ready() -> bool:
            return (all(p.is_file() and p.stat().st_size > 0 for p in outputs)
                    and (validate is None or validate()))

        if self.args.resume and name in self.manifest["completed"] and ready():
            print(f"skip {name}: validated saved output", flush=True)
            return
        print(f"run {name}", flush=True)
        started = time.perf_counter()
        timing = {"started_at": time.time(), "finished_at": None, "status": "running"}
        self.manifest.setdefault("stage_times", {})[name] = timing
        atomic_json(self.manifest_path, self.manifest)
        try:
            action()
            if not ready():
                raise RuntimeError(f"{name}: outputs are missing, empty, or invalid: {outputs}")
        except Exception as exc:
            timing.update(finished_at=time.time(),
                          status="rejected" if isinstance(exc, InputRejected) else "failed")
            self.manifest.setdefault("stage_seconds", {})[name] = round(time.perf_counter() - started, 2)
            if isinstance(exc, InputRejected):
                # Not a pipeline failure: the input is refused. The server reads
                # `rejection.code` and tells the user; a retry gives the same answer.
                self.manifest["status"] = "rejected"
                self.manifest["rejection"] = exc.as_dict()
            else:
                self.manifest["status"] = "failed"
            self.manifest["error"] = f"{type(exc).__name__}: {exc}"
            atomic_json(self.manifest_path, self.manifest)
            raise
        if name not in self.manifest["completed"]:
            self.manifest["completed"].append(name)
        timing.update(finished_at=time.time(), status="complete")
        self.manifest.setdefault("stage_seconds", {})[name] = round(time.perf_counter() - started, 2)
        self.manifest["status"] = "running"
        self.manifest.pop("error", None)
        self.manifest.pop("rejection", None)
        atomic_json(self.manifest_path, self.manifest)

    def publish_outputs(self) -> None:
        from publish_scores import publication_ready, publish

        def action() -> None:
            publish(self.out, self.args.musescore, self.args.node,
                    self.args.gp5_converter, self.args.pdfinfo, force=False,
                    render_workers=getattr(self.args, "render_workers", 1))

        self.stage("publish_outputs", [self.out / "scores" / "score_outputs.json"],
                   action, validate=lambda: publication_ready(self.out))
        self.manifest["score_outputs"] = "scores/score_outputs.json"
        self.manifest["score_publication"] = "complete"
        self.manifest["status"] = "complete"
        atomic_json(self.manifest_path, self.manifest)

    def stereo_check(self, stems_dir: Path) -> dict:
        """Two guitars panned apart? Run once; the probe and the guitar TAB both use it."""
        stereo_file = self.out / "guitar_stereo.json"
        if not ("guitar_stereo" in self.manifest["completed"] and stereo_file.is_file()):
            self.stage("guitar_stereo", [stereo_file], lambda: atomic_json(
                stereo_file, guitar_stereo(stems_dir / "guitar.wav", self.gates)))
        return json.loads(stereo_file.read_text(encoding="utf-8"))

    @staticmethod
    def stem_audio(stems_dir: Path, stem: str) -> Path:
        return stems_dir / ("piano_other.wav" if stem == "piano" else f"{stem}.wav")

    def beat_fix_module(self) -> Path | None:
        """modules_root/beat_fix/run_song.py (experiments/beat-fix of main, deployed next to beat_align),
        unless --beat-fix off. None: the align stage uses align.py alone."""
        path = self.modules / "beat_fix" / "run_song.py"
        if getattr(self.args, "beat_fix", "auto") == "off" or not path.is_file():
            return None
        return path

    def align_with_beat_fix(self, raw: Path, beats_file: Path, aligned: Path) -> dict:
        """Align with beat_fix (run_song.align_song): beat and bar fixes from the keyboard parts (or
        guitar/bass), keyboard note fixes, and every other part on the same beats and bar lines.
        Returns the manifest alignment entry; intro_bars are bar lengths of an intro in its own meter
        (publish_scores.measure_times)."""
        sys.path.insert(0, str(self.beat_fix_module().parent))
        from run_song import align_song
        work = self.out / "beat_fix"
        result = align_song(beats_file, work, "song", midi=raw, align_dir=self.modules / "beat_align")
        shutil.copyfile(result["final"], aligned)
        return {"method": "beat_fix", "bpm": result["bpm"], "meter": result["meter"],
                "notes": result["note_count"], "drum_sync_moved": result["drum_sync_moved"],
                "beats_per_bar": result["beats_per_bar"], "beat_offset": result["beat_offset"],
                "beat_period": result["beat_period"], "beat_times": result["beat_times"],
                "intro_bars": result["intro_bars"], "beats_from": result["beats_from"]}

    def guitar_scores(self, gated_guitar: Path, beats_file: Path,
                      stereo: dict, guitar_code: Path) -> tuple[dict, dict] | None:
        """Extract the four scores from gated guitar MIDI aligned to the song beats.

        Aligning the full band here would change the guitar notes because drum
        sync can move pitched notes.
        """
        if "corr" not in stereo or "balance" not in stereo:
            return None
        from guitar_count_model import split_scores
        sys.path.insert(0, str(self.modules / "beat_align"))
        from align import align_midi, load_beats

        with tempfile.TemporaryDirectory(prefix="guitar-count-", dir=self.out) as scratch:
            raw_path = Path(scratch) / "guitar.mid"
            aligned_path = Path(scratch) / "aligned_guitar.mid"
            midi = pretty_midi.PrettyMIDI(str(gated_guitar))
            midi.instruments = [inst for inst in midi.instruments
                                if family(inst) == "guitar" and inst.notes]
            if not midi.instruments:
                raise ValueError("No gated guitar notes for guitar-count inference")
            midi.write(str(raw_path))
            beats, downbeats = load_beats(beats_file)
            align_midi(raw_path, aligned_path, beats=beats, downbeats=downbeats, drum_sync=True)
            split = split_scores(aligned_path, guitar_code)
        scores = {"corr": stereo["corr"], "balance": stereo["balance"],
                  "unplayable": split["unplayable"], "wide": split["wide"]}
        return scores, split

    def classify_guitars(self, gated_guitar: Path, beats_file: Path,
                         stereo: dict, guitar_code: Path) -> dict:
        """Classify unknown-original guitar count with four-score ExtraTrees."""
        from guitar_count_model import load_model as load_guitar_count_model
        from guitar_count_model import predict as predict_guitar_count
        extracted = self.guitar_scores(gated_guitar, beats_file, stereo, guitar_code)
        if extracted is None:
            return {"method": "rule_fallback", "reason": "stereo_scores_unavailable",
                    "two_guitars": bool(stereo.get("two_guitars")), "stereo": stereo}
        scores, split = extracted
        model = load_guitar_count_model(self.guitar_count_model)
        count, vote_fraction = predict_guitar_count(model, scores)
        return {"method": model["model_id"], "model_sha256": self.guitar_count_model_sha256,
                "two_guitars": count == 2, "count": count, "scores": scores,
                "split": split, "vote_fraction_two": round(vote_fraction, 6),
                "vote_fraction_calibrated": False}

    def classify_alpha(self, gated_guitar: Path, beats_file: Path, stereo: dict,
                       guitar_code: Path, logits_file: Path, roformer_file: Path,
                       guitar_stem: Path) -> dict:
        """Run only the persisted random assignment's frozen classifier."""
        from guitar_count_alpha import load_models, predictions

        extracted = self.guitar_scores(gated_guitar, beats_file, stereo, guitar_code)
        if extracted is None:
            return {"method": "rule_fallback", "reason": "stereo_scores_unavailable",
                    "error": "stereo_scores_unavailable",
                    "two_guitars": bool(stereo.get("two_guitars")), "assigned_arm": self.alpha_arm,
                    "experiment_eligible": False}
        scores, split = extracted
        blocks = {"rules": np.array([scores[name] for name in ("corr", "balance", "unplayable", "wide")]),
                  "muscriptor": np.load(logits_file)["feature"],
                  "roformer": np.load(roformer_file)["feature"]}
        if self.alpha_arm == "fusion_stem_extra_trees":
            from stem_audio_features import NAMES, extract
            blocks["stem"] = extract(guitar_stem)
        selected = predictions(
            load_models(self.alpha_models_dir, (self.alpha_arm,)), blocks)[self.alpha_arm]
        result = {"method": "alpha_three_arm", "assigned_arm": self.alpha_arm,
                "assignment_probability": 1 / 3,
                "model_sha256": json.loads((self.alpha_models_dir / "manifest.json").read_text(
                    encoding="utf-8"))["arms"][self.alpha_arm]["sha256"],
                "experiment_eligible": True, "count": selected["count"],
                "two_guitars": selected["count"] == 2,
                "candidate_predictions": {self.alpha_arm: selected},
                "scores": scores, "split": split}
        if "stem" in blocks:
            result["stem_scores"] = dict(zip(NAMES, blocks["stem"].tolist()))
        return result

    def classify_alpha_with_fallback(self, gated_guitar: Path, beats_file: Path,
                                     stereo: dict, guitar_code: Path, logits_file: Path,
                                     roformer_file: Path, guitar_stem: Path) -> dict:
        """Keep an alpha feature or model failure from failing the user's song."""
        try:
            self.stage("roformer_shared", [roformer_file], lambda: self.command(
                "roformer_shared", [str(self.model_python),
                    str(self.pipeline / "roformer_shared_feature.py"),
                    str(self.audio), str(roformer_file),
                    "--models-dir", str(self.args.bsroformer_models_dir),
                    "--lib-dir", str(self.args.bsroformer_lib_dir)]),
                       validate=lambda: valid_feature(roformer_file, 512))
            return self.classify_alpha(gated_guitar, beats_file, stereo, guitar_code,
                                       logits_file, roformer_file, guitar_stem)
        except Exception as exc:
            return {"method": "rule_fallback", "reason": "alpha_path_error",
                    "error": f"{type(exc).__name__}: {exc}",
                    "assigned_arm": self.alpha_arm, "experiment_eligible": False,
                    "two_guitars": bool(stereo.get("two_guitars"))}

    def probe_requested(self, stems_dir: Path, midi_dir: Path, no_vocals: Path,
                        transcribe_set: Callable[[tuple[str, ...], Path], None]
                        ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Bass, keyboard or drums solo: transcribe that stem (and drums) first and gate it.

        Drums are always transcribed because drum sync aligns the score to them.
        A stem with notes left after the note gate (the sparse-stem rule of an
        unknown original) is in the song. Then nothing is generated, so only
        these stems are transcribed. Otherwise the other stems are transcribed
        too: MIDI-GPT always gets the whole band as context.
        Guitar solos never come here: the app's guitar-count redo builds a known
        original from the instruments the first run found, so that run must
        transcribe every stem.
        Returns (stems to transcribe, stems the probe already transcribed).
        """
        requested = tuple(s for s in TRANSCRIBE_STEMS if s in self.requested_parts)
        wanted = tuple(s for s in TRANSCRIBE_STEMS if s in self.requested_parts or s == "drums")
        probe_file = self.out / "focus_probe.json"
        # The server shows transcription progress for these stems.
        self.manifest["transcribe_stems"] = list(wanted)
        atomic_json(self.manifest_path, self.manifest)

        def probe():
            import soundfile as sf
            transcribe_set(wanted, midi_dir / "probe_jobs.json")
            duration = float(sf.info(str(no_vocals)).duration)
            found = {}
            for stem in requested:
                report = gate_stem(midi_dir / f"{stem}.mid", self.stem_audio(stems_dir, stem), stem,
                                   self.out / "focus_probe" / f"{stem}.mid", self.gates, transcription_family,
                                   declared=False, original_unknown=True, duration_sec=duration)
                found[stem] = {"in_song": report["notes_final"] > 0, "gate": report}
            atomic_json(probe_file, {"stems": found})
        self.stage("focus_probe", [probe_file, *(midi_dir / f"{s}.mid" for s in wanted)], probe,
                   validate=lambda: all(valid_midi(midi_dir / f"{s}.mid") for s in wanted))
        found = json.loads(probe_file.read_text(encoding="utf-8"))["stems"]
        in_song = {stem: bool(found[stem]["in_song"]) for stem in requested}
        stems = wanted if all(in_song.values()) else TRANSCRIBE_STEMS
        self.manifest["probe"] = {"in_song": in_song, "all_found": all(in_song.values())}
        self.manifest["transcribe_stems"] = list(stems)
        atomic_json(self.manifest_path, self.manifest)
        return stems, wanted

    def run(self) -> Path:
        stems_dir = self.out / "stems"
        stem_files = [stems_dir / f"{s}.wav" for s in STEMS]
        no_vocals = stems_dir / "no_vocals.wav"
        transcribe_stems = tuple(s for s in TRANSCRIBE_STEMS
                                 if self.original_unknown or s in self.original_parts)
        stems_dir.mkdir(exist_ok=True)
        self.stage("bs_roformer", stem_files + [no_vocals], lambda: self.command(
            "bs_roformer", [str(self.model_python), str(self.pipeline / "separate_bs_roformer.py"),
                            str(self.audio), str(stems_dir),
                            "--models-dir", str(self.args.bsroformer_models_dir),
                            "--lib-dir", str(self.args.bsroformer_lib_dir)]),
                   validate=lambda: valid_stems(stems_dir))

        # Rule 1: refuse audio that is not a band song before any GPU-heavy stage.
        input_report = self.out / "input_check.json"
        def input_check():
            report = {}
            try:
                report = check_input(stems_dir, self.gates)
            except InputRejected as exc:
                report = {"rejected": exc.code, **exc.detail}
                raise
            finally:
                atomic_json(input_report, report)
        self.stage("input_check", [input_report], input_check)

        keyboard_mix = stems_dir / "piano_other.wav"
        if "piano" in transcribe_stems:
            self.stage("keyboard_mix", [keyboard_mix], lambda: mix_keyboard_stem(
                stems_dir / "piano.wav", stems_dir / "other.wav", keyboard_mix))

        midi_dir = self.out / "stem_midi"
        midi_dir.mkdir(exist_ok=True)
        logits_file = midi_dir / "guitar_decoder_logits.npz"
        base = [str(self.model_python), str(self.pipeline / "transcribe_with_progress.py")]

        def stem_command(stem: str) -> list[str]:
            command = base + [str(self.stem_audio(stems_dir, stem)), str(midi_dir / f"{stem}.mid"),
                           "--model", self.args.model, "--device", self.args.device,
                           "--instruments", HINTS[stem], "--progress",
                           str(midi_dir / f"{stem}.progress.jsonl"), "--resume-existing"]
            if self.alpha_enabled and stem == "guitar":
                command += ["--decoder-logits-output", str(logits_file)]
            return command

        def transcribe_set(todo: tuple[str, ...], jobs_file: Path) -> None:
            atomic_json(jobs_file, [{"stem": stem, "audio": str(self.stem_audio(stems_dir, stem)),
                                     "output": str(midi_dir / f"{stem}.mid"),
                                     "instruments": HINTS.get(stem),
                                     "progress": str(midi_dir / f"{stem}.progress.jsonl"),
                                     "decoder_logits_output": (str(logits_file)
                                                               if self.alpha_enabled and stem == "guitar"
                                                               else None)}
                                    for stem in todo])
            if not todo:
                return
            if getattr(self.args, "transcription_workers", 2) == 1:
                self.command("muscriptor_batch", base + [
                    "--jobs-file", str(jobs_file), "--model", self.args.model,
                    "--device", self.args.device, "--resume-existing",
                ])
            else:
                with ThreadPoolExecutor(max_workers=self.args.transcription_workers) as pool:
                    futures = []
                    # Longest stems first reduces tail idle time with two workers.
                    for stem in (s for s in ("guitar", "bass", "piano", "drums") if s in todo):
                        futures.append(pool.submit(self.command, f"muscriptor_{stem}", stem_command(stem)))
                    for future in futures:
                        future.result()

        probed: tuple[str, ...] = ()
        if self.personal and not self.requested_guitars:
            transcribe_stems, probed = self.probe_requested(stems_dir, midi_dir, no_vocals, transcribe_set)
        stem_midis = {s: midi_dir / f"{s}.mid" for s in transcribe_stems}
        todo = tuple(s for s in transcribe_stems if s not in probed)
        jobs_file = midi_dir / "transcription_jobs.json"
        def transcribe():
            transcribe_set(todo, jobs_file)
        if transcribe_stems:
            # Decoder logits are optional model features. A valid transcription
            # must still complete when their capture fails; alpha falls back.
            self.stage("muscriptor_batch", list(stem_midis.values()), transcribe,
                       validate=lambda: all(valid_midi(path) for path in stem_midis.values()))

        # Rule 2: drop notes MuScriptor wrote from the residue of a resting stem,
        # and (original unknown only) treat a stem with very few notes as absent.
        gated_dir = self.out / "stem_midi_gated"
        gated_midis = {s: gated_dir / f"{s}.mid" for s in transcribe_stems}
        gate_report = self.out / "note_gate.json"
        def note_gate():
            import soundfile as sf
            duration = float(sf.info(str(no_vocals)).duration)
            reports = {stem: gate_stem(stem_midis[stem], self.stem_audio(stems_dir, stem), stem,
                                       gated_midis[stem], self.gates, transcription_family,
                                       declared=not self.original_unknown and stem in self.original_parts,
                                       original_unknown=self.original_unknown,
                                       duration_sec=duration)
                       for stem in transcribe_stems}
            atomic_json(gate_report, {"duration_sec": round(duration, 2), "stems": reports})
            if self.original_unknown and not any(r["notes_final"] for r in reports.values()):
                raise InputRejected("not_band_audio",
                                    "No band instrument has enough notes after the note gate.",
                                    {"note_gate": "note_gate.json"})
        if transcribe_stems:
            self.stage("note_gate", [gate_report, *gated_midis.values()], note_gate,
                       validate=lambda: all(valid_midi(path) for path in gated_midis.values()))
            # Declared and requested parts whose stem barely sounds (app shows a warning).
            gate_stems = json.loads(gate_report.read_text(encoding="utf-8"))["stems"]
            self.manifest["faint_parts"] = sorted(
                stem for stem, report in gate_stems.items()
                if report.get("faint") and stem in self.requested_parts)
            atomic_json(self.manifest_path, self.manifest)

        raw = self.out / "stems_merged.mid"
        self.stage("merge_stems", [raw], lambda: merge_stem_midis(
            gated_midis, raw, transcribe_stems, keyboard_labels=True))

        beats_file = self.out / "beats.json"
        def beat_this():
            sys.path.insert(0, str(self.modules / "beat_align"))
            from align import detect_beats, save_beats
            beats, downbeats = detect_beats(no_vocals, device=self.args.device,
                                            checkpoint=self.args.beat_checkpoint)
            if len(beats) < 2:
                raise ValueError("Beat This returned fewer than two beats")
            save_beats(beats_file, beats, downbeats)
        self.stage("beat_this", [beats_file], beat_this)

        aligned = self.out / "aligned.mid"
        def align():
            sys.path.insert(0, str(self.modules / "beat_align"))
            from align import align_midi, load_beats
            if self.beat_fix_module() is not None:
                self.manifest["alignment"] = self.align_with_beat_fix(raw, beats_file, aligned)
                return
            beats, downbeats = load_beats(beats_file)
            result = align_midi(raw, aligned, beats=beats, downbeats=downbeats, drum_sync=True)
            self.manifest["alignment"] = {"method": "align",
                                           "bpm": result.bpm, "meter": result.meter,
                                           "notes": result.note_count,
                                           "drum_sync_moved": result.drum_sync.moved_notes if result.drum_sync else 0,
                                           # publish_scores.py turns these into scores/measure_times.json so the
                                           # app can follow the original recording measure by measure
                                           # (an older align.py has no beat_times: then nothing is saved)
                                           "beats_per_bar": getattr(result, "beats_per_bar", 0),
                                           "beat_offset": getattr(result, "beat_offset", 0),
                                           "beat_period": getattr(result, "beat_period", 0.0),
                                           "beat_times": getattr(result, "beat_times", [])}
        self.stage("align", [aligned], align)

        keyboard_arranged = "piano" in transcribe_stems
        if keyboard_arranged:
            raw_keyboard = self.out / "keyboard_raw.mid"
            aligned_keyboard = self.out / "keyboard_aligned.mid"
            arranged_keyboard = self.out / "keyboard_audio_chord.mid"
            arranged_report = self.out / "keyboard_audio_chord.json"
            chord_chart = self.out / "keyboard_chord_chart.txt"
            aligned_arranged = self.out / "aligned_arranged.mid"
            def arrange_keyboard():
                import soundfile as sf
                sys.path.insert(0, str(self.pipeline / "keyboard_arrangement"))
                from audio_chord import arrange
                keyboard_only(raw, raw_keyboard)
                keyboard_only(aligned, aligned_keyboard)
                report = arrange(raw_keyboard, aligned_keyboard, keyboard_mix,
                                 float(sf.info(str(no_vocals)).duration), arranged_keyboard,
                                 self.manifest["alignment"],
                                 preserve_when_empty=(not self.original_unknown
                                                      and "piano" in self.original_parts
                                                      and "piano" in self.requested_parts))
                atomic_json(arranged_report, report)
                rows = report["audio_chord_chart"]
                chord_chart.write_text(
                    '\n'.join(f"{row['bar']:03d}\t{row['symbol'] or '-'}" for row in rows) + '\n'
                    if rows else 'No keyboard notes\n', encoding='utf-8')
                replace_keyboard(aligned, arranged_keyboard, aligned_arranged)
            self.stage("keyboard_audio_chord", [raw_keyboard, aligned_keyboard,
                                                arranged_keyboard, arranged_report,
                                                chord_chart, aligned_arranged],
                       arrange_keyboard, validate=lambda: valid_midi(aligned_arranged))
            aligned = aligned_arranged

        presence = present_parts(pretty_midi.PrettyMIDI(str(aligned)))
        if not self.original_unknown:
            lost = (self.original_parts & self.requested_parts) - presence
            if lost:
                raise ValueError(f"Declared original instruments produced no notes: {sorted(lost)}")
        self.manifest["transcribed_parts"] = sorted(presence)
        self.manifest["beat_mix_stems"] = list(NONVOCAL_STEMS)
        atomic_json(self.manifest_path, self.manifest)

        guitar_code = self.modules / "guitar_tab"
        guitar_dir = self.out / "guitar"
        bass_dir = self.out / "bass"
        source_guitars = self.original_guitars if not self.original_unknown else 0
        if "guitar" in presence and self.requested_guitars:
            split = "auto" if self.original_unknown else guitar_case(
                self.original_guitars, self.requested_guitars)[0]
            if self.original_unknown:
                stereo = self.stereo_check(stems_dir)
                self.manifest["guitar_stereo"] = stereo
                if self.guitar_count_classifier == "alpha_three_arm" and "corr" in stereo:
                    roformer_file = self.out / "roformer_shared.npz"
                    result_file = self.out / "guitar_count.json"
                    self.stage("guitar_count", [result_file], lambda: atomic_json(
                        result_file, self.classify_alpha_with_fallback(
                            gated_midis["guitar"], beats_file, stereo, guitar_code,
                            logits_file, roformer_file, stems_dir / "guitar.wav")))
                    result = json.loads(result_file.read_text(encoding="utf-8"))
                    self.manifest["guitar_count"] = result
                    split = ("always" if result["two_guitars"] else
                             "auto" if result["method"] == "rule_fallback" else "never")
                elif self.guitar_count_classifier == "alpha_three_arm":
                    result = {"method": "rule_fallback", "reason": "stereo_scores_unavailable",
                              "error": "stereo_scores_unavailable",
                              "assigned_arm": self.alpha_arm, "experiment_eligible": False,
                              "two_guitars": bool(stereo.get("two_guitars"))}
                    atomic_json(self.out / "guitar_count.json", result)
                    self.manifest["guitar_count"] = result
                    if result["two_guitars"]:
                        split = "always"
                elif self.guitar_count_classifier == "extra_trees":
                    result_file = self.out / "guitar_count.json"
                    self.stage("guitar_count", [result_file], lambda: atomic_json(
                        result_file, self.classify_guitars(
                            gated_midis["guitar"], beats_file, stereo, guitar_code)))
                    result = json.loads(result_file.read_text(encoding="utf-8"))
                    self.manifest["guitar_count"] = result
                    if result["method"] == "rule_fallback":
                        split = "always" if result["two_guitars"] else "auto"
                    else:
                        split = "always" if result["two_guitars"] else "never"
                elif stereo.get("two_guitars"):
                    split = "always"
            def guitar():
                guitar_dir.mkdir(exist_ok=True)
                command = [str(self.tab_python), str(guitar_code / "skyline_tab.py"),
                           str(aligned), str(guitar_dir), "--no-merged"]
                if split != "auto":
                    command += ["--split", split]
                self.command("guitar_tab", command)
                atomic_json(self.out / "guitar_done.json", {"done": True})
            self.stage("guitar_tab", [self.out / "guitar_done.json"], guitar,
                       validate=lambda: tab_ready(guitar_dir, ("guitar.mid", "skyline_lead_rhythm.mid")))
            if self.original_unknown:
                source_guitars = 2 if (guitar_dir / "skyline_lead_rhythm.mid").is_file() else 1
                if source_guitars == 2 and self.requested_guitars == 1:
                    guitar_dir = self.out / "guitar_compressed"
                    def compress_guitar():
                        guitar_dir.mkdir(exist_ok=True)
                        self.command("guitar_compressed", [str(self.tab_python),
                                     str(guitar_code / "skyline_tab.py"), str(aligned), str(guitar_dir),
                                     "--no-merged", "--split", "never"])
                    self.stage("guitar_compressed", [guitar_dir / "guitar.mid"], compress_guitar,
                               validate=lambda: tab_ready(guitar_dir, ("guitar.mid",)))
        guitars_out = guitars_to_make(source_guitars, self.requested_guitars, self.original_unknown)
        if guitars_out != self.requested_guitars:
            # no guitar heard in the song, two asked: make one; the app shows a notice
            self.manifest["guitars_delivered"] = guitars_out
        _, generate_guitar = guitar_case(source_guitars, guitars_out)
        self.manifest["original_parts"] = sorted(presence if self.original_unknown else self.original_parts)
        self.manifest["original_guitars_inferred"] = (
            None if self.original_unknown and not self.requested_guitars else source_guitars)
        self.manifest["guitar_score_dir"] = guitar_dir.relative_to(self.out).as_posix()

        if "bass" in presence and "bass" in self.requested_parts:
            def bass():
                bass_dir.mkdir(exist_ok=True)
                self.command("bass_tab", [str(self.tab_python), str(guitar_code / "bass_tab.py"),
                                          str(aligned), str(bass_dir)])
            self.stage("bass_tab", [bass_dir / "bass.mid"], bass,
                       validate=lambda: tab_ready(bass_dir, ("bass.mid",)))

        original_parts = presence if self.original_unknown else self.original_parts
        missing = [part for part in TARGETS if part in self.requested_parts
                   and (part not in original_parts if part != "guitar"
                        else generate_guitar)]
        self.manifest["generated_targets"] = missing
        atomic_json(self.manifest_path, self.manifest)
        gen_dir = self.out / "generated"
        raw_generated = {part: generated_only(gen_dir, aligned, part) for part in missing}
        gen_record = self.out / "generation.json"
        def generate():
            gen_dir.mkdir(exist_ok=True)
            if missing:
                env = dict(os.environ, ROCKY_MODEL=self.args.midigpt_model,
                           ROCKY_DEVICE=self.args.device, ROCKY_SEED=str(self.args.seed))
                self.command("midigpt", [str(self.model_python),
                            str(self.modules / "midigpt/generate_missing.py"), str(aligned),
                            *missing, "--out", str(gen_dir), "--work", str(self.out / "generation_work")], env)
                for target, path in raw_generated.items():
                    if not path.is_file() or path.stat().st_size == 0:
                        raise RuntimeError(f"MIDI-GPT did not produce {target}: {path}")
                    tracks = pretty_midi.PrettyMIDI(str(path)).instruments
                    if not any(i.notes and family(i) == target for i in tracks):
                        raise RuntimeError(f"MIDI-GPT {target} output has no matching notes: {path}")
            atomic_json(gen_record, {"requested": sorted(self.requested_parts),
                                     "requested_guitars": self.requested_guitars, "missing": missing,
                                     "generated_only": {k: str(v) for k, v in raw_generated.items()}})
        self.stage("midigpt", [gen_record, *raw_generated.values()], generate)

        normalized_dir = self.out / "generated_normalized"
        generated = {part: normalized_dir / f"{part}.mid" for part in missing}
        normalization_record = self.out / "generation_normalization.json"
        def normalize():
            import soundfile as sf
            sys.path.insert(0, str(self.modules / "beat_align"))
            from align import snap_to_reference
            aligned_midi = pretty_midi.PrettyMIDI(str(aligned))
            duration = max(float(sf.info(str(self.audio)).duration), aligned_midi.get_end_time())
            stats = {part: normalize_generated(raw_generated[part], part, aligned_midi,
                                               duration, generated[part], snap=snap_to_reference)
                     for part in missing}
            atomic_json(normalization_record, {"duration_sec": round(duration, 3), "parts": stats})
        self.stage("normalize_generated", [normalization_record, *generated.values()], normalize)

        if generated:
            rested_dir = self.out / "generated_rests"
            rested = {part: rested_dir / f"{part}.mid" for part in missing}
            rests_record = self.out / "generated_rests.json"
            def rest_quiet_bars():
                # optional clean-up: an error keeps the normalized parts (status "error")
                sys.path.insert(0, str(self.pipeline))
                try:
                    reference = pretty_midi.PrettyMIDI(str(aligned))
                    # guitar/skyline_lead_rhythm.mid exists when two guitars were heard, even if
                    # the score later compresses them to one staff (guitar_compressed)
                    band = transcribed_instruments(reference, self.out / "guitar" / "skyline_lead_rhythm.mid")
                except Exception as exc:
                    reference, band, error = None, [], f"{type(exc).__name__}: {exc}"
                report = {}
                for part in missing:
                    if reference is None:
                        rested[part].parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(generated[part], rested[part])
                        report[part] = {"status": "error", "error": error}
                    else:
                        report[part] = rest_generated(band, reference, generated[part], rested[part])
                atomic_json(rests_record, {"parts": report})
            self.stage("generated_rests", [rests_record, *rested.values()], rest_quiet_bars,
                       validate=lambda: all(valid_midi(p) for p in rested.values()))
            generated = rested

        if "piano" in generated:
            normalized_piano = generated["piano"]
            guided_piano = self.out / "generated_harmony" / "piano.mid"
            guided_report = self.out / "generated_harmony" / "piano.json"
            guided_chords = self.out / "generated_harmony" / "piano.chords.tsv"
            def guide():
                sys.path.insert(0, str(self.pipeline))
                guide_generated_piano(normalized_piano, aligned, self.audio, guided_piano,
                                      guided_report, guided_chords)
            self.stage("generated_piano_harmony", [guided_piano, guided_report, guided_chords],
                       guide, validate=lambda: valid_midi(guided_piano))
            generated["piano"] = guided_piano

        if "guitar" in generated:
            generated_guitar_dir = self.out / ("guitar_generated" if source_guitars else "guitar")
            def new_guitar():
                generated_guitar_dir.mkdir(exist_ok=True)
                self.command("generated_guitar_tab", [str(self.tab_python),
                             str(guitar_code / "skyline_tab.py"), str(generated["guitar"]),
                             str(generated_guitar_dir), "--no-merged", "--split", "never"])
            self.stage("generated_guitar_tab", [generated_guitar_dir / "guitar.mid"], new_guitar,
                       validate=lambda: tab_ready(generated_guitar_dir, ("guitar.mid",)))
            if not source_guitars:
                guitar_dir = generated_guitar_dir
                self.manifest["guitar_score_dir"] = guitar_dir.relative_to(self.out).as_posix()
            else:
                self.manifest["guitar_extra_dir"] = generated_guitar_dir.relative_to(self.out).as_posix()
            atomic_json(self.manifest_path, self.manifest)
        else:
            generated_guitar_dir = None

        if "bass" in generated:
            with_generated = self.out / "aligned_with_generated.mid"
            self.stage("combine_generated_strings", [with_generated], lambda: combine_for_tab(
                pretty_midi.PrettyMIDI(str(aligned)), [generated["bass"]], with_generated))
            def new_bass():
                bass_dir.mkdir(exist_ok=True)
                self.command("generated_bass_tab", [str(self.tab_python), str(guitar_code / "bass_tab.py"),
                                                    str(with_generated), str(bass_dir)])
            self.stage("generated_bass_tab", [bass_dir / "bass.mid"], new_bass,
                       validate=lambda: tab_ready(bass_dir, ("bass.mid",)))

        final = self.out / "full_score.mid"
        def final_assembly():
            score = assemble(aligned, guitar_dir, bass_dir, generated, final, guitar_code,
                             self.requested_parts, generated_guitar_dir if source_guitars else None,
                             keyboard_arranged=keyboard_arranged)
            guitar_tracks_count = sum(family(inst) == "guitar" for inst in score.instruments)
            if guitar_tracks_count != guitars_out:
                raise ValueError(f"Expected {guitars_out} guitar parts, got {guitar_tracks_count}")
            duration = json.loads(normalization_record.read_text(encoding="utf-8"))["duration_sec"]
            if score.get_end_time() > duration + 0.05:
                raise ValueError("Final score extends beyond the input song duration")
            self.manifest["final_tracks"] = describe_tracks(score)
        self.stage("assemble", [final], final_assembly)
        self.manifest.setdefault("score_publication", "pending")
        self.manifest["status"] = "complete"
        atomic_json(self.manifest_path, self.manifest)
        if not self.args.no_publish:
            self.publish_outputs()
        return final


def cli(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("audio", type=Path, help="one input song")
    p.add_argument("output_dir", type=Path, help="one empty directory for this song")
    p.add_argument("--original", default="unknown",
                   help="original lineup: unknown, or comma-separated keyboard,bass,guitar1/guitar2,drums")
    p.add_argument("--requested", required=True,
                   help="output lineup: comma-separated keyboard,bass,guitar1/guitar2,drums")
    p.add_argument("--personal", action="store_true",
                   help="solo practice: one requested instrument; transcribe only its stem when it is in the song")
    p.add_argument("--resume", action="store_true", help="resume the same audio and configuration")
    p.add_argument("--modules-root", type=Path, default=Path("/data/rocky-unified/ml"))
    p.add_argument("--model-python", type=Path, default=Path("/data/rocky-unified/.venv/bin/python"))
    p.add_argument("--tab-python", type=Path, default=Path("/data/rocky-unified/.venv-guitar-tab/bin/python"))
    p.add_argument("--model", default="/data/model/model.safetensors", help="MuScriptor weights")
    p.add_argument("--midigpt-model", default="yellow_medium")
    p.add_argument("--beat-checkpoint", default="/data/cache/torch/hub/checkpoints/beat_this-final0.ckpt")
    p.add_argument("--beat-fix", default="auto", choices=("auto", "off"),
                   help="auto: align with modules_root/beat_fix/run_song.py when it is deployed; off: align.py only")
    p.add_argument("--bsroformer-models-dir", type=Path, default=Path("/data/bsrofo/models"))
    p.add_argument("--bsroformer-lib-dir", type=Path, default=Path("/data/bsrofo/pylib"))
    p.add_argument("--device", default="cuda", choices=("cpu", "cuda"))
    p.add_argument("--transcription-workers", type=int, default=2, choices=(1, 2, 4),
                   help="MuScriptor stem processes on one GPU (default 2; use 1 on smaller GPUs)")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--musescore", default="musescore3", help="MuseScore executable for PDF and MP3 export")
    p.add_argument("--node", default="node", help="Node.js executable for guitar/bass GP5 PDF export")
    p.add_argument("--gp5-converter", type=Path,
                   default=Path("/data/rocky-unified/ml/gp5_to_pdf/convert.js"))
    p.add_argument("--pdfinfo", default="pdfinfo", help="Poppler pdfinfo executable")
    p.add_argument("--no-publish", action="store_true", help="stop after MIDI/GP5 for diagnostics")
    p.add_argument("--render-workers", type=int, default=2,
                   help="parallel PDF/MP3 exports when publishing inline (1-4; default 2)")
    p.add_argument("--min-band-ratio", type=float, default=GateConfig.min_band_ratio,
                   help="reject the song below this band-stem energy share (default 0.15)")
    p.add_argument("--note-floor-db", type=float, default=GateConfig.note_floor_db,
                   help="drop notes quieter than this, relative to the stem's playing level (default -40)")
    p.add_argument("--min-notes-per-minute", type=float, default=GateConfig.min_notes_per_minute,
                   help="original unknown: treat a stem with fewer notes as absent (default 20)")
    p.add_argument("--guitar-count-classifier", choices=("alpha_three_arm", "extra_trees", "rule"),
                   default="extra_trees", help="unknown original: four-score ExtraTrees by default; alpha and rule remain explicit options")
    p.add_argument("--guitar-count-model", type=Path,
                   default=Path(__file__).resolve().parent / "guitar_count_extra_trees_v1.json")
    p.add_argument("--alpha-models-dir", type=Path,
                   default=Path(__file__).resolve().parent / "guitar_count_alpha_models")
    args = p.parse_args(argv)
    try:
        original_parts, original_guitars, original_unknown = parse_lineup(args.original, original=True)
        requested_parts, requested_guitars, _ = parse_lineup(args.requested, original=False)
        if not requested_parts:
            raise ValueError("Select at least one output instrument")
        if not original_unknown and not original_parts:
            raise ValueError("Known original needs at least one band instrument")
        if not original_unknown and original_guitars == 0 and requested_guitars == 2:
            raise ValueError("Generating two guitars from zero original guitars is not supported")
        if args.personal and (not original_unknown or len(requested_parts) != 1):
            raise ValueError("--personal takes an unknown original and exactly one requested instrument")
    except ValueError as exc:
        p.error(str(exc))
    args.gp5_converter = args.gp5_converter.resolve()
    args.bsroformer_models_dir = args.bsroformer_models_dir.resolve()
    args.bsroformer_lib_dir = args.bsroformer_lib_dir.resolve()
    if not args.no_publish:
        from publish_scores import check_dependencies, publication_ready
        if not publication_ready(args.output_dir.resolve()):
            check_dependencies(args.musescore, args.node, args.gp5_converter,
                               args.pdfinfo, require_gp5=False)
    try:
        final = Runner(args).run()
    except InputRejected as exc:
        print(f"rejected ({exc.code}): {exc.message}", file=sys.stderr)
        return REJECTED_EXIT
    print(f"complete: {final}")
    if not args.no_publish:
        print(f"deliverables: {args.output_dir.resolve() / 'scores' / 'score_outputs.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
