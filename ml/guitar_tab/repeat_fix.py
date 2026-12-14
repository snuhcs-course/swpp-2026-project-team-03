"""Repeat-based correction of the skyline lead/rhythm split.

skyline_tab.py gives guitar 1 (lead) the highest note at each onset. When the other guitar's chord sits above
the riff, or MuScriptor misses a riff note, the lead line picks up chord tones. Riffs repeat, so the bars that
play the same phrase can vote on what the line should be:

1. pitch: in a group of repeated bars, each sixteenth slot takes the note most of the bars agree on
   (`consensus`); dense sixteenth riffs pick the smoothest line through the transcribed notes instead
   (`consensus_line`, Viterbi), because a chord tone struck in every bar would win a per-slot vote;
2. AABA: a variant that only comes back every 2nd or 4th repeat is split off and voted on separately
   (`split_by_phase`);
3. keyboard evidence: when the keyboard part doubles the riff (its top line matches the lead up to octaves),
   its notes re-select among the guitar's own notes and outvote the guitar where they agree, and a bar where
   only the keyboard caught the riff gets it filled in (the keyboard is a separate stem, so its errors are
   independent of the guitar's);
4. rhythm: a sixteenth restrike that most repeats have but one bar merged into a longer note is split again
   (`rhythm_fix`), and a chord restruck at a bar line is completed (`complete_restrikes`);
5. a low chord tone sandwiched in the lead line goes back to the rhythm part (`move_chord_tops`), and a rhythm
   chord that changes a little early or late against its repeats is put back in place (`chord_fix`).

Guards keep the rules away from bars that are not a repeated riff: strummed groups, power-chord chugs, weak
patterns, jumps over an octave, and bars that would need many new notes (a variation, not an error) are left
alone. Only songs on one tempo and meter with notes on the sixteenth grid (beat_align output) are corrected.

Not solved: sections where only one guitar plays. Skyline still splits chord tops into a fake lead there;
transcription labels, onset patterns and the guitar stem's stereo image were tried and none of them finds
those sections reliably (README, 한계).

    python repeat_fix.py aligned.mid skyline_lead_rhythm.mid out.mid [--report out.json]

Written with Claude (AI); reviewed by Soobin Jo.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pretty_midi

# grouping repeated bars
SIM_MIN = 0.7           # two bars play the same phrase when >= 70% of their lead onsets match
FAR_SIM_MIN = 0.85      # stricter for bars more than three phrases apart (a riff coming back later in the song)
FAR_RHYTHM_MIN = 0.8    # ... and their onset slots must overlap this much (Jaccard)
PERIODS = range(2, 9)   # phrase length candidates, in bars
MIN_GROUP = 3           # vote only with three or more repeats
MAJORITY = 2 / 3        # a slot or a pitch needs 2/3 of the repeats
REGISTER = 9            # pitch candidates: median lead pitch of the group +- 9 semitones (no bass, no high chord tones)
MIN_PATTERN = 0.6       # skip a group whose agreed pattern has < 60% of its typical note count (a melody that changes)
# what counts as a riff
STRUM_MIN_VOICES = 3    # this many guitar notes starting together is a strum
STRUM_BAR_SHARE = 0.5   # a bar is strummed when this share of its onsets are strums
MIN_CLEAN = 2           # a group needs this many unstrummed bars (a song strummed throughout is left alone)
CLEAR_MAX = 2           # change a pitch only if some repeat has <= 2 notes near the target at that slot
MAX_JUMP = 12           # never move a note more than an octave (keeps solos from being overwritten by chord tones)
MAX_EDIT_SHARE = 1 / 2  # more new notes / onset changes than half the pattern (min 3) means a variation: leave it
# keyboard evidence
KB_DOUBLE = 0.5         # keyboard top line matching the lead this much (octaves ignored) doubles the riff
KB_FILL = 0.8           # fill a guitar bar from a riff pattern when the keyboard top line matches it this much
GUITAR_PROGRAMS = range(24, 32)
KEYBOARD_PROGRAMS = range(0, 8)


@dataclass
class Bar:
    lead: dict[int, int] = field(default_factory=dict)                               # slot -> lead pitch (onset)
    onset: dict[int, set[int]] = field(default_factory=lambda: defaultdict(set))     # slot -> guitar notes starting
    sounding: dict[int, set[int]] = field(default_factory=lambda: defaultdict(set))  # slot -> guitar notes sounding


def grid(midi: pretty_midi.PrettyMIDI) -> tuple[np.ndarray, float, int]:
    """Bar start times, sixteenth length (s), sixteenths per bar. Assumes one tempo and one meter (beat_align)."""
    ts = midi.time_signature_changes[0] if midi.time_signature_changes else None
    num, den = (ts.numerator, ts.denominator) if ts else (4, 4)
    sixteenth = 60.0 / midi.get_tempo_changes()[1][0] / 4
    slots = int(round(num * (16 / den)))
    starts = np.arange(0, midi.get_end_time() + 1e-6, slots * sixteenth)
    return starts, sixteenth, slots


def slot_of(t: float, sixteenth: float) -> int:
    return int(round(t / sixteenth))


def build_bars(lead: pretty_midi.Instrument, guitars: list[pretty_midi.Instrument],
               sixteenth: float, slots: int, n_bars: int, skip: set[int] = frozenset()) -> list[Bar]:
    """skip: off-grid bars; they get no lead, so they join no group and are never changed."""
    bars = [Bar() for _ in range(n_bars)]
    for n in lead.notes:
        b, k = divmod(slot_of(n.start, sixteenth), slots)
        if b < n_bars and b not in skip:
            bars[b].lead[k] = max(n.pitch, bars[b].lead.get(k, 0))
    for inst in guitars:
        for n in inst.notes:
            s0 = slot_of(n.start, sixteenth)
            s1 = max(slot_of(n.end, sixteenth), s0 + 1)
            b, k = divmod(s0, slots)
            if b < n_bars:
                bars[b].onset[k].add(n.pitch)
            for s in range(s0, s1):
                b, k = divmod(s, slots)
                if b < n_bars:
                    bars[b].sounding[k].add(n.pitch)
    return bars


def similarity(a: Bar, b: Bar, loose: bool = False) -> float:
    """Share of the union of lead onset slots where both bars start a note and the notes match
    (same pitch, or one bar's lead pitch is among the other's transcribed notes there)."""
    keys = set(a.lead) | set(b.lead)
    if not keys:
        return 0.0
    hit = 0
    for k in keys:
        if k in a.lead and k in b.lead:
            pa, pb = a.lead[k], b.lead[k]
            if pa == pb or pa in b.onset[k] or pb in a.onset[k] or (loose and a.onset[k] & b.onset[k]):
                hit += 1
    return hit / len(keys)


def union_find(n: int):
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def join(a, b):
        parent[find(a)] = find(b)
    return find, join


def choose_period(bars: list[Bar]) -> tuple[int | None, float]:
    best, score = None, 0.0
    for L in PERIODS:
        pairs = [(k, k + L) for k in range(len(bars) - L) if bars[k].lead and bars[k + L].lead]
        if len(pairs) < 4:
            continue
        frac = sum(similarity(bars[i], bars[j]) >= SIM_MIN for i, j in pairs) / len(pairs)
        if frac > score + 0.05:          # prefer the shorter period when two are close
            best, score = L, frac
    return best, score


def groups(bars: list[Bar], L: int) -> list[list[int]]:
    """Link bar k with k+L, k+2L, ... when they play the same phrase; keep groups of MIN_GROUP or more."""
    find, join = union_find(len(bars))
    for k in range(len(bars)):
        for j in range(k + L, len(bars), L):
            if not (bars[k].lead and bars[j].lead):
                continue
            if j - k <= 3 * L:
                ok = similarity(bars[k], bars[j]) >= SIM_MIN
            else:   # far apart (the riff returns later): nearly the same rhythm and nearly the same notes
                a, b = set(bars[k].lead), set(bars[j].lead)
                ok = (len(a & b) / len(a | b) >= FAR_RHYTHM_MIN
                      and similarity(bars[k], bars[j], loose=True) >= FAR_SIM_MIN)
            if ok:
                join(k, j)
    comp = defaultdict(list)
    for k in range(len(bars)):
        if bars[k].lead:
            comp[find(k)].append(k)
    return [sorted(v) for v in comp.values() if len(v) >= MIN_GROUP]


def strum_share(bar: Bar) -> float:
    """Share of the bar's guitar onset slots where STRUM_MIN_VOICES or more notes start together."""
    sizes = [len(v) for v in bar.onset.values() if v]
    return sum(n >= STRUM_MIN_VOICES for n in sizes) / len(sizes) if sizes else 0.0


