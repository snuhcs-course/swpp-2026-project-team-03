"""Rest AI-generated parts in bars where the transcribed band is (almost) silent.

Rules, counting every instrument transcribed from the song (also ones not picked for the score):
- a bar in which none of them plays is a rest bar for each MIDI-GPT part;
- with three or more of them, a bar in which only one plays is a rest bar too.
The generated notes that start in a rest bar are removed and notes held into it are cut at its
barline, so the score shows rests there. Without transcribed instruments nothing changes.
"""

from __future__ import annotations

import copy
from pathlib import Path

import pretty_midi

MIN_TRANSCRIBED = 3      # the rule applies from this many transcribed instruments
MAX_ACTIVE_TO_REST = 1   # bars with at most this many playing instruments become rests
HELD_SHARE = 0.5         # a note started earlier counts as playing when it covers half the bar


def bar_starts(reference: pretty_midi.PrettyMIDI, end: float) -> list[float]:
    """Downbeats of the aligned score plus a closing boundary at or after ``end``."""
    starts = [float(t) for t in reference.get_downbeats()]
    if not starts or starts[0] > 1e-6:
        starts.insert(0, 0.0)
    while starts[-1] < end - 1e-6:
        step = starts[-1] - starts[-2] if len(starts) > 1 else max(end - starts[-1], 1.0)
        starts.append(starts[-1] + step)
    if len(starts) == 1:
        starts.append(starts[0] + max(end, 1.0))
    return starts


def plays_in(notes: list[pretty_midi.Note], start: float, end: float, drum: bool) -> bool:
    """An onset inside the bar, or (pitched only) a held note covering ``HELD_SHARE`` of it."""
    need = (end - start) * HELD_SHARE
    for n in notes:
        if start <= n.start < end:
            return True
        if not drum and n.start < start and min(n.end, end) - start >= need:
            return True
    return False


def rest_bars(transcribed: list[pretty_midi.Instrument], bounds: list[float]) -> list[int]:
    """Indices of quiet bars: no transcribed instrument plays, or (with ``MIN_TRANSCRIBED`` or
    more instruments) at most ``MAX_ACTIVE_TO_REST`` play."""
    tracks = [t for t in transcribed if t.notes]
    if not tracks:
        return []  # nothing transcribed to follow
    limit = MAX_ACTIVE_TO_REST if len(tracks) >= MIN_TRANSCRIBED else 0
    quiet = []
    for i in range(len(bounds) - 1):
        a, b = bounds[i], bounds[i + 1]
        if sum(plays_in(t.notes, a, b, t.is_drum) for t in tracks) <= limit:
            quiet.append(i)
    return quiet


def silence(notes: list[pretty_midi.Note], bounds: list[float], quiet: set[int]) -> tuple[list, int, int]:
    """Drop notes that start in quiet bars and cut notes held into one. Returns (notes, dropped, cut)."""
    def bar_of(t: float) -> int:
        lo, hi = 0, len(bounds) - 2
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if bounds[mid] <= t + 1e-6:
                lo = mid
            else:
                hi = mid - 1
        return lo

    kept, dropped, cut = [], 0, 0
    for n in notes:
        first = bar_of(n.start)
        if first in quiet:
            dropped += 1
            continue
        m = copy.deepcopy(n)
        for i in range(first + 1, len(bounds) - 1):
            if bounds[i] >= m.end - 1e-6:
                break
            if i in quiet:
                m.end = bounds[i]
                cut += 1
                break
        kept.append(m)
    return kept, dropped, cut


def apply(transcribed: list[pretty_midi.Instrument], reference: pretty_midi.PrettyMIDI,
          source: Path, output: Path) -> dict:
    """Write ``source`` to ``output`` with the rest rule applied and return a small report.

    If the rule would remove every generated note, the part is kept unchanged (an empty
    requested part would fail the run)."""
    generated = pretty_midi.PrettyMIDI(str(source))
    end = max(reference.get_end_time(), generated.get_end_time())
    bounds = bar_starts(reference, end)
    quiet = rest_bars(transcribed, bounds)
    report = {"transcribed_instruments": sum(1 for t in transcribed if t.notes),
              "bars": len(bounds) - 1, "rest_bars": [i + 1 for i in quiet],
              "dropped_notes": 0, "cut_notes": 0}
    output.parent.mkdir(parents=True, exist_ok=True)
    if not quiet:
        report["status"] = "not_applied" if not report["transcribed_instruments"] else "no_quiet_bars"
        generated.write(str(output))
        return report
    result = copy.deepcopy(generated)
    quiet_set = set(quiet)
    for inst in result.instruments:
        inst.notes, dropped, cut = silence(inst.notes, bounds, quiet_set)
        report["dropped_notes"] += dropped
        report["cut_notes"] += cut
    if not any(inst.notes for inst in result.instruments):
        report.update(status="kept_all_rest", dropped_notes=0, cut_notes=0)
        generated.write(str(output))
        return report
    result.instruments = [inst for inst in result.instruments if inst.notes]
    report["status"] = "applied"
    result.write(str(output))
    return report