def consensus(bars: list[Bar], members: list[int], slots: int) -> dict[int, int]:
    """The agreed lead of a group of repeated bars: slot -> pitch."""
    need = math.ceil(len(members) * MAJORITY)
    onsets = Counter(k for m in members for k in bars[m].lead)
    keep = sorted(k for k, c in onsets.items() if c >= need)
    center = float(np.median([p for m in members for p in bars[m].lead.values()]))
    votes: dict[int, Counter] = {}
    for k in keep:
        c = Counter()
        for m in members:
            # notes starting at the slot; if none (the slot is inside a long note), the notes sounding there
            pool = bars[m].onset[k] if bars[m].onset[k] else bars[m].sounding[k]
            for p in pool:
                if abs(p - center) <= REGISTER:
                    c[p] += 1
        votes[k] = c
    chosen: dict[int, int] = {}
    keep = [k for k in keep if votes[k]]          # no candidate in the register: drop the slot
    # settle clear winners first; a tie goes to the pitch nearest the already chosen neighbours (a connected line)
    order = sorted(keep, key=lambda k: -(votes[k].most_common(2)[0][1] -
                                          (votes[k].most_common(2)[1][1] if len(votes[k]) > 1 else 0)))
    for k in order:
        # when 2/3 of the repeats already have the same lead pitch, keep it (strummed songs: don't swap chord tones)
        picks = Counter(bars[m].lead[k] for m in members
                        if k in bars[m].lead and abs(bars[m].lead[k] - center) <= REGISTER)
        if picks and picks.most_common(1)[0][1] >= need:
            chosen[k] = picks.most_common(1)[0][0]
            continue
        top = votes[k].most_common()
        if not top or top[0][1] < need:
            continue
        best = [p for p, c in top if c == top[0][1]]
        if len(best) > 1:
            near = [chosen[j] for j in sorted(chosen, key=lambda j: abs(j - k))[:2]]
            if near:
                best.sort(key=lambda p: (min(abs(p - q) for q in near), -p))
            else:
                best.sort(key=lambda p: -p)
        chosen[k] = best[0]
    return chosen


LINE_DENSE = 0.75       # the agreed rhythm fills this share of the bar's slots: pick a connected line instead
LINE_REGISTER = 19      # candidate range then: median lead pitch +- 19 semitones (riffs that run far down)
LINE_MIN_SHARE = 1 / 3  # candidate: transcribed at that slot in at least a third of the repeats
LINE_MISS_COST = 8      # cost (in semitones) of a note missing from every repeat


def consensus_line(bars: list[Bar], members: list[int], slots: int) -> dict[int, int] | None:
    """Dense sixteenth riff: a per-slot vote is won by the other guitar's chord tone, which rings in every bar.
    Pick the line through the transcribed notes with the smallest steps instead (Viterbi);
    cost = semitones from the previous note + LINE_MISS_COST x share of repeats without the note."""
    n = len(members)
    need = math.ceil(n * MAJORITY)
    onsets = Counter(k for m in members for k in bars[m].lead)
    keep = sorted(k for k, c in onsets.items() if c >= need)
    if len(keep) < LINE_DENSE * slots:
        return None
    center = float(np.median([p for m in members for p in bars[m].lead.values()]))
    cands = []
    for k in keep:
        c = Counter()
        for m in members:
            pool = bars[m].onset[k] if bars[m].onset[k] else bars[m].sounding[k]
            for p in pool:
                if abs(p - center) <= LINE_REGISTER:
                    c[p] += 1
        cands.append({p: v for p, v in c.items() if v >= LINE_MIN_SHARE * n})
    if any(not c for c in cands):
        return None
    cost = [{p: (1 - v / n) * LINE_MISS_COST for p, v in cands[0].items()}]
    back = [{}]
    for i in range(1, len(keep)):
        cur, bk = {}, {}
        for p, v in cands[i].items():
            q, c0 = min(((q, cost[-1][q] + abs(p - q)) for q in cost[-1]), key=lambda x: x[1])
            cur[p] = c0 + (1 - v / n) * LINE_MISS_COST
            bk[p] = q
        cost.append(cur)
        back.append(bk)
    p = min(cost[-1], key=cost[-1].get)
    line = [p]
    for i in range(len(keep) - 1, 0, -1):
        p = back[i][p]
        line.append(p)
    return dict(zip(keep, reversed(line)))


PHASE_MULTS = (2, 4)    # look at the group by position in a 2L and a 4L cycle (AABA: only every 4th repeat differs)
PHASE_MIN_DIFF = 3      # the variant's pattern must differ from the rest in this many slots (not noise)
PHASE_TIGHT = 0.85      # and its bars must match their own pattern in 85% of its slots (a real variant repeats exactly)
PHASE_GAIN = 2          # and match it by this many more slots on average than the whole group's pattern


def split_by_phase(bars: list[Bar], members: list[int], L: int, slots: int) -> list[list[int]]:
    """Split off a variant that depends on which repeat it is (the B of AABA)."""
    def agree(ms, target):
        return np.mean([sum(bars[m].lead.get(k) == p for k, p in target.items()) for m in ms]) if ms else 0.0
    whole = consensus(bars, members, slots)
    for mult in PHASE_MULTS:
        parts = defaultdict(list)
        for m in members:
            parts[m % (L * mult)].append(m)
        for ms in parts.values():
            rest = [m for m in members if m not in ms]
            if len(ms) < MIN_GROUP or len(rest) < MIN_GROUP:
                continue
            sub = consensus(bars, ms, slots)
            other = consensus(bars, rest, slots)
            differ = sum(1 for k in set(sub) | set(other) if sub.get(k) != other.get(k))
            tight = agree(ms, sub) >= PHASE_TIGHT * len(sub)
            if differ >= PHASE_MIN_DIFF and tight and agree(ms, sub) - agree(ms, whole) >= PHASE_GAIN:
                return split_by_phase(bars, rest, L, slots) + [ms]
    return [members]


RHYTHM_SIM_MIN = 0.6      # rhythm repeat: onset slots of two bars overlap this much (Jaccard)
RHYTHM_MAX_SPLITS = 2     # split at most this many slots in a bar
RHYTHM_FAR_SIM_MIN = 0.8  # stricter for bars more than three phrases apart
RHYTHM_MAJORITY = 0.5     # a slot where more than half the repeats start a note (only restrikes are split)


def rhythm_fix(out: pretty_midi.PrettyMIDI, bars: list[Bar], sixteenth: float, slots: int,
               skip: set[int] = frozenset()) -> list[dict]:
    """A slot where most repeats restrike the note they just played, but this bar holds it (two sixteenths
    merged into an eighth): split the held notes of both guitar tracks there. No new pitches."""
    on = [set() if i in skip else set(k for k, v in b.onset.items() if v) for i, b in enumerate(bars)]
    jac = lambda a, b: len(a & b) / len(a | b) if (a | b) else 0.0
    best, score = None, 0.0
    for L in range(2, 9):     # not 1: in a song full of eighths every bar would join and rhythm variations vanish
        pairs = [(k, k + L) for k in range(len(bars) - L) if len(on[k]) >= 2 and len(on[k + L]) >= 2]
        if len(pairs) < 4:
            continue
        f = sum(jac(on[i], on[j]) >= RHYTHM_SIM_MIN for i, j in pairs) / len(pairs)
        if f > score:
            best, score = L, f
    if best is None:
        return []
    find, join = union_find(len(bars))
    for k in range(len(bars)):
        for j in range(k + best, len(bars), best):
            lim = RHYTHM_SIM_MIN if j - k <= 3 * best else RHYTHM_FAR_SIM_MIN
            if len(on[k]) >= 2 and len(on[j]) >= 2 and jac(on[k], on[j]) >= lim:
                join(k, j)
    comp = defaultdict(list)
    for k in range(len(bars)):
        if len(on[k]) >= 2:
            comp[find(k)].append(k)
    tracks = [i for i in out.instruments if not i.is_drum]
    log = []
    for members in comp.values():
        if len(members) < MIN_GROUP:
            continue
        need = math.floor(len(members) * RHYTHM_MAJORITY) + 1
        common = {k for k, c in Counter(k for m in members for k in on[m]).items() if c >= need}
        for m in members:
            # only offbeat sixteenths: fast sixteenth restrikes merging is a common transcription error,
            # but an empty eighth position can be a real quarter note (Day6 "한 페이지가 될 수 있게" bars 10, 12, 14)
            missing = sorted(k for k in common - on[m] if k % 2 == 1)
            if not missing or len(missing) > RHYTHM_MAX_SPLITS:
                continue
            done = []
            bar_start = m * slots * sixteenth
            for k in missing:
                t = (m * slots + k) * sixteenth
                held = {n.pitch for inst in tracks for n in inst.notes
                        if bar_start - 1e-6 <= n.start < t - 1e-6 and n.end > t + 1e-6}
                if not held:
                    continue

                def restrike(o):   # in bar o, does the note at k strike again a pitch from the previous onset?
                    prev = max((j for j in on[o] if j < k), default=None)
                    return prev is not None and bool(bars[o].onset[k] & bars[o].onset[prev])
                again = sum(1 for o in members if o != m and bars[o].onset[k] and restrike(o))
                if again < need - 1:
                    continue
                hit = False
                for inst in tracks:
                    add = []
                    for n in inst.notes:
                        if bar_start - 1e-6 <= n.start < t - 1e-6 and n.end > t + 1e-6:
                            add.append(pretty_midi.Note(velocity=n.velocity, pitch=n.pitch, start=t, end=n.end))
                            n.end = t
                            hit = True
                    inst.notes.extend(add)
                    inst.notes.sort(key=lambda n: (n.start, n.pitch))
                if hit:
                    done.append(k)
            if done:
                log.append({"bar": m + 1, "split_at": done})
    return log


def complete_restrikes(out: pretty_midi.PrettyMIDI, sixteenth: float, slots: int,
                       skip: set[int] = frozenset()) -> list[int]:
    """When most bar ends strike the same chord on the last two sixteenths and again on the next downbeat,
    a downbeat that has only part of that chord gets the whole chord back (copied per track)."""
    tracks = [i for i in out.instruments if not i.is_drum]
    at = [defaultdict(list) for _ in tracks]
    for t, inst in enumerate(tracks):
        for n in inst.notes:
            at[t][slot_of(n.start, sixteenth)].append(n)
    union = lambda s0: {n.pitch for t in range(len(tracks)) for n in at[t].get(s0, [])}
    n_bars = int(max((n.end for i in tracks for n in i.notes), default=0) / (slots * sixteenth)) + 1
    cases = []
    for b in range(1, n_bars):
        if b in skip or b - 1 in skip:
            continue
        last, prev = b * slots - 1, b * slots - 2
        u_last, u_prev, u_down = union(last), union(prev), union(b * slots)
        if u_last and u_last == u_prev and u_down:
            cases.append((b, u_last, u_down))
    same = [c for c in cases if c[2] == c[1]]
    if len(cases) < 4 or len(same) < MAJORITY * len(cases):
        return []
    fixed = []
    for b, u_last, u_down in cases:
        if u_down < u_last:                                 # part of the chord missing on the downbeat
            down, last = b * slots, b * slots - 1
            for t, inst in enumerate(tracks):
                cur = at[t].get(down, [])
                length = (cur[0].end - cur[0].start) if cur else 2 * sixteenth
                for n in cur:
                    inst.notes.remove(n)
                for n in at[t].get(last, []):
                    inst.notes.append(pretty_midi.Note(velocity=n.velocity, pitch=n.pitch,
                                                       start=down * sixteenth, end=down * sixteenth + length))
                inst.notes.sort(key=lambda n: (n.start, n.pitch))
            fixed.append(b + 1)
    return fixed


DROP_BELOW = 5    # a lead note this many semitones below both neighbouring lead notes ...


def move_chord_tops(out: pretty_midi.PrettyMIDI, sixteenth: float, slots: int,
                    skip: set[int] = frozenset()) -> list[int]:
    """... that is the top of a rhythm power chord (its octave below is in the rhythm part at the same onset)
    belongs to the chord, not the line: skyline took it while the lead guitar rested. Move it to the rhythm."""
    lead = next((i for i in out.instruments if "lead" in i.name.lower()), None)
    rhythm = next((i for i in out.instruments if not i.is_drum and i is not lead), None)
    if lead is None or rhythm is None:
        return []
    bar_sec = slots * sixteenth
    r_at = defaultdict(set)
    for n in rhythm.notes:
        r_at[slot_of(n.start, sixteenth)].add(n.pitch)
    moved, keep = [], []
    notes = sorted(lead.notes, key=lambda n: (n.start, -n.pitch))
    for i, n in enumerate(notes):
        prev = notes[i - 1] if i > 0 else None
        nxt = notes[i + 1] if i + 1 < len(notes) else None
        sandwiched = (prev is not None and nxt is not None
                      and prev.pitch - n.pitch >= DROP_BELOW and nxt.pitch - n.pitch >= DROP_BELOW
                      and n.start - prev.start <= bar_sec / 2 and nxt.start - n.start <= bar_sec / 2)
        if (sandwiched and int(n.start / bar_sec + 1e-6) not in skip
                and (n.pitch - 12) in r_at[slot_of(n.start, sixteenth)]):
            rhythm.notes.append(n)
            moved.append(int(n.start / bar_sec + 1e-6) + 1)
        else:
            keep.append(n)
    lead.notes = keep
    rhythm.notes.sort(key=lambda n: (n.start, n.pitch))
    return sorted(set(moved))


CHORD_SIM_MIN = 0.75      # chord repeat: the chord (lowest note) on each eighth matches this much
CHORD_MAX_FIX = 2         # change at most this many eighths in a bar


def chord_fix(out: pretty_midi.PrettyMIDI, sixteenth: float, slots: int,
              skip: set[int] = frozenset()) -> list[dict]:
    """Compare the rhythm part's chord progression across repeated bars. When 2/3 of the repeats strike chord X
    on an eighth and this bar strikes another chord there (a chord change transcribed early or late), take the
    notes of X from elsewhere in the same bar. Onsets and lengths stay; a bar without X is left alone."""
    rhythm = next((i for i in out.instruments if not i.is_drum and "lead" not in i.name.lower()), None)
    if rhythm is None:
        return []
    n_bars = int(max((n.end for n in rhythm.notes), default=0) / (slots * sixteenth)) + 1
    onset = defaultdict(list)
    for n in rhythm.notes:
        onset[slot_of(n.start, sixteenth)].append(n)
    eighths = range(0, slots, 2)

    def roots(b):  # on each eighth: the lowest pitch class of the chord sounding (last struck)
        cur, out_ = None, []
        for k in range(slots):
            ns = onset.get(b * slots + k)
            if ns:
                cur = min(n.pitch for n in ns) % 12
            if k % 2 == 0:
                out_.append(cur)
        return out_
    R = [roots(b) for b in range(n_bars)]
    sim = lambda a, b: (sum(x == y for x, y in zip(a, b) if x is not None and y is not None)
                        / max(1, sum(1 for x, y in zip(a, b) if x is not None and y is not None)))
    active = [b for b in range(n_bars) if b not in skip and sum(x is not None for x in R[b]) >= len(R[b]) // 2]
    best, score = None, 0.0
    for L in range(2, 9):
        pairs = [(k, k + L) for k in active if k + L < n_bars and (k + L) in active]
        if len(pairs) < 4:
            continue
        f = sum(sim(R[i], R[j]) >= CHORD_SIM_MIN for i, j in pairs) / len(pairs)
        if f > score:
            best, score = L, f
    if best is None:
        return []
    find, join = union_find(n_bars)
    act = set(active)
    for k in active:
        for j in range(k + best, n_bars, best):
            if j in act and sim(R[k], R[j]) >= CHORD_SIM_MIN:
                join(k, j)
    comp = defaultdict(list)
    for k in active:
        comp[find(k)].append(k)
    log = []
    for members in comp.values():
        if len(members) < MIN_GROUP:
            continue
        need = math.ceil(len(members) * MAJORITY)
        target = []
        for e in range(len(eighths)):
            c = Counter(R[m][e] for m in members if R[m][e] is not None)
            top = c.most_common(1)
            target.append(top[0][0] if top and top[0][1] >= need else None)
        for m in members:
            bad = [e for e, t in enumerate(target) if t is not None and R[m][e] is not None and R[m][e] != t]
            if not bad or len(bad) > CHORD_MAX_FIX:
                continue
            done = []
            for e in bad:
                k = m * slots + eighths[e]
                here = onset.get(k)
                if not here:
                    continue     # the chord is held here (not struck): leave it
                # if the chord would vanish from the bar and is not the next bar's first chord either, the bar
                # really has another progression (Don't Look Back in Anger bar 8: the Am of C -> Am -> G/B)
                old = R[m][e]
                rest = [x for i, x in enumerate(R[m]) if i not in bad]
                nxt = R[m + 1][0] if m + 1 < n_bars else None
                if old not in rest and old != nxt:
                    continue
                donor = next((onset[m * slots + j] for j in range(slots)
                              if onset.get(m * slots + j)
                              and min(n.pitch for n in onset[m * slots + j]) % 12 == target[e]), None)
                if donor is None:
                    continue
                start, end, vel = here[0].start, here[0].end, here[0].velocity
                for n in here:
                    rhythm.notes.remove(n)
                new = [pretty_midi.Note(velocity=vel, pitch=d.pitch, start=start, end=end) for d in donor]
                rhythm.notes.extend(new)
                onset[k] = new
                done.append(f"{eighths[e]}:{pretty_midi.note_number_to_name(48 + target[e])[:-1]}")
            if done:
                log.append({"bar": m + 1, "slots_to": done})
    rhythm.notes.sort(key=lambda n: (n.start, n.pitch))
    return log


def keyboard_lines(aligned: pretty_midi.PrettyMIDI, sixteenth: float, slots: int, n_bars: int) -> list[dict[int, int]]:
    """Top line of the keyboard parts (GM 0-7) per bar: slot -> pitch. Empty dicts when there is no keyboard."""
    lines = [dict() for _ in range(n_bars)]
    for inst in aligned.instruments:
        if inst.is_drum or inst.program not in KEYBOARD_PROGRAMS:
            continue
        for n in inst.notes:
            b, k = divmod(slot_of(n.start, sixteenth), slots)
            if b < n_bars:
                lines[b][k] = max(lines[b].get(k, 0), n.pitch)
    return lines


def octave_match(line: dict[int, int], other: dict[int, int]) -> tuple[float, int]:
    """Best share of slots where `line` moved by whole octaves equals `other`, and that shift."""
    keys = set(line) | set(other)
    if not keys:
        return 0.0, 0
    best = max((sum(line.get(k, -99) + sh == other.get(k) for k in keys), sh) for sh in (-24, -12, 0, 12, 24))
    return best[0] / len(keys), best[1]


OFF_GRID = 0.1    # a note more than 0.1 sixteenth away from the grid (a triplet, a swung note)


def off_grid_bars(sky: pretty_midi.PrettyMIDI, sixteenth: float, slots: int) -> set[int]:
    """Bars (0-based) where a guitar note of the skyline output starts off the sixteenth grid. Their notes cannot
    be put on slots without changing the rhythm, so these bars are neither compared, corrected nor rewritten."""
    out = set()
    for inst in sky.instruments:
        for n in inst.notes:
            x = n.start / sixteenth
            if abs(x - round(x)) > OFF_GRID:
                out.add(int(x // slots))
    return out


def skip_reason(aligned: pretty_midi.PrettyMIDI, lead: pretty_midi.Instrument | None, sixteenth: float) -> str | None:
    if lead is None:
        return "no lead track (one guitar)"
    if len(aligned.get_tempo_changes()[1]) > 1 or len(aligned.time_signature_changes) > 1:
        return "several tempos or meters"
    off = [abs(n.start / sixteenth - round(n.start / sixteenth)) > OFF_GRID for n in lead.notes]
    if off and sum(off) / len(off) > 0.05:
        return "notes off the sixteenth grid (triplets)"
    return None


def fix_midi(aligned: pretty_midi.PrettyMIDI, sky: pretty_midi.PrettyMIDI) -> tuple[pretty_midi.PrettyMIDI, dict]:
    """Correct a skyline lead/rhythm MIDI against the beat-aligned MIDI it came from. Returns (new MIDI, report)."""
    lead = next((i for i in sky.instruments if "lead" in i.name.lower()), None)
    guitars = [i for i in aligned.instruments if not i.is_drum and i.program in GUITAR_PROGRAMS]
    starts, sixteenth, slots = grid(aligned)
    reason = skip_reason(aligned, lead, sixteenth)
    if reason:
        return copy.deepcopy(sky), {"skipped": reason, "bars_changed": 0, "bars": len(starts)}
    off_grid = off_grid_bars(sky, sixteenth, slots)
    bars = build_bars(lead, guitars, sixteenth, slots, len(starts), off_grid)

    # keyboard doubling the riff: re-select the lead among this slot's guitar notes to match the keyboard
    kb = keyboard_lines(aligned, sixteenth, slots, len(bars))
    kb_edits = {}
    for m, bar in enumerate(bars):
        if len(bar.lead) < 8 or not kb[m]:
            continue
        share, sh = octave_match(kb[m], bar.lead)
        if share < KB_DOUBLE:
            continue
        for k, p in kb[m].items():
            q = p + sh
            if k in bar.lead and bar.lead[k] != q and q in bar.onset[k]:
                bar.lead[k] = q
                kb_edits[m * slots + k] = q

    L, score = choose_period(bars)
    report = {"period_bars": L, "period_score": round(score, 3), "groups": [], "changes": [],
              "off_grid_bars": sorted(b + 1 for b in off_grid),
              "bars": len(starts), "sixteenth": sixteenth, "slots_per_bar": slots}
    by_slot = defaultdict(list)
    for n in lead.notes:
        if slot_of(n.start, sixteenth) // slots not in off_grid:
            by_slot[slot_of(n.start, sixteenth)].append(n)
    lead_notes = {s: max(ns, key=lambda n: n.pitch) for s, ns in by_slot.items()}   # top note per onset
    double_stops = {s: [n for n in ns if n is not lead_notes[s]] for s, ns in by_slot.items() if len(ns) > 1}
    edits: dict[int, int | None] = {}   # absolute slot -> new pitch (None: remove the onset)
    riff_linked: set[int] = set()
    riff_targets: list[tuple[list[int], dict[int, int]]] = []
    tie_groups: set[int] = set()        # bars of groups whose first note continues the previous bar's last note
    all_groups = [part for g in (groups(bars, L) if L else []) for part in split_by_phase(bars, g, L, slots)]
    for members in all_groups:
        target = consensus_line(bars, members, slots) or consensus(bars, members, slots)
        # three or more bars of the group doubled by the keyboard: follow the keyboard majority per slot
        kb_voted = set()
        doubled = []
        for m in members:
            if kb[m]:
                share, sh = octave_match(kb[m], target)
                if share >= KB_DOUBLE:
                    doubled.append({k: p + sh for k, p in kb[m].items()})
        if len(doubled) >= 3:
            for k in list(target):
                votes = Counter(line[k] for line in doubled if k in line)
                if votes:
                    p, c = votes.most_common(1)[0]
                    if c >= len(doubled) / 2 and p != target[k]:
                        target[k] = p
                        kb_voted.add(k)
                        report.setdefault("keyboard_votes", []).append(
                            f"bars {members[0] + 1}..: {k}:{pretty_midi.note_number_to_name(p)}")
        typical = float(np.median([len(bars[m].lead) for m in members]))
        dense = typical >= LINE_DENSE * slots
        clean = [m for m in members if strum_share(bars[m]) < STRUM_BAR_SHARE]
        pcs = sorted(set(target.values()))
        power_only = all(((q - pcs[0]) % 12) in (0, 5, 7) for q in pcs)
        why = ("pattern too weak" if len(target) < MIN_PATTERN * typical else
               "power-chord tones only (palm-mute chug)" if power_only else
               "no riff bars (all strummed)" if len(clean) < MIN_CLEAN else None)
        report["groups"].append({"bars": [m + 1 for m in members], "clean_bars": [m + 1 for m in clean],
                                 "pattern": {k: pretty_midi.note_number_to_name(p) for k, p in sorted(target.items())},
                                 **({"skipped": why} if why else {})})
        if why:
            continue
        riff_linked.update(members)
        riff_targets.append((members, target))

        def last_pitch(b):
            return bars[b].lead[max(bars[b].lead)] if b >= 0 and bars[b].lead else None
        cont = sum(1 for o in members if 0 in bars[o].lead and last_pitch(o - 1) == bars[o].lead[0])
        if cont > len(members) / 2:
            tie_groups.update(members)
        limit = max(3, math.floor(len(target) * MAX_EDIT_SHARE))
        need = math.ceil(len(members) * MAJORITY)
        # a pitch may change only where some repeat has the target among <= CLEAR_MAX notes in the lead's register
        # (if every repeat strikes a chord there, nothing says which note is the line)
        clear_slots = {k for k, p in target.items()
                       if any(p in bars[o].onset[k] and
                              sum(1 for q in bars[o].onset[k] if abs(q - p) <= REGISTER) <= CLEAR_MAX for o in members)}
        rhythm_slots = sorted(k for k, c in Counter(k for o in members for k in bars[o].lead).items() if c >= need)
        # a bar with no repeat within three phrases joined only through a far match: re-select, never add or remove
        near_ok = {m for m in members
                   if any(o != m and abs(o - m) <= 3 * L and (o - m) % L == 0
                          and similarity(bars[m], bars[o]) >= SIM_MIN for o in members)}
        for m in members:
            bar = bars[m]
            diff = {}
            for k, p in target.items():
                if k in bar.lead:
                    # dense riff: re-select any note this bar's transcription has at the slot, whatever the jump
                    reselect = (dense and p in bar.onset[k]) or k in kb_voted
                    if bar.lead[k] != p and (reselect or (abs(bar.lead[k] - p) <= MAX_JUMP and k in clear_slots)):
                        diff[k] = p
                else:
                    diff[k] = p                 # new onset (splits the note sounding there)
            extra = [k for k in bar.lead if k not in target
                     and sum(k in bars[o].lead for o in members) <= len(members) / 3]
            # slots where most repeats start a note but the pitch varies (a changing first note)
            moved, copied = [], []
            for k in rhythm_slots:
                if k in target or k in bar.lead:
                    continue
                near_extra = [j for j in (k + 1, k - 1) if j in extra]
                if near_extra:            # a note one sixteenth off: move it back instead of deleting it
                    j = near_extra[0]
                    diff[k] = bar.lead[j]
                    moved.append(f"{j}->{k}:{pretty_midi.note_number_to_name(bar.lead[j])}")
                    continue              # j stays in `extra`, so the old onset is removed
                for o in (m + 1, m - 1):  # a missed note: take it from a neighbouring bar with the same shape
                    if 0 <= o < len(bars) and k in bars[o].lead:
                        same = [j for j in bar.lead if j in bars[o].lead]
                        if bar.lead and sum(bar.lead[j] == bars[o].lead[j] for j in same) >= 0.8 * len(bar.lead):
                            diff[k] = bars[o].lead[k]
                            copied.append(f"{k}:{pretty_midi.note_number_to_name(bars[o].lead[k])} (bar {o + 1})")
                            break
            if not diff and not extra:
                continue
            # re-selecting a note the transcription has is free; only filled notes and onset changes count,
            # and slots set by the keyboard vote have independent evidence
            costly = sum(1 for k, p in diff.items()
                         if (k not in bar.lead or p not in bar.onset[k]) and k not in kb_voted) + len(extra)
            if costly > (limit if m in near_ok else 0):
                report["changes"].append({"bar": m + 1, "skipped": ("too different (variation)" if m in near_ok
                                                                    else "far-only match needs new notes"),
                                          "diff_slots": costly})
                continue
            for k, p in diff.items():
                edits[m * slots + k] = p
            for k in extra:
                edits[m * slots + k] = None
            report["changes"].append({
                "bar": m + 1,
                "pitch": [f"{k}:{pretty_midi.note_number_to_name(bar.lead[k])}->{pretty_midi.note_number_to_name(p)}"
                          + ("" if p in bar.onset[k] else " (filled)")
                          for k, p in diff.items() if k in bar.lead],
                "added_onsets": [f"{k}:{pretty_midi.note_number_to_name(p)}" for k, p in diff.items()
                                 if k not in bar.lead],
                "removed_onsets": extra, "moved_onsets": moved, "copied_from_neighbor": copied})

    report["keyboard_reselect"] = sorted({s0 // slots + 1 for s0 in kb_edits})
    for s0, p in kb_edits.items():
        edits.setdefault(s0, p)
    # a bar where the guitar has no riff (only chords) but the keyboard top line matches a riff pattern
    filled = []
    for m in range(len(bars)):
        if m in riff_linked or m in off_grid or len(kb[m]) < 8:
            continue
        best = max(((octave_match(kb[m], t)[0], i) for i, (_, t) in enumerate(riff_targets)), default=(0, None))
        if best[0] < KB_FILL:
            continue
        t = riff_targets[best[1]][1]
        for k in range(slots):
            if k in t:
                edits[m * slots + k] = t[k]
            elif m * slots + k in lead_notes:
                edits[m * slots + k] = None
        filled.append(m + 1)
    report["keyboard_filled"] = filled
    # keep a downbeat that repeats the previous bar's last note (within an eighth) in groups that play it that way
    for s0, p in list(edits.items()):
        if p is None or s0 % slots != 0 or s0 not in lead_notes or (s0 // slots) not in tie_groups:
            continue
        prev = max((t for t in lead_notes if t < s0), default=None)
        if (prev is not None and s0 - prev <= 2 and prev not in edits
                and lead_notes[prev].pitch == lead_notes[s0].pitch):
            del edits[s0]
            report.setdefault("tie_protected", []).append(s0 // slots + 1)

    # rebuild only the bars with a change; every other lead note keeps its own onset, length and velocity
    edited_bars = {x // slots for x in edits}
    starts_map = {x: n.pitch for x, n in lead_notes.items()}
    ends_map = {x: slot_of(n.end, sixteenth) for x, n in lead_notes.items()}
    velocity = {x: n.velocity for x, n in lead_notes.items()}
    extended = {}                       # untouched note -> new end slot (the next onset was removed)
    for x, p in edits.items():
        if p is None:
            prev = max((t for t in starts_map if t < x), default=None)
            if prev is not None:
                ends_map[prev] = max(ends_map[prev], ends_map.get(x, x + 1))
                if prev // slots not in edited_bars:
                    extended[prev] = ends_map[prev]
            starts_map.pop(x, None)
            ends_map.pop(x, None)
        else:
            if x not in starts_map:
                prev = max((t for t in starts_map if t < x), default=None)
                ends_map[x] = ends_map[prev] if prev is not None and ends_map[prev] > x else x + 2
                velocity[x] = velocity.get(prev, 90) if prev is not None else 90
            starts_map[x] = p
    order = sorted(starts_map)
    new = []
    for i, x in enumerate(order):
        if x // slots not in edited_bars:
            continue
        e = ends_map.get(x, x + 1)
        if i + 1 < len(order):
            e = min(e, order[i + 1])
        e = max(e, x + 1)
        new.append(pretty_midi.Note(velocity=velocity.get(x, 90), pitch=starts_map[x],
                                    start=x * sixteenth, end=e * sixteenth))
        if x in double_stops and x not in edits:      # keep the lower note of an untouched double-stop
            new += [pretty_midi.Note(velocity=d.velocity, pitch=d.pitch, start=x * sixteenth, end=e * sixteenth)
                    for d in double_stops[x]]
    new_starts = sorted(n.start for n in new)
    for n in lead.notes:
        x = slot_of(n.start, sixteenth)
        if x // slots in edited_bars and x // slots not in off_grid:
            continue
        kept = copy.copy(n)
        if x in extended:
            kept.end = max(kept.end, extended[x] * sixteenth)
        later = [t for t in new_starts if kept.start + 1e-6 < t < kept.end - 1e-6]
        if later:                                     # a rebuilt bar now starts a note inside it
            kept.end = later[0]
        new.append(kept)
    out = copy.deepcopy(sky)
    for inst in out.instruments:
        if inst.name == lead.name:
            inst.notes = sorted(new, key=lambda n: (n.start, n.pitch))
    report["rhythm_splits"] = rhythm_fix(out, bars, sixteenth, slots, off_grid)
    report["restrikes_completed"] = complete_restrikes(out, sixteenth, slots, off_grid)
    report["chord_tops_moved"] = move_chord_tops(out, sixteenth, slots, off_grid)
    report["chord_fixes"] = chord_fix(out, sixteenth, slots, off_grid)
    report["bars_changed"] = sum(1 for c in report["changes"] if "skipped" not in c)
    return out, report


def fix(aligned_path: Path, skyline_path: Path, out_path: Path) -> dict:
    out, report = fix_midi(pretty_midi.PrettyMIDI(str(aligned_path)), pretty_midi.PrettyMIDI(str(skyline_path)))
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    out.write(str(out_path))
    return report


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("aligned", type=Path, help="beat-aligned MIDI (all parts; the keyboard part is used as evidence)")
    p.add_argument("skyline", type=Path, help="skyline_lead_rhythm.mid from skyline_tab.py")
    p.add_argument("out", type=Path)
    p.add_argument("--report", type=Path)
    a = p.parse_args()
    report = fix(a.aligned, a.skyline, a.out)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if a.report:
        a.report.write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
