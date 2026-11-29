#!/usr/bin/env python3
"""Experiment: beat and quantization fixes for the keyboard (piano + other) part, on top of
ml/beat_align/align.py. Not part of the pipeline yet.

Beat level (before alignment)
  A. fill_half_tempo   Where Beat This! counted half notes for a while (4+ beat intervals in a row at about
                       2x the median), a beat is inserted in the middle of each such interval. Single long
                       intervals are left alone (filling one shifts every later bar, and it was as often
                       wrong as right).
  B. choose_bar_phase  align.py's bar phase (first downbeat + drum backbeat rule) is kept unless the phase
                       that puts the most Beat This! downbeats on beat 1 differs AND keyboard chords change at
                       least HARM_RATIO times as much on that phase's beat 1.

Note level
  1. fix_runs          Runs of evenly spaced keyboard chords (3+ onsets, spacing within TOL of a 16th, 8th,
                       quarter ...) are placed on the grid together (chord k at start + k * spacing). A
                       beat-spaced run starting within BEAT_SNAP of a beat starts on the beat; otherwise the
                       start snaps to an 8th position when the song is mostly on 8ths (EIGHTH_SHARE); when it
                       is halfway between two positions, the in-bar start that confident runs use wins.
                       A chord shared by two runs is moved once.
  2. fix_ends          After alignment, a keyboard note ending one 16th before or after the next keyboard
                       chord ends exactly at that chord.
  3. fix_chord_ends    After alignment, notes of one keyboard track that start together end together (most
                       common end, cut at the track's next onset).

Output: "<name> - 1_current.mid" (align.py as the pipeline runs it, drum sync on) and
"<name> - 6_beats+runs+ends+chords.mid" (A, B, 1, 2, 3), plus "<name> - report.json".
--all-variants also writes the note fixes one by one without A/B.

    python experiments/beat-fix/beat_fix.py --keys gated.mid --drums drums_gated.mid \
        --beats beats.json --out-dir out --name "Beautiful Things"

Inputs are the gated keyboard MIDI and drum MIDI before alignment and the Beat This! JSON
({"beats": [...], "downbeats": [...]}). Only keyboard notes are changed; drums go through align.py.

Written with Claude (AI); experiment script.
"""
import argparse
import copy
import itertools
import json
import sys
from collections import Counter
from pathlib import Path

import mido
import numpy as np
import pretty_midi

EIGHTH_SHARE = 0.8   # song counts as "mostly on 8ths" above this share
BEAT_SNAP = 1.25     # cells; a beat-spaced run starting this close to a beat starts on the beat (an off-beat
                     # push/skank sits ~2 cells = an 8th away and is not pulled onto the beat)
TOL = 0.2            # spacing tolerance (fraction of the spacing)
MIN_CHORDS = 3
MAX_MOVE = 1.5       # cells (16ths); a run that would move a chord further is left alone
AMBIGUOUS = 0.15     # start within this many steps of the halfway point counts as ambiguous
CHORD_GAP = 0.04     # seconds; onsets closer than this are one chord


def grid(align, beats, downbeats, onsets):
    """Beat times as align.py will use them (compound meters fixed) and cells per beat."""
    b = np.unique(np.asarray(beats, float))
    d = np.asarray(downbeats, float)
    found, dbpm, bb = align.detect_compound(b, onsets, d)
    if found:
        b, d = map(np.asarray, align.fix_beats(b, d, dbpm, bb))
    bpb = align.estimate_beats_per_bar(np.asarray(b), np.asarray(d))
    off = align.compute_beat_offset(np.asarray(b), np.asarray(d), bpb)
    return np.asarray(b), (6 if found else 4), bpb, off


def chords_of(midi):
    notes = sorted((n for i in midi.instruments if not i.is_drum for n in i.notes), key=lambda n: n.start)
    out = []
    for n in notes:
        if out and n.start - out[-1][0].start < CHORD_GAP:
            out[-1].append(n)
        else:
            out.append([n])
    return out


def find_runs(p, levels):
    runs, i = [], 0
    while i < len(p) - 1:
        d = p[i + 1] - p[i]
        v = min(levels, key=lambda L: abs(d - L))
        if abs(d - v) > TOL * v:
            i += 1
            continue
        j = i + 1
        while j + 1 < len(p) and abs((p[j + 1] - p[j]) - v) <= TOL * v:
            j += 1
        if j - i + 1 >= MIN_CHORDS:
            runs.append((i, j, v))
            i = j
        else:
            i += 1
    return runs


def fix_runs(midi, beats, sub, bpb, off):
    """Fix 1, in place. Returns stats."""
    idx = np.arange(len(beats))
    to_cell = lambda t: (np.interp(t, beats, idx) + off) * sub
    to_time = lambda c: np.interp(c / sub - off, idx, beats)
    ch = chords_of(midi)
    if len(ch) < MIN_CHORDS:
        return {"runs": 0, "moved_chords": 0}
    t = np.array([np.median([n.start for n in c]) for c in ch])
    p = to_cell(t)
    eighth_share = float(np.mean(np.round(p) % 2 == 0))
    mostly_8ths = eighth_share >= EIGHTH_SHARE
    levels = [1, 2, 4] if sub == 4 else [1, 2, 3, 6]
    bar = bpb * sub
    plans, starts = [], Counter()
    for i, j, v in find_runs(p, levels):
        k = np.arange(j - i + 1)
        start = float(np.mean(p[i:j + 1] - v * k))
        if v == sub and abs(start - round(start / sub) * sub) <= BEAT_SNAP:
            step = v                      # beat-spaced run close to a beat starts on the beat
        elif v in (2, sub) and mostly_8ths:
            step = 2                      # 8th- or beat-spaced run starts on an 8th
        else:
            step = 1                      # otherwise any 16th (keeps off-beat pushes / skanks)
        c_raw = np.mean(p[i:j + 1] - v * k) / step
        frac = c_raw - np.floor(c_raw)
        ambiguous = abs(frac - 0.5) < AMBIGUOUS
        cands = [np.floor(c_raw) * step, np.ceil(c_raw) * step] if ambiguous else [round(c_raw) * step]
        plans.append((i, j, v, k, cands))
        if not ambiguous:
            starts[(v, int(cands[0] % bar))] += 1
    moved = runs = amb = 0
    target = {}   # chord index -> grid cell; a chord shared by two runs keeps the first run's position
    for i, j, v, k, cands in plans:
        if len(cands) == 2:   # pick the in-bar start position confident runs use most
            amb += 1
            cands = [max(cands, key=lambda c: (starts[(v, int(c % bar))], -abs(c - (np.mean(p[i:j + 1] - v * k)))))]
        q = cands[0] + v * k
        if np.max(np.abs(q - p[i:j + 1])) > MAX_MOVE:
            continue
        runs += 1
        for kk in k:
            target.setdefault(i + int(kk), q[kk])
    for ci, cell in target.items():
        delta = float(to_time(cell)) - t[ci]
        if abs(delta) > 0.005:
            moved += 1
        for n in ch[ci]:
            n.start += delta
            n.end += delta
    return {"eighth_share": round(eighth_share, 3), "mostly_8ths": mostly_8ths,
            "runs": runs,
            "ambiguous_runs": amb, "moved_chords": moved, "chords": len(ch)}


def fix_ends(path_in, path_out):
    """Fix 2 on an aligned MIDI file (ticks on a 16th grid): a keyboard note ending one 16th before or after
    the next keyboard onset ends exactly there. Returns number of notes changed."""
    mf = mido.MidiFile(path_in)
    cell = mf.ticks_per_beat // 4
    tracks = _notes_by_track(mf)
    on = np.array(sorted({n[0] for drum, notes, _ in tracks if not drum for n in notes}))
    changed = 0
    for drum, notes, _ in tracks:
        if drum:
            continue
        for n in notes:
            k = np.searchsorted(on, n[0], side="right")
            if k < len(on) and abs(int(on[k]) - n[1]) == cell:
                n[1] = int(on[k])
                changed += 1
    _write(mf, tracks, path_out)
    return changed


def _notes_by_track(mf):
    """[(is_drum, [[start, end, channel, pitch, velocity], ...])] in ticks."""
    out = []
    for tr in mf.tracks:
        drum = any(m.type == "note_on" and m.channel == 9 for m in tr)
        t, open_, notes, meta = 0, {}, [], []
        for m in tr:
            t += m.time
            if m.type == "note_on" and m.velocity > 0:
                if (m.channel, m.note) in open_:   # re-struck while still sounding: close the old one here
                    s, v = open_.pop((m.channel, m.note))
                    if t > s:
                        notes.append([s, t, m.channel, m.note, v])
                open_[(m.channel, m.note)] = (t, m.velocity)
            elif m.type in ("note_off", "note_on"):
                if (m.channel, m.note) in open_:
                    s, v = open_.pop((m.channel, m.note))
                    notes.append([s, t, m.channel, m.note, v])
            else:
                meta.append((t, m))
        out.append((drum, notes, meta))
    return out


def _write(mf, tracks, path):
    res = mido.MidiFile(ticks_per_beat=mf.ticks_per_beat, type=mf.type)
    for drum, notes, meta in tracks:
        ev = [(t, 0, m) for t, m in meta if m.type != "end_of_track"]
        for s, e, ch, p, v in notes:
            ev.append((e, 1, mido.Message("note_off", channel=ch, note=p, velocity=0)))
            ev.append((s, 2, mido.Message("note_on", channel=ch, note=p, velocity=v)))
        ev.sort(key=lambda x: (x[0], x[1]))
        tr, prev = mido.MidiTrack(), 0
        for t, _, m in ev:
            tr.append(m.copy(time=t - prev))
            prev = t
        tr.append(mido.MetaMessage("end_of_track", time=0))
        res.tracks.append(tr)
    res.save(path)


def fix_chord_ends(path_in, path_out):
    """Fix 3 on an aligned MIDI file: in each keyboard track, notes that start together and already end
    within one 16th of each other end together (at the most common end; ties -> the earlier end), and a note
    ending at most one 16th after the track's next onset ends at that onset. Notes held clearly longer
    (a bass or pad under moving chords) are left alone. Returns number of notes changed."""
    mf = mido.MidiFile(path_in)
    cell = mf.ticks_per_beat // 4
    tracks = _notes_by_track(mf)
    changed = 0
    for drum, notes, _ in tracks:
        if drum or not notes:
            continue
        groups = {}
        for n in notes:
            groups.setdefault(n[0], []).append(n)
        onsets = np.array(sorted(groups))
        for s, grp in groups.items():
            cnt = Counter(n[1] for n in grp)
            common = min(cnt, key=lambda e: (-cnt[e], e))
            k = np.searchsorted(onsets, s, side="right")
            nxt = int(onsets[k]) if k < len(onsets) else None
            for n in grp:
                e = common if abs(n[1] - common) <= cell else n[1]
                if nxt is not None and 0 < e - nxt <= cell:
                    e = nxt
                e = max(e, s + cell)
                if e != n[1]:
                    n[1] = e
                    changed += 1
    _write(mf, tracks, path_out)
    return changed


HALF_END_MAX = 0.25  # the intro / ending stretch may cover at most this share of the song's beats
HALF_NEAR = 32     # beat intervals next to the intro / ending that give its neighbouring tempo
HALF_MIN_RUN = 4   # ~2x beat intervals in a row before a section counts as tracked at half tempo


def _stretches(iv, tol=0.15):
    """Runs of beat intervals within tol of the run's running median: [(first, last, median)]."""
    out, a = [], 0
    for k in range(1, len(iv) + 1):
        if k == len(iv) or abs(iv[k] / np.median(iv[a:k]) - 1) > tol:
            out.append((a, k - 1, float(np.median(iv[a:k]))))
            a = k
    return out


def fill_half_tempo(beats, lo=1.7, hi=2.3, min_run=HALF_MIN_RUN):
    """Fix A: insert a midpoint beat into every ~2x interval inside runs of >= min_run such intervals
    (Beat This! counting half notes for a while). Single long intervals are left alone: filling one
    shifts every later bar, and it was as often wrong as right. Returns (beats, added)."""
    B = np.asarray(beats, float)
    iv = np.diff(B)
    med = np.median(iv)
    dbl = (iv > lo * med) & (iv < hi * med)
    fill = np.zeros(len(iv), bool)
    k = 0
    while k < len(iv):
        if not dbl[k]:
            k += 1
            continue
        j = k
        while j + 1 < len(iv) and dbl[j + 1]:
            j += 1
        if j - k + 1 >= min_run:
            fill[k:j + 1] = True
        k = j + 1
    out = [B[0]]
    for x, v in enumerate(iv):
        if fill[x]:
            out.append(B[x] + v / 2)
        out.append(B[x + 1])
    return np.array(out), int(fill.sum())


def fill_half_intro(beats, lo=1.7, hi=2.3, min_run=HALF_MIN_RUN):
    """--short-beats, after the tempo-gap fixes: the first stretch of steady beats (at most
    HALF_END_MAX of the song) at ~2x the HALF_NEAR intervals next to it was counted at half tempo by Beat This!;
    a midpoint beat goes into each of its intervals. fill_half_tempo compares with the song-wide median only,
    which comes from the main tempo, so a half-counted intro or ending at another tempo is missed (Black
    Parade: intro counted at 75 before a 150 section, median beat at 192). Mid-song stretches are not compared
    with their neighbours: that doubled whole sections (SPYAIR, Let Her Go). Runs after the tempo-gap fixes so
    their checks see the beats they saw before. Returns (beats, filled intervals)."""
    B = np.asarray(beats, float)
    iv = np.diff(B)
    fill = np.zeros(len(iv), bool)
    st = _stretches(iv)
    for a, e, m in (st[0],):     # intro only: endings at half speed were real (DAY6, SPYAIR), mid-song too noisy
        if e - a + 1 < min_run or e - a + 1 > HALF_END_MAX * len(iv):   # an end, not most of the song
            continue
        near = iv[e + 1:e + 1 + HALF_NEAR] if a == 0 else iv[max(0, a - HALF_NEAR):a]
        if len(near) >= min_run and lo <= m / np.median(near) <= hi:
            fill[a:e + 1] = True
    out = [B[0]]
    for x, v in enumerate(iv):
        if fill[x]:
            out.append(B[x] + v / 2)
        out.append(B[x + 1])
    return np.array(out), int(fill.sum())


INTRO_STABLE = 8     # intervals in a row within INTRO_TOL of their median make the first stable stretch
INTRO_TOL = 0.1
INTRO_FIT = 0.03      # beat length searched within +-3% of the stable stretch's median
INTRO_FIT_TOL = 0.05  # beats; an onset this close to a 16th or 8th-triplet slot counts as on the grid
INTRO_SPARSE = 0.5    # intro with fewer Beat This! beats than this share of the expected count is 'empty'
INTRO_PULSE_MIN = 4   # chords needed to read a pulse from them
INTRO_PULSE_CV = 0.12 # chord intervals within this spread count as a steady pulse
INTRO_BARS_ON = True   # 흰수염고래: 3/4 intro on Beat This! downbeats, joined to the body by link_intro_bars
INTRO_BAR_TOL = 0.06  # s; intro Beat This! beats this close to its downbeats are downbeats only
INTRO_BAR_FIT = 0.2   # a bar's beat count may stretch its beats by this much against the song's beat
INTRO_FIT_MIN = 8     # fewer onsets before the stretch: keep the median


def intro_beat_length(anchor, onsets, m):
    """Beat length for counting back from `anchor`: the length within INTRO_FIT of m that puts the most
    onsets before `anchor` on a 16th or 8th-triplet slot (within INTRO_FIT_TOL beat). A long intro counted back
    with the median of the stable stretch drifts off the notes (03_jae_woo: 49 beats, 0.22 s off)."""
    t = np.asarray([x for x in onsets if x < anchor - 0.5 * m], float)
    if len(t) < INTRO_FIT_MIN:
        return m
    def share(L):
        p = (anchor - t) / L
        dev = np.minimum(np.abs(p * 4 - np.round(p * 4)) / 4, np.abs(p * 3 - np.round(p * 3)) / 3)
        return float(np.mean(dev <= INTRO_FIT_TOL))
    cands = m * np.linspace(1 - INTRO_FIT, 1 + INTRO_FIT, 401)
    scores = np.array([share(L) for L in cands])
    best = cands[scores >= scores.max() - 1e-9]
    best_l = float(best[np.argmin(np.abs(best - m))])     # ties: closest to the median
    return best_l if share(best_l) > share(m) else m


def intro_pulse_beats(anchor, n_bt, onsets, m, first_onset):
    """Intro Beat This! left (almost) empty but the notes come as chords at a steady pulse, slower or faster
    than the song (21 Guns: chords every ~1.7 s, beats only at 1.1 and 13.0 s). Each chord goes on a beat:
    the pulse is the median chord interval split into round(median / m) beats, every interval gets
    round(interval / pulse) beats spread evenly. From the last chord to `anchor` the song's beat m fills in
    (a held last chord keeps the song tempo). Returns (beats before anchor, pulse beat) or None."""
    expected = (anchor - first_onset) / m
    if n_bt >= INTRO_SPARSE * expected:
        return None
    t = np.sort(np.asarray([x for x in onsets if x < anchor - 0.5 * m], float))
    ev = [t[0]]
    for x in t[1:]:
        if x - ev[-1] >= 0.5 * m:          # notes within half a beat of a chord belong to it
            ev.append(x)
    ev = np.asarray(ev)
    if len(ev) < INTRO_PULSE_MIN:
        return None
    iv = np.diff(ev)
    med = float(np.median(iv))
    if np.std(iv) / med > INTRO_PULSE_CV:
        return None
    per = max(1, int(round(med / m)))
    L = med / per
    beats = []
    for a0, a1 in zip(ev[:-1], ev[1:]):
        k = max(1, int(round((a1 - a0) / L)))
        beats += list(a0 + (a1 - a0) * np.arange(k) / k)
    k = max(1, int(round((anchor - ev[-1]) / m)))
    beats += list(ev[-1] + (anchor - ev[-1]) * np.arange(k) / k)
    return np.asarray(beats), L


def intro_downbeat_bars(anchor, b_before, downbeats, m, first_onset, bpb=4):
    """Intro where Beat This! marked only downbeats (3+ beats before the stable stretch, each on a downbeat):
    every downbeat-to-downbeat span is one bar of round(span / m) beats (2..bpb), so a short 3/4 intro keeps
    its bars (흰수염고래: downbeats 0.38 2.60 4.68 6.78 9.86 s -> bars of 3, 3, 3, 4 beats; counting back
    from the stable stretch put them on a 4/4 grid). Returns (beats before anchor, [bar lengths]) or None."""
    d = np.asarray(downbeats, float)
    bb = np.asarray(b_before, float)
    if len(bb) < 3 or first_onset < bb[0] - 0.5 * m:
        return None
    if not all(np.min(np.abs(d - x)) <= INTRO_BAR_TOL for x in bb):
        return None
    beats, bars = [], []
    for a0, a1 in zip(bb[:-1], bb[1:]):
        k = int(np.clip(round((a1 - a0) / m), 2, bpb))
        if abs((a1 - a0) / (k * m) - 1) > INTRO_BAR_FIT:
            return None
        beats += list(a0 + (a1 - a0) * np.arange(k) / k)
        bars.append(k)
    k = max(1, int(round((anchor - bb[-1]) / m)))
    beats += list(bb[-1] + (anchor - bb[-1]) * np.arange(k) / k)
    return np.asarray(beats), bars


SPARSE_RATIO = 1.5    # beat intervals this many times the steady beat before them are a sparse stretch
SPARSE_MIN = 3        # intervals in a row
SPARSE_STEADY = 4     # the stretch ends where this many steady intervals in a row begin
SPARSE_DB_TOL = 0.06  # s; the stretch must start and end on Beat This! downbeats


def fix_sparse_bars(beats, downbeats, onsets, bpb=4):
    """--short-beats: where the music slows down and holds (ritardando, fermata), Beat This! marks only a few
    beats (흰수염고래 18-30 s: 18.18 19.64 21.52 23.02 29.64 against 0.68 s before), so a few beats hold
    several bars. In a run of SPARSE_MIN+ intervals over SPARSE_RATIO times the steady beat before it, from
    one Beat This! downbeat to another (the run is cut at its last downbeat) and with at least one interval of a
    whole bar or more (a hold; an evenly half-counted ending such as DAY6's stays as it is), the bar lines are the downbeats inside, plus the first note after a
    bar or more without new notes (the entry after a fermata, 26.91 s). Each span between bar lines gets
    max(1, round(span without its longest silence / bar)) bars: a held bar counts once however long it is.
    Every bar gets bpb evenly spaced beats. Returns (beats, fixes)."""
    b = np.asarray(beats, float)
    d = np.asarray(downbeats, float)
    on = np.unique(np.round(np.asarray(onsets, float), 3))
    iv = np.diff(b)
    out, fixes, k = [b[0]], [], 0
    while k < len(iv):
        if k < 8:
            out.append(b[k + 1])
            k += 1
            continue
        m = float(np.median(iv[k - 8:k]))
        j = k
        while j < len(iv) and iv[j] > SPARSE_RATIO * m:
            j += 1
        if j - k >= SPARSE_MIN:      # long gaps scattered just after it belong to the stretch too (흰수염고래 33, 35.8 s)
            while j < len(iv) and np.any(iv[j:j + SPARSE_STEADY] > SPARSE_RATIO * m):
                j += 1 + int(np.argmax(iv[j:j + SPARSE_STEADY] > SPARSE_RATIO * m))
        near = lambda t: len(d) and np.min(np.abs(d - t)) <= SPARSE_DB_TOL
        after = [e for e in range(j, min(j + bpb, len(b) - 1) + 1) if near(b[e])]
        ends = [e for e in range(k + SPARSE_MIN, j + 1) if near(b[e])]
        if j - k >= SPARSE_MIN and after:      # end on the first downbeat at or within a bar after the run
            j = after[0]
        elif ends:                             # else on its last downbeat
            j = ends[-1]
        a0, a1 = b[k], b[j]
        if (j - k >= SPARSE_MIN and near(a0) and near(a1)
                and np.max(iv[k:j]) >= bpb * m):   # a hold of a bar or more: evenly half-counted stretches stay
            bar = bpb * m
            lines = [a0] + [x for x in d if a0 + 0.5 * m < x < a1 - 0.5 * m] + [a1]
            inside = on[(on > a0 + 0.5 * m) & (on < a1 - 0.5 * m)]
            prev = on[on <= a0 + 0.5 * m]
            last = prev[-1] if len(prev) else a0
            for x in inside:                       # first note after a bar or more of no new notes
                if x - last >= bar:
                    lines.append(x)
                last = x
            lines = sorted(set(round(x, 3) for x in lines))
            bars = []
            for s0, s1 in zip(lines[:-1], lines[1:]):
                seg = np.concatenate([[s0], on[(on > s0) & (on < s1)], [s1]])
                gap = float(np.max(np.diff(seg)))
                n = max(1, int(round((s1 - s0 - (gap if gap >= bar else 0.0)) / bar)))
                bars.append(n)
                out += list(s0 + (s1 - s0) * np.arange(1, n * bpb + 1) / (n * bpb))
            fixes.append({"start_s": round(float(a0), 2), "end_s": round(float(a1), 2),
                          "beats_before": int(j - k), "beats_after": int(sum(bars) * bpb),
                          "bar_lines": [round(float(x), 2) for x in lines], "bars": bars})
            k = j
        else:
            out.append(b[k + 1])
            k += 1
    return np.array(out), fixes


def fix_intro_beats(beats, onsets, downbeats=()):
    """Fix A0 (--short-beats): Beat This! often wobbles in the first seconds (beats on the off-beat, a few
    beats at double speed). The beats before the first stretch of INTRO_STABLE steady intervals are replaced
    by a beat length counted backwards, down to the first note. The beat length is the stretch's median,
    refined on the notes before the stretch (intro_beat_length). `onsets` are all instruments' note starts
    (keyboard, drums and --other), so an intro played by guitar alone is covered. Returns (beats, fix or None)."""
    b = np.asarray(beats, float)
    first_onset = float(min(onsets))
    iv = np.diff(b)
    for s in range(len(iv) - INTRO_STABLE):
        w = iv[s:s + INTRO_STABLE]
        m = float(np.median(w))
        if np.all(np.abs(w / m - 1) <= INTRO_TOL):
            break
    else:
        return b, None
    if s == 0 or first_onset > b[s] - 0.5 * m:     # no notes before the stable stretch: nothing to fix
        return b, None
    if INTRO_BARS_ON and len(downbeats) and s < INTRO_SPARSE * (b[s] - first_onset) / m:
        bars = intro_downbeat_bars(b[s], b[:s], downbeats, m, first_onset)
        if bars is not None:
            new, lens = bars
            return np.concatenate([new, b[s:]]), {"until_s": round(float(b[s]), 2), "beats_before": int(s),
                                                  "beats_after": int(len(new)), "intro_bars": lens}
    pulse = intro_pulse_beats(b[s], s, onsets, m, first_onset)
    if pulse is not None:
        new, L = pulse
        out = np.concatenate([new, b[s:]])
        return out, {"until_s": round(float(b[s]), 2), "beats_before": int(s), "beats_after": int(len(new)),
                     "beat_s": round(L, 4), "pulse_chords": True}
    m = intro_beat_length(b[s], onsets, m)
    k = np.arange(1, int(np.floor((b[s] - first_onset) / m + 0.5)) + 1)
    new = np.sort(b[s] - k * m)
    new = new[new > 0]
    out = np.concatenate([new, b[s:]])
    return out, {"until_s": round(float(b[s]), 2), "beats_before": int(s), "beats_after": int(len(new)),
                 "beat_s": round(m, 4)}


BURST_SLOW = 4        # slow intervals needed right before a burst
BURST_MAX = 4         # longest burst of fast intervals (even)


def fix_fast_bursts(beats):
    """Fix A5 (--tempo-gaps): inside a slow stretch (BURST_SLOW+ intervals of about the same length), Beat
    This! sometimes switches to double speed for 2 or 4 intervals and then back. Those fast intervals are
    merged in pairs, so the slow bar keeps its beats. Returns (beats, fixes)."""
    b = np.asarray(beats, float)
    fixes = []
    i = BURST_SLOW
    while i < len(b) - 2:
        iv = np.diff(b)
        slow = float(np.median(iv[i - BURST_SLOW:i]))
        if np.any(np.abs(iv[i - BURST_SLOW:i] / slow - 1) > 0.1):
            i += 1
            continue
        j = i
        while j < len(iv) and abs(iv[j] / (slow / 2) - 1) <= 0.2:
            j += 1
        n = j - i
        if 2 <= n <= BURST_MAX and n % 2 == 0 and j < len(iv) and abs(iv[j] / slow - 1) <= 0.1:
            keep = np.ones(len(b), bool)
            keep[i + 1:j:2] = False          # drop every other beat inside the burst
            fixes.append({"start_s": round(float(b[i]), 2), "end_s": round(float(b[j]), 2),
                          "beats_before": int(n), "beats_after": int(n // 2)})
            b = b[keep]
            i = i + n // 2 + 1
            continue
        i += 1
    return b, fixes


GAP_SIDE = 3          # steady fast intervals needed on each side of a gap
GAP_MAX = 6           # most double-length intervals filled in one stretch
GAP_BRIDGE = 2        # steady intervals allowed between two double-length ones in one stretch


DOUBLE_MIN = 8        # beat intervals in a row at about half the song's beat
DOUBLE_RATIO = (0.4, 0.62)


def fix_double_runs(beats, downbeats):
    """Fix A6 (--tempo-gaps): Beat This! sometimes counts a long stretch at double speed (SPYAIR 149-178 s:
    108 beats at 0.26 s in a song at 0.52 s; Let Her Go 208-229 s), so the score runs ~30 s longer than the
    song. In a run of DOUBLE_MIN+ intervals at DOUBLE_RATIO of the song-wide median every other beat is dropped
    (fix_fast_bursts only merges up to BURST_MAX). Which half stays is the one that puts more Beat This!
    downbeats outside the run on one bar phase (bar_consistency; inside, its downbeats are double-speed too). Returns (beats, fixes)."""
    import align                              # main() put --align-dir on sys.path
    b = np.asarray(beats, float)
    iv = np.diff(b)
    med = float(np.median(iv))
    fast = (iv >= DOUBLE_RATIO[0] * med) & (iv <= DOUBLE_RATIO[1] * med)
    runs, k = [], 0
    while k < len(iv):
        if not fast[k]:
            k += 1
            continue
        j = k
        while j + 1 < len(iv) and fast[j + 1]:
            j += 1
        if j - k + 1 >= DOUBLE_MIN:
            runs.append((k, j + 1))          # beats k..j+1 inside the run
        k = j + 1
    if not runs:
        return b, []
    keep = np.ones(len(b), bool)
    fixes = []
    for s0, e0 in runs:
        best = None
        for par in (0, 1):
            kk = keep.copy()
            inner = np.arange(s0 + 1, e0)       # the run's ends stay (they join the neighbours)
            kk[inner[(inner - s0 - 1) % 2 == par]] = False
            bb = b[kk]
            out_d = [d for d in downbeats if not b[s0] <= d <= b[e0]]
            sc = bar_consistency(bb, out_d, align.estimate_beats_per_bar(bb, np.asarray(downbeats, float)))
            if best is None or sc > best[0]:
                best = (sc, kk, par)
        keep = best[1]
        fixes.append({"start_s": round(float(b[s0]), 2), "end_s": round(float(b[e0]), 2),
                      "beats_before": int(e0 - s0), "beats_after": int(keep[s0:e0 + 1].sum() - 1)})
    return b[keep], fixes


def fix_missed_beats(beats):
    """Fix A6 (--tempo-gaps): Beat This! sometimes skips a beat (or a few) inside a steady stretch: 1 to
    GAP_MAX intervals about twice as long as the GAP_SIDE+ steady intervals on both sides. A beat is put in the
    middle of each. fill_half_tempo compares with the song-wide median beat, so it misses these when the
    song's tempo changes. Returns (beats, fixes)."""
    b = np.asarray(beats, float)
    iv = np.diff(b)
    add, fixes, i = [], [], GAP_SIDE
    while i < len(iv) - GAP_SIDE:
        left = iv[i - GAP_SIDE:i]
        m = float(np.median(left))
        if np.any(np.abs(left / m - 1) > 0.12) or abs(iv[i] / (2 * m) - 1) > 0.12:
            i += 1
            continue
        dbl = lambda k: abs(iv[k] / (2 * m) - 1) <= 0.12
        one = lambda k: abs(iv[k] / m - 1) <= 0.12
        j, k = i, i + 1
        while k < len(iv):                 # doubles, with at most GAP_BRIDGE steady intervals between them
            f = k
            while f < len(iv) and f - k < GAP_BRIDGE and one(f):
                f += 1
            if f < len(iv) and dbl(f):
                j, k = f, f + 1
            else:
                break
        doubles = [x for x in range(i, j + 1) if dbl(x)]
        right = iv[j + 1:j + 1 + GAP_SIDE]
        if len(doubles) <= GAP_MAX and len(right) == GAP_SIDE and np.all(np.abs(right / m - 1) <= 0.12):
            add += [(b[x] + b[x + 1]) / 2 for x in doubles]
            fixes.append({"start_s": round(float(b[i]), 2), "end_s": round(float(b[j + 1]), 2),
                          "beats_added": len(doubles)})
        i = j + 1
    return np.sort(np.concatenate([b, add])), fixes


BAR_TOL = 0.08        # a bar counts as regular when its length is within this share of its neighbours


def fix_bar_counts(beats, downbeats, bpb):
    """Fix A7 (--tempo-gaps): where Beat This! downbeats are evenly spaced and the bars on both sides hold
    bpb beats, a bar holding bpb - 1 or bpb + 1 beats gets bpb evenly spaced beats. Returns (beats, fixes)."""
    b = np.asarray(beats, float)
    D = np.asarray([d for d in downbeats if b[0] <= d <= b[-1]], float)
    fixes = []
    for i in range(2, len(D) - 3):
        a, e = D[i], D[i + 1]
        cnt = lambda x, y: int(np.sum((b >= x - 0.05) & (b < y - 0.05)))
        L = e - a
        side = [(D[i + k], D[i + k + 1]) for k in (-2, -1, 1, 2)]
        if not all(abs((y - x) / L - 1) <= BAR_TOL and cnt(x, y) == bpb for x, y in side):
            continue
        n = cnt(a, e)
        if n in (bpb - 1, bpb + 1):
            ka = int(np.argmin(np.abs(b - a)))
            ke = int(np.argmin(np.abs(b - e)))
            if abs(b[ka] - a) > 0.08 or abs(b[ke] - e) > 0.08:
                continue
            b = np.concatenate([b[:ka], np.linspace(b[ka], b[ke], bpb + 1), b[ke + 1:]])
            fixes.append({"start_s": round(float(a), 2), "beats_before": n, "beats_after": bpb})
    return b, fixes


SHORT_RATIO = 0.5    # an interval shorter than this share of the local median is too short
SHORT_SPAN = 17      # intervals in the local median


def fix_short_beats(beats):
    """Fix A2 (--short-beats): where Beat This! put extra beats (a stray beat a few frames after another, or a
    drum fill counted as beats), the too-short intervals and the normal interval on each side are re-spaced
    at the local beat length. Returns (beats, [{start_s, end_s, beats_before, beats_after}])."""
    b = np.asarray(beats, float)
    iv = np.diff(b)
    if len(iv) < SHORT_SPAN:
        return b, []
    h = SHORT_SPAN // 2
    med = np.array([np.median(iv[max(0, i - h):i + h + 1]) for i in range(len(iv))])
    short = iv < SHORT_RATIO * med
    out, fixes, i = [b[0]], [], 0
    while i < len(iv):
        if not short[i]:
            out.append(b[i + 1])
            i += 1
            continue
        j = i
        while j + 1 < len(iv) and short[j + 1]:
            j += 1
        a, e = max(i - 1, 0), min(j + 1, len(iv) - 1)          # one normal interval on each side
        if fixes and b[a] < fixes[-1]["_end"] - 1e-9:
            a = int(np.searchsorted(b, fixes[-1]["_end"] - 1e-9))
        ref = np.concatenate([iv[max(0, a - 4):a], iv[e + 1:e + 5]])
        period = float(np.median(ref)) if len(ref) else float(np.median(iv))
        n = max(1, int(round((b[e + 1] - b[a]) / period)))
        if n == e + 1 - a:                                        # count unchanged: leave as is
            out.extend(b[a + 1:e + 2]) if abs(out[-1] - b[a]) < 1e-9 else None
            i = e + 1
            continue
        if out and abs(out[-1] - b[a]) > 1e-9:                   # b[a] already appended
            out = out[:-1]
        while out and out[-1] > b[a] + 1e-9:
            out.pop()
        if not out or abs(out[-1] - b[a]) > 1e-9:
            out.append(b[a])
        new = np.linspace(b[a], b[e + 1], n + 1)[1:]
        out.extend(new)
        fixes.append({"start_s": round(float(b[a]), 2), "end_s": round(float(b[e + 1]), 2),
                      "beats_before": int(e + 1 - a), "beats_after": n, "_end": float(b[e + 1])})
        i = e + 1
    return np.asarray(out), fixes


PULSE_MIN = 12       # evenly spaced onsets in a row
PULSE_TOL = 0.12     # spacing tolerance (share of the spacing)
PULSE_FIT = 0.08     # k x spacing must be this close (share) to the beat length before the run


def fix_pulse_beats(beats, onsets):
    """Fix A3 (--short-beats): where the keyboard (or the drums) keeps an even pulse (PULSE_MIN+ onsets) whose 2, 3 or 4
    notes make one beat of the tempo just before it, but Beat This! changes its beat inside the pulse (e.g.
    an 8th-triplet fill that runs on before a tempo change), the beats inside the pulse are re-placed every
    k notes from the beat where the pulse started. Returns (beats, fixes)."""
    b = np.asarray(beats, float)
    on = np.unique(np.round(np.asarray(onsets, float), 3))
    fixes, i = [], 0
    while i < len(on) - 1:
        d = on[i + 1] - on[i]
        j = i + 1
        while j + 1 < len(on) and abs((on[j + 1] - on[j]) - d) <= PULSE_TOL * d:
            j += 1
        if j - i + 1 < PULSE_MIN or d < 0.05:
            i += 1
            continue
        t0, t1 = on[i], on[j]
        run = on[i:j + 1]
        sp = (t1 - t0) / (j - i)
        k0 = int(np.argmin(np.abs(b - t0)))
        before = np.median(np.diff(b[max(0, k0 - 4):k0 + 1])) if k0 >= 2 else None
        ks = [k for k in (3,) if before and abs(k * sp / before - 1) <= PULSE_FIT]   # triplet pulses only
        # anchor: the first beat inside the run that sits on one of its notes
        anchor = None
        for kb in np.flatnonzero((b >= t0 - 0.3 * sp) & (b <= t1)):
            r = int(np.argmin(np.abs(run - b[kb])))
            if abs(run[r] - b[kb]) <= 0.3 * sp:
                anchor = (int(kb), r)
                break
        if not ks or anchor is None:
            i = j
            continue
        k, (kb, r) = ks[0], anchor
        cand = run[r + k::k]                                      # every k-th note of the pulse is a beat
        per = k * sp
        inside = b[(b > b[kb] + 1e-9) & (b < cand[-1] + 0.5 * per)] if len(cand) else []
        if len(cand) and len(inside) > len(cand):                 # only where Beat This! put extra beats
            rest = b[b >= cand[-1] + 0.5 * per]
            b = np.concatenate([b[b <= b[kb] + 1e-9], cand, rest])
            fixes.append({"start_s": round(float(b[kb]), 2), "end_s": round(float(cand[-1]), 2),
                          "notes_per_beat": k, "beats_before": int(len(inside)), "beats_after": int(len(cand))})
        i = j
    return b, fixes


HOLD_MAX_BARS = 2.5   # crash-to-crash span checked (bars)
HOLD_PERIOD = 0.25    # re-spaced beats must stay this close (share) to the beat length on one side


def fix_held_bars(beats, crashes, key_onsets, bpb):
    """Fix A4 (--short-beats): between two crash hits with no keyboard onset in between (a held chord or a
    break), Beat This! has no notes to count and can put one beat too many or too few. When the beat count
    there is one off a whole number of bars, the span is re-spaced to that number of bars, provided the new
    beat length is close to the beat length just before or just after. Returns (beats, fixes)."""
    b = np.asarray(beats, float)
    cr = np.unique(np.round(np.asarray(crashes, float), 2))
    on = np.asarray(sorted(key_onsets), float)
    fixes = []
    for c1, c2 in zip(cr[:-1], cr[1:]):
        k1, k2 = int(np.argmin(np.abs(b - c1))), int(np.argmin(np.abs(b - c2)))
        n = k2 - k1
        if n <= 1 or k1 < 4 or k2 + 4 >= len(b) or abs(b[k1] - c1) > 0.1 or abs(b[k2] - c2) > 0.1:
            continue
        per_before, per_after = np.median(np.diff(b[k1 - 4:k1 + 1])), np.median(np.diff(b[k2:k2 + 5]))
        if c2 - c1 > HOLD_MAX_BARS * bpb * max(per_before, per_after) or n % bpb == 0:
            continue
        if np.any((on > b[k1] + 0.1) & (on < b[k2] - 0.1)):
            continue
        for m in (n - 1, n + 1):
            if m % bpb or m <= 0:
                continue
            per = (b[k2] - b[k1]) / m
            if min(abs(per / per_before - 1), abs(per / per_after - 1)) <= HOLD_PERIOD:
                b = np.concatenate([b[:k1], np.linspace(b[k1], b[k2], m + 1), b[k2 + 1:]])
                fixes.append({"start_s": round(float(c1), 2), "end_s": round(float(c2), 2),
                              "beats_before": int(n), "beats_after": int(m)})
                break
    return b, fixes


def downbeat_agreement(beats, downbeats, bpb, offset):
    """Share of Beat This! downbeats that land on beat 1 of a written bar."""
    idx = np.arange(len(beats))
    D = np.asarray(downbeats, float)
    D = D[(D > beats[0]) & (D < beats[-1])]
    if len(D) == 0:
        return float("nan"), []
    raw = np.array([int(round(np.interp(x, beats, idx))) for x in D])
    return float(np.mean((raw + offset) % bpb == 0)), raw


def majority_offset(beats, downbeats, bpb):
    """Fix B: bar phase that puts the most Beat This! downbeats on beat 1 (instead of the first one only)."""
    _, raw = downbeat_agreement(beats, downbeats, bpb, 0)
    if len(raw) == 0:
        return 0
    return max(range(bpb), key=lambda o: np.mean((raw + o) % bpb == 0))


HARM_RATIO = 1.5   # majority phase must have this much more chord change on its beat 1 to override


def harmonic_change(midi, beats, bpb):
    """Share of keyboard chord change (cosine distance between pitch-class content of consecutive beats)
    entering each beat residue k % bpb (k = beat index). Chords change most on beat 1."""
    idx = np.arange(len(beats))
    n = len(beats)
    C = np.zeros((n, 12))
    for inst in midi.instruments:
        if inst.is_drum:
            continue
        for note in inst.notes:
            a, e = np.interp(note.start, beats, idx), np.interp(note.end, beats, idx)
            for k in range(int(np.floor(a)), int(np.ceil(e))):
                if 0 <= k < n:
                    w = min(e, k + 1) - max(a, k)
                    if w > 0:
                        C[k, note.pitch % 12] += w
    nrm = np.linalg.norm(C, axis=1) + 1e-9
    Cn = C / nrm[:, None]
    d = 1 - np.sum(Cn[1:] * Cn[:-1], axis=1)
    active = (nrm[1:] > 0.5) & (nrm[:-1] > 0.5)
    sc = np.zeros(bpb)
    for k in range(1, n):
        if active[k - 1]:
            sc[k % bpb] += d[k - 1]
    return sc / sc.sum() if sc.sum() else sc


def choose_bar_phase(midi, beats, sub, downbeats, bpb, drum_offset):
    """Fix B (conditional): keep align.py's phase (first downbeat + drum backbeat rule) unless the phase that
    puts the most Beat This! downbeats on beat 1 differs AND keyboard chords change clearly more on that
    phase's beat 1 (HARM_RATIO). Beat This! can put downbeats half a bar late for a whole song, and
    kick 1+3 / snare 2+4 cannot tell half-bar shifts apart, so the downbeat majority alone is not enough."""
    maj = majority_offset(beats, downbeats, bpb)
    info = {"drum_rule_phase": int(drum_offset), "majority_phase": int(maj)}
    if maj == drum_offset or sub != 4:
        return int(drum_offset), info
    h = harmonic_change(midi, beats, bpb)
    score = lambda o: float(h[(-o) % bpb])
    info["chord_change_on_beat1"] = {"drum_rule": round(score(drum_offset), 3), "majority": round(score(maj), 3)}
    use = score(maj) >= HARM_RATIO * score(drum_offset)
    return (int(maj) if use else int(drum_offset)), info


CRASHES = (49, 52, 55, 57)   # GM crash 1, china, splash, crash 2
CRASH_MIN = 8                # crashes needed before they decide the bar phase
CRASH_RATIO = 2.0            # one phase needs this many times the other's crashes on beat 1


def crash_positions(midi, beats):
    """Beat index (rounded, before the bar phase is added) of each crash cymbal hit."""
    idx = np.arange(len(beats))
    return [int(round(np.interp(n.start, beats, idx))) for inst in midi.instruments if inst.is_drum
            for n in inst.notes if n.pitch in CRASHES and beats[0] < n.start < beats[-1]]


def choose_bar_phase_crash(midi, beats, sub, downbeats, bpb, drum_offset):
    """--crash-phase: like choose_bar_phase, but crash cymbals (usually on beat 1) decide first.
    When the drum-rule phase and the downbeat-majority phase differ and there are CRASH_MIN+ crashes, the
    phase with CRASH_RATIO times the other's crashes on beat 1 wins. Otherwise the chord-change rule decides."""
    phase, info = choose_bar_phase(midi, beats, sub, downbeats, bpb, drum_offset)
    maj = info["majority_phase"]
    if maj == drum_offset:
        return phase, info
    cr = crash_positions(midi, beats)
    on1 = lambda o: sum((k + o) % bpb == 0 for k in cr)
    info["crash_on_beat1"] = {"crashes": len(cr), "drum_rule": on1(drum_offset), "majority": on1(maj)}
    if len(cr) >= CRASH_MIN:
        if on1(maj) >= CRASH_RATIO * max(on1(drum_offset), 1):
            return int(maj), {**info, "decided_by": "crash"}
        if on1(drum_offset) >= CRASH_RATIO * max(on1(maj), 1):
            return int(drum_offset), {**info, "decided_by": "crash"}
    return phase, {**info, "decided_by": "chord_change"}


# --tempo-map
TEMPO_TOL = 0.125    # beats; a tempo section is extended while every beat in it sounds this close to its
                     # Beat This! time (an eighth of a beat = a 32nd note)
TEMPO_MIN_BARS = 2   # shortest tempo section
TEMPO_MERGE = 0.04   # neighbouring sections whose tempos differ by at most 4% are one tempo (Beat This! jitter)
TEMPO_KEEP_BARS = 4  # a section shorter than this is folded into the neighbour with the closer tempo (fermata,
                     # ritardando into a new tempo)


def tempo_sections(beats, bpb, beat_offset):
    """Split the beats into sections of constant tempo, cut only at bar lines. A section starting at bar
    line a is extended to the furthest bar line b where a straight line from beat a to beat b keeps every
    beat in between within TEMPO_TOL beats of its Beat This! time. Each section's bpm is its exact average,
    so section ends sound on time. Returns [(first beat, last beat, bpm)]."""
    beats = np.asarray(beats, float)
    n = len(beats) - 1
    lines = [i for i in range(n + 1) if (i + beat_offset) % bpb == 0]
    lines = sorted(set([0] + lines + [n]))
    out, k = [], 0
    while k < len(lines) - 1:
        a, best = lines[k], None
        for m in range(k + 1, len(lines)):
            b = lines[m]
            i = np.arange(a, b + 1)
            line = beats[a] + (beats[b] - beats[a]) * (i - a) / (b - a)
            spb = (beats[b] - beats[a]) / (b - a)
            fits = np.max(np.abs(beats[i] - line)) <= TEMPO_TOL * spb
            if fits or b - a <= TEMPO_MIN_BARS * bpb:
                best = m
            elif b - a > 4 * TEMPO_MIN_BARS * bpb and not fits:
                break
        out.append((a, lines[best], 60.0 * (lines[best] - a) / (beats[lines[best]] - beats[a])))
        k = best
    return out


def _rewrite_meta(path_in, path_out, kind, events):
    """Replace every `kind` meta message of the MIDI file with `events` [(tick, mido.MetaMessage)]."""
    mf = mido.MidiFile(path_in)
    t0 = mf.tracks[0]
    absolute, t = [], 0
    for msg in t0:
        t += msg.time
        if msg.type != kind and msg.type != "end_of_track":
            absolute.append((t, msg))
    end = max([t] + [tick for tick, _ in events])
    absolute += events
    absolute.sort(key=lambda x: x[0])
    new, last = mido.MidiTrack(), 0
    for tick, msg in absolute:
        new.append(msg.copy(time=int(tick) - last))
        last = int(tick)
    new.append(mido.MetaMessage("end_of_track", time=int(end) - last))
    mf.tracks[0] = new
    mf.save(path_out)


def group_tempo_sections(secs, beats, bpb):
    """Group tempo_sections into the song's real tempo changes: merge neighbours within TEMPO_MERGE, fold
    sections shorter than TEMPO_KEEP_BARS bars into the neighbour with the closer tempo, recompute each
    section's average, round it to a whole bpm. Black Parade: 23 sections -> 150, 194, 175, 190
    (score: 150, 192, 173, 192). Returns [(first beat, last beat, bpm)]."""
    b = np.asarray(beats, float)
    avg = lambda x, y: 60.0 * (y - x) / (b[y] - b[x])
    S = [[x, y, z] for x, y, z in secs]
    changed = True
    while changed and len(S) > 1:
        changed = False
        for i in range(len(S) - 1):
            if abs(S[i][2] / S[i + 1][2] - 1) <= TEMPO_MERGE:
                S[i] = [S[i][0], S[i + 1][1], avg(S[i][0], S[i + 1][1])]
                del S[i + 1]
                changed = True
                break
        if changed:
            continue
        for i, sec in enumerate(S):
            if sec[1] - sec[0] < TEMPO_KEEP_BARS * bpb:
                if i == 0:
                    j = 1
                elif i == len(S) - 1:
                    j = i - 1
                else:
                    j = i - 1 if abs(S[i - 1][2] - sec[2]) <= abs(S[i + 1][2] - sec[2]) else i + 1
                lo, hi = min(i, j), max(i, j)
                S[lo] = [S[lo][0], S[hi][1], avg(S[lo][0], S[hi][1])]
                del S[hi]
                changed = True
                break
    return [(x, y, float(round(z))) for x, y, z in S]


def drop_lead(path_in, path_out, ticks):
    """Remove the first `ticks` (empty pickup beats) from every track; events there move to tick 0."""
    mf = mido.MidiFile(path_in)
    for tr in mf.tracks:
        absolute, t = [], 0
        for msg in tr:
            t += msg.time
            absolute.append((max(0, t - ticks), msg))
        last = 0
        for n, (tick, msg) in enumerate(absolute):
            tr[n] = msg.copy(time=tick - last)
            last = tick
    mf.save(path_out)


def link_intro_bars(beats, downbeats, intro_bars, phase, bpb):
    """The intro bars (intro_downbeat_bars) can sit on another bar phase than the body: 흰수염고래 holds a
    fermata at bar 9, and from there the song's bar lines are two beats later. After the intro bars, 4/4 bars
    go on while Beat This! downbeats stay on them; the bar after the last such downbeat gets the length that
    reaches the body's next bar line (2..bpb+1 beats; at the fermata). Returns the bar lengths up to the
    body, or None."""
    b = np.asarray(beats, float)
    S = int(sum(intro_bars))
    on = []
    for d in downbeats:
        i = int(np.argmin(np.abs(b - d)))
        if abs(b[i] - d) <= INTRO_BAR_TOL and i >= S:
            on.append(i)
    J = S
    for i in on:                       # Beat This! downbeats on the intro's 4/4 grid, until the first one off it
        if (i - S) % bpb:
            break
        J = i
    K = J + 2
    while (K + phase) % bpb:
        K += 1
    bars = list(intro_bars) + [bpb] * ((J - S) // bpb)
    if K - J != bpb:
        bars.append(K - J)
    return bars


def apply_intro_bars(path_in, path_out, bars, beat_offset, bpb):
    """Write the intro bars found by intro_downbeat_bars as their own meters (e.g. three 3/4 bars, then 4/4).
    The empty pickup beats before the first note go away so the score starts on the first intro bar.
    Only when the intro bars end on a bar line of the aligned score. Returns info or None."""
    if not bars or (sum(bars) + beat_offset) % bpb:
        return None
    res = mido.MidiFile(path_in).ticks_per_beat
    tmp = str(path_out) + ".lead.mid"
    drop_lead(path_in, tmp, beat_offset * res)
    ts = lambda tick, n: (int(tick), mido.MetaMessage("time_signature", numerator=n, denominator=4))
    events, t, prev = [], 0, None
    for k in bars:
        if k != prev:
            events.append(ts(t * res, k))
            prev = k
        t += k
    if prev != bpb:
        events.append(ts(t * res, bpb))
    _rewrite_meta(tmp, path_out, "time_signature", events)
    Path(tmp).unlink()
    return {"bars": [int(k) for k in bars], "dropped_pickup_beats": int(beat_offset)}


def add_tempo_map(path_in, path_out, beats, beat_offset, bpb, compound):
    """Tempo events from the Beat This! beat spacing. Notes keep their ticks, so the score does not change;
    only playback follows the song's tempo."""
    q = 1.5 if compound else 1.0                     # quarters per beat
    res = mido.MidiFile(path_in).ticks_per_beat
    raw = tempo_sections(beats, bpb, beat_offset)
    secs = group_tempo_sections(raw, beats, bpb)
    events = []
    for a, _, bpm in secs:
        tick = 0 if not events else round((a + beat_offset) * q * res)
        events.append((tick, mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(bpm * q))))
    _rewrite_meta(path_in, path_out, "set_tempo", events)
    # beat timing error (written beat played vs Beat This! beat), first beat lined up
    b = np.asarray(beats, float)
    out = pretty_midi.PrettyMIDI(path_out)
    flat = 60.0 / (60.0 * (len(b) - 1) / (b[-1] - b[0]))
    played = np.array([out.tick_to_time(round((i + beat_offset) * q * res)) for i in range(len(b))])
    err_after = (played - played[0]) - (b - b[0])
    err_before = np.arange(len(b)) * float(np.median(np.diff(b))) - (b - b[0])
    return {"raw_sections": len(raw), "sections": [{"from_beat": int(x), "to_beat": int(y), "start_s": round(float(b[x]), 2),
                          "bpm": round(float(z), 2)} for x, y, z in secs],
            "beat_error_s_before": {"median": round(float(np.median(np.abs(err_before))), 3),
                                    "max": round(float(np.max(np.abs(err_before))), 3)},
            "beat_error_s_after": {"median": round(float(np.median(np.abs(err_after))), 3),
                                   "max": round(float(np.max(np.abs(err_after))), 3)}}


# --bar-shifts
SHIFT_MIN_BARS = 8   # Beat This! downbeats on one new in-bar position for this many bars in a row
SHIFT_OUTLIERS = 2   # downbeats in such a run that may sit elsewhere
SHIFT_CRASHES = 3    # crashes in the new section, and CRASH_RATIO times more on the new beat 1 than the old


def downbeat_sections(beats, downbeats, bpb, phase):
    """Runs of SHIFT_MIN_BARS+ Beat This! downbeats on the same written in-bar position.
    Returns [(first downbeat index, last, written beat of first, position)]."""
    idx = np.arange(len(beats))
    D = [x for x in downbeats if beats[0] < x < beats[-1]]
    pos = [int(round(np.interp(x, beats, idx))) + phase for x in D]
    res = [p % bpb for p in pos]
    runs, i = [], 0
    while i < len(res):
        j, bad = i, 0
        while j + 1 < len(res) and (res[j + 1] == res[i] or
                                    (j + 2 < len(res) and res[j + 2] == res[i] and bad < SHIFT_OUTLIERS)):
            bad += res[j + 1] != res[i]
            j += 1
        if j - i + 1 >= SHIFT_MIN_BARS:
            runs.append((i, j, pos[i], res[i], D[i]))
        i = j + 1
    return runs, pos


def find_bar_shifts(midi, beats, downbeats, bpb, phase):
    """Points where the bar phase changes inside the song: a downbeat section on a new position, confirmed
    by crash cymbals in that section. Returns accepted and rejected candidates."""
    runs, pos = downbeat_sections(beats, downbeats, bpb, phase)
    cr = [k + phase for k in crash_positions(midi, beats)]
    cur, accepted, rejected = 0, [], []
    for n, (i, j, p0, r, t) in enumerate(runs):
        if r == cur:
            continue
        hi = runs[n + 1][2] if n + 1 < len(runs) else 10 ** 9
        c = Counter(k % bpb for k in cr if p0 <= k < hi)
        item = {"time_s": round(float(t), 2), "written_beat": int(p0), "from": int(cur), "to": int(r),
                "downbeats": int(j - i + 1), "crash_on_new_beat1": c[r], "crash_on_old_beat1": c[cur]}
        if c[r] >= SHIFT_CRASHES and c[r] >= CRASH_RATIO * max(c[cur], 1):
            accepted.append(item)
            cur = r
        else:
            rejected.append(item)
    return accepted, rejected


def add_bar_shifts(path_in, path_out, shifts, bpb):
    """At each shift one bar gets a different length (2..bpb+1 beats), so the next bar line falls on the new
    downbeat. Notes keep their ticks; only bar lines move."""
    res = mido.MidiFile(path_in).ticks_per_beat
    ts = lambda tick, n: (round(tick), mido.MetaMessage("time_signature", numerator=n, denominator=4))
    events, bars, prev = [ts(0, bpb)], [], 0
    for s in shifts:
        p0 = s["written_beat"]
        length = (s["to"] - s["from"]) % bpb
        if length < 2:
            length += bpb
        start = p0 - length
        if start < prev:     # too close to the last shift: skip
            continue
        events += [ts(start * res, length), ts(p0 * res, bpb)]
        bars.append({"time_s": s["time_s"], "bar_beats": int(length), "written_beat": int(start)})
        prev = p0
    _rewrite_meta(path_in, path_out, "time_signature", events)
    return bars


# --late-fix
LATE_DRUMS = (35, 36, 38, 40)   # kick and snare
LATE_MIN, LATE_MAX = 0.07, 0.2  # seconds; lags drum_sync (<= 0.1 s, pairs within 0.11 s) does not cover
LATE_WINDOW = 4.0               # seconds around a note
LATE_EVENTS = 3                 # chord changes needed in the window
LATE_AGREE = 0.8                # share of those that must be late by more than LATE_MIN / 2
LATE_ON_BEAT = 0.15             # beats; the drum hit must be this close to a beat


def fix_late_changes(midi, beats):
    """Keyboard sections transcribed late (slow-attack pads): where the keyboard's chord changes (new lowest
    note) come 0.07-0.2 s after an on-beat kick/snare again and again, shift the keyboard notes there back by
    the median lag. Chord changes are rarely played late on purpose, so a run of late changes points at the
    transcription. Returns stats."""
    idx = np.arange(len(beats))
    drums = np.array(sorted(n.start for i in midi.instruments if i.is_drum for n in i.notes
                            if n.pitch in LATE_DRUMS and beats[0] <= n.start <= beats[-1]))
    if len(drums) == 0:
        return {"shifted_notes": 0}
    on_beat = np.abs(np.interp(drums, beats, idx) - np.round(np.interp(drums, beats, idx))) <= LATE_ON_BEAT
    drums = drums[on_beat]
    events = []                      # (onset, lag)
    prev_low = None
    for t, low in chords_low(midi):
        if prev_low is not None and low != prev_low and low < 60 and len(drums):
            k = np.searchsorted(drums, t + 0.05)
            if k > 0:
                lag = t - drums[k - 1]
                if -0.05 < lag < 0.25:
                    events.append((t, lag))
        prev_low = low
    ev = np.array(events) if events else np.zeros((0, 2))
    notes = [n for i in midi.instruments if not i.is_drum for n in i.notes]
    shifts = np.zeros(len(notes))
    for k, n in enumerate(notes):
        near = ev[np.abs(ev[:, 0] - n.start) <= LATE_WINDOW / 2] if len(ev) else ev
        if len(near) >= LATE_EVENTS:
            m = float(np.median(near[:, 1]))
            if LATE_MIN <= m <= LATE_MAX and np.mean(near[:, 1] > LATE_MIN / 2) >= LATE_AGREE:
                shifts[k] = m
    for n, s in zip(notes, shifts):
        if s:
            n.start -= s
            n.end -= s
    moved = shifts > 0
    return {"shifted_notes": int(moved.sum()),
            "sections_s": _spans([n.start + s for n, s in zip(notes, shifts) if s]),
            "median_shift_s": round(float(np.median(shifts[moved])), 3) if moved.any() else 0.0}


def chords_low(midi):
    """(onset, lowest pitch) of each keyboard chord, onsets within CHORD_GAP merged."""
    ns = sorted(((n.start, n.pitch) for i in midi.instruments if not i.is_drum for n in i.notes))
    out = []
    for t, p in ns:
        if out and t - out[-1][0] <= CHORD_GAP:
            out[-1][1] = min(out[-1][1], p)
        else:
            out.append([t, p])
    return [(t, p) for t, p in out]


def _spans(times, gap=2.0):
    times = sorted(times)
    out = []
    for t in times:
        if out and t - out[-1][1] <= gap:
            out[-1][1] = t
        else:
            out.append([t, t])
    return [[round(a, 1), round(b, 1)] for a, b in out]


TRIPLET_SLOT = 0.07   # beats; a note this close to 1/3 or 2/3 of a beat fills that triplet slot
TRIPLET_LATE = 0.12   # beats; a note this close to the beat is the beat's first note


def strict_triplet_beats(positions):
    """--triplets: a beat uses the 8th-triplet grid only when keyboard notes fill BOTH triplet slots (1/3 and 2/3
    of the beat). align.py's own rule also takes beats with one late note (a dotted 8th + 16th lands near 2/3)
    and counts drum notes (a drum fill in triplets, hi-hat 16ths)."""
    by_beat = {}
    for p in positions:
        k = int(np.floor(p + 1 / 24))
        by_beat.setdefault(k, []).append(p - k)
    out = set()
    for k, fr in by_beat.items():
        fr = np.array(fr)
        first = fr[np.abs(fr) <= TRIPLET_LATE]
        if len(first):                    # the whole beat played a little late or early: measure from its first note
            fr = fr - float(np.median(first))
        if np.any(np.abs(fr - 1 / 3) <= TRIPLET_SLOT) and np.any(np.abs(fr - 2 / 3) <= TRIPLET_SLOT):
            off = fr[(np.abs(fr) > 1 / 24) & (np.abs(1 - fr) > 1 / 24)]
            e16 = np.mean(np.abs(off * 4 - np.round(off * 4))) / 4
            e3 = np.mean(np.abs(off * 3 - np.round(off * 3))) / 3
            if e3 < e16:                  # both slots filled already rules out a dotted 8th + 16th
                out.add(k)
    return out


def keep_runs_together(before, after, beats):
    """--keep-runs: drum_sync moves each note by the drum lag around it and then keeps the move only where it
    helps the grid, so inside an even run of 16ths it can move every other note (the ones next to an 8th-note
    hi-hat) and leave the rest; two notes then land in one cell. It can also split one chord played on two
    keyboard tracks. All notes of a chord found in `before` get the chord's median move, and all notes of an
    even run of chords get the run's median move. Changes `after` in place. Returns stats."""
    idx = np.arange(len(beats))
    kb = [(i, k) for i, inst in enumerate(before.instruments) if not inst.is_drum for k in range(len(inst.notes))]
    if not kb:
        return {"runs": 0, "notes": 0}
    ch = chords_of(before)
    key = {}
    for c_i, c in enumerate(ch):
        for n in c:
            key[id(n)] = c_i
    t = np.array([np.median([n.start for n in c]) for c in ch])
    p = np.interp(t, beats, idx) * 4
    delta = {}
    for i, k in kb:
        delta[(i, k)] = after.instruments[i].notes[k].start - before.instruments[i].notes[k].start
    by_chord = {}
    for i, k in kb:
        by_chord.setdefault(key[id(before.instruments[i].notes[k])], []).append((i, k))
    runs = notes = chords_kept = 0
    for c_i, members in by_chord.items():      # notes struck together stay together
        d = [delta[ik] for ik in members]
        if len(members) > 1 and np.ptp(d) >= 0.005:
            m = float(np.median(d))
            for i, k in members:
                nb, na = before.instruments[i].notes[k], after.instruments[i].notes[k]
                na.start, na.end = nb.start + m, nb.end + m
                delta[(i, k)] = m
            chords_kept += 1
    for a, e, v in find_runs(p, [1, 2, 4]):
        members = [ik for c_i in range(a, e + 1) for ik in by_chord.get(c_i, [])]
        d = [delta[ik] for ik in members]
        if np.ptp(d) < 0.005:
            continue
        m = float(np.median(d))
        for i, k in members:
            nb, na = before.instruments[i].notes[k], after.instruments[i].notes[k]
            na.start, na.end = nb.start + m, nb.end + m
        runs += 1
        notes += len(members)
    return {"runs": runs, "notes": notes, "chords": chords_kept}


LATE_RUN_MIN = 5      # chords in an 8th-spaced run
LATE_BASS = 48        # MIDI pitch; a note below C3 is a bass note


def fix_late_runs(path_in, path_out):
    """--late-runs (after alignment, 16th grid songs): an 8th-spaced keyboard run whose chord changes (bass
    notes below C3) sit one 8th (or one 16th) after the beat again and again - at least twice, at least twice as
    often as on the beat, and at least once right after an on-beat kick/snare - was transcribed late. The run
    moves back by that amount. If its first chord then runs into the notes of the beat before, its first three
    chords become that beat's 8th triplet and the rest move back. Returns stats."""
    pm = pretty_midi.PrettyMIDI(path_in)
    res = pm.resolution
    tick = lambda t: pm.time_to_tick(t)
    keys = [n for i in pm.instruments if not i.is_drum for n in i.notes]
    drum_beats = {tick(n.start) for i in pm.instruments if i.is_drum for n in i.notes
                  if n.pitch in LATE_DRUMS and tick(n.start) % res == 0}
    chords = {}
    for n in keys:
        chords.setdefault(tick(n.start), []).append(n)
    on = sorted(chords)
    low = {t: min(n.pitch for n in chords[t]) for t in on}
    half, moved, fixes = res // 2, 0, []
    i = 0
    while i < len(on) - 1:
        j = i
        while j + 1 < len(on) and on[j + 1] - on[j] == half:
            j += 1
        if j - i + 1 < LATE_RUN_MIN:
            i = j + 1
            continue
        run = on[i:j + 1]
        changes = [t for t in run if low[t] < LATE_BASS]      # bass notes start a chord change
        for d in (half, res // 4):
            late = [t for t in changes if (t - d) % res == 0 and t % res != 0]
            ontime = [t for t in changes if t % res == 0]
            on_drum = [t for t in ontime if t in drum_beats]    # a bass note played with the drums on the beat
            if len(late) >= 2 and len(late) >= 2 * len(ontime) and any(t - d in drum_beats for t in late) \
                    and not on_drum:
                p0 = run[0]
                before = [t for t in on if p0 - d <= t < p0]
                squeeze = bool(before)
                if squeeze and not (d == half and p0 % res == 0):
                    break                      # cannot place the head; leave the run alone
                for k, t in enumerate(run):
                    if squeeze and k < 3:
                        new, length = p0 + k * res // 3, res // 3
                    else:
                        new, length = t - d, None
                    for n in chords[t]:
                        dur = n.end - n.start
                        n.start = pm.tick_to_time(new)
                        n.end = pm.tick_to_time(new + length) if length else n.start + dur
                    moved += len(chords[t])
                fixes.append({"start_s": round(pm.tick_to_time(p0), 2), "end_s": round(pm.tick_to_time(run[-1]), 2),
                              "moved_back_beats": d / res, "triplet_head": squeeze, "chords": len(run)})
                break
        i = j + 1
    # chords that all sit on 16th off-beats (x.25 / x.75), at most a beat apart, with bass notes one 16th
    # after the beat: move back a 16th
    on = sorted({tick(n.start) for n in keys})
    chords = {}
    for n in keys:
        chords.setdefault(tick(n.start), []).append(n)
    q = res // 4
    i = 0
    while i < len(on):
        if on[i] % half != q:
            i += 1
            continue
        j = i
        while j + 1 < len(on) and on[j + 1] % half == q and on[j + 1] - on[j] <= res:
            j += 1
        run = on[i:j + 1]
        bass = [t for t in run if min(n.pitch for n in chords[t]) < LATE_BASS]
        free = not any(run[0] - q <= t < run[0] for t in on)
        if len(run) >= 3 and len(bass) >= 2 and free and any(t - q in drum_beats for t in bass if t % res == q):
            for t in run:
                for n in chords[t]:
                    dur = n.end - n.start
                    n.start = pm.tick_to_time(t - q)
                    n.end = n.start + dur
                moved += len(chords[t])
            fixes.append({"start_s": round(pm.tick_to_time(run[0]), 2), "end_s": round(pm.tick_to_time(run[-1]), 2),
                          "moved_back_beats": 0.25, "triplet_head": False, "chords": len(run)})
        i = j + 1
    pm.write(path_out)
    return {"runs": fixes, "notes": moved}


BASS_TOL = 0.9       # 16th cells; a bass chord this close to an on-beat kick/snare moves onto it


def anchor_bass(midi, beats, phase, bpb):
    """--bass-anchor: a keyboard chord with a bass note (below C3) that starts within BASS_TOL 16th cells of a
    kick/snare hit on beat 1 of a bar is moved (all its notes) onto that hit. drum_sync only pairs notes within 0.11 s
    and keeps a move only where the grid improves, so bass notes a 16th off the kick stay off. In place."""
    idx = np.arange(len(beats))
    hits = np.array(sorted(n.start for i in midi.instruments if i.is_drum for n in i.notes
                           if n.pitch in LATE_DRUMS and beats[0] <= n.start <= beats[-1]))
    if len(hits) == 0:
        return {"chords": 0}
    pos = np.interp(hits, beats, idx)
    on_one = (np.abs(pos - np.round(pos)) <= 0.1) & ((np.round(pos).astype(int) + phase) % bpb == 0)
    hits = hits[on_one]                  # only kicks/snares on beat 1 of a bar
    moved = 0
    for c in chords_of(midi):
        if min(n.pitch for n in c) >= LATE_BASS:
            continue
        t = float(np.median([n.start for n in c]))
        h = hits[np.argmin(np.abs(hits - t))] if len(hits) else None
        k = int(np.clip(np.searchsorted(beats, t), 1, len(beats) - 1))
        cell = (beats[k] - beats[k - 1]) / 4
        if h is not None and 0.02 < abs(h - t) <= BASS_TOL * cell:
            for n in c:
                n.start += h - t
                n.end += h - t
            moved += 1
    return {"chords": moved}


CHECK_SLACK = 0.0   # a beat fix may not lower bar_consistency at all


def bar_consistency(beats, downbeats, bpb):
    """Share of Beat This! downbeats on beat 1 of a bar for the best single bar phase of the whole song. The
    score is written in one meter from start to end, so a beat too many or too few anywhere moves every later
    bar line and lowers this."""
    b = np.unique(np.asarray(beats, float))
    D = [d for d in downbeats if b[0] < d < b[-1]]
    if not D:
        return 1.0
    r = np.array([int(round(np.interp(d, b, np.arange(len(b))))) % bpb for d in D])
    return float(np.bincount(r, minlength=bpb).max() / len(r))


WARP_TOL = 2.5      # 16th cells; bass this far from a beat-1 kick/snare still anchors there
WARP_MAX_BARS = 2   # anchors further apart than this are not joined


def warp_to_bass(midi, beats, phase, bpb):
    """--bass-warp: keyboard time is stretched bar by bar so that the bass note nearest each kick/snare on
    beat 1 of a bar (within WARP_TOL 16th cells) lands on that hit, and the notes between two such anchors
    keep their relative places (linear in between). Fixes keyboard parts that drift against the drums. In
    place. Returns stats."""
    idx = np.arange(len(beats))
    hits = np.array(sorted(n.start for i in midi.instruments if i.is_drum for n in i.notes
                           if n.pitch in LATE_DRUMS and beats[0] <= n.start <= beats[-1]))
    if len(hits) == 0:
        return {"anchors": 0}
    pos = np.interp(hits, beats, idx)
    hits = hits[(np.abs(pos - np.round(pos)) <= 0.1) & ((np.round(pos).astype(int) + phase) % bpb == 0)]
    bass = np.array(sorted({round(n.start, 4) for i in midi.instruments if not i.is_drum for n in i.notes
                            if n.pitch < LATE_BASS}))
    pairs = []
    for h in np.unique(np.round(hits, 3)):
        if not len(bass):
            break
        k = int(np.clip(np.searchsorted(beats, h), 1, len(beats) - 1))
        cell = (beats[k] - beats[k - 1]) / 4
        t = bass[np.argmin(np.abs(bass - h))]
        if abs(t - h) <= WARP_TOL * cell and (not pairs or t > pairs[-1][0]):
            pairs.append((float(t), float(h)))
    if len(pairs) < 2:
        return {"anchors": len(pairs)}
    src = np.array([p[0] for p in pairs])
    dst = np.array([p[1] for p in pairs])
    bar_len = bpb * float(np.median(np.diff(beats)))
    joined = np.diff(dst) <= WARP_MAX_BARS * bar_len + 1e-6

    def f(t):
        k = int(np.searchsorted(src, t, side="right")) - 1
        if 0 <= k < len(src) - 1 and joined[k]:
            return dst[k] + (t - src[k]) * (dst[k + 1] - dst[k]) / (src[k + 1] - src[k])
        if 0 <= k < len(src) and (t - src[k]) < 0.5 * bar_len:      # just after the last anchor of a group
            return t + (dst[k] - src[k])
        return t
    moved = 0
    for i in midi.instruments:
        if i.is_drum:
            continue
        for n in i.notes:
            s0, e0 = n.start, n.end
            n.start = f(s0)
            n.end = max(n.start + 0.01, f(e0) if e0 <= src[-1] else e0 + (n.start - s0))
            moved += int(abs(n.start - s0) > 0.005)
    return {"anchors": len(pairs), "notes_moved": int(moved)}


BASS_LATE = (0.9, 1.6)   # 16th cells; bass this much after an on-beat kick/snare counts as late
BASS_ONTIME = 0.4        # 16th cells; bass this close to an on-beat kick/snare counts as on time
BASS_LATE_RUN = 2        # late bass notes in a row (no on-time one between) needed


def pull_late_bass(midi, beats):
    """--bass-late: where keyboard bass notes (below C3) come BASS_LATE 16th cells after an on-beat kick/snare
    BASS_LATE_RUN+ times in a row (no on-time bass note between), each chord starting with such a late bass note
    moves back onto its kick/snare. Other keyboard notes stay (moving the whole stretch also pulled notes that
    were on time: Black Parade bars 153-156). Bass notes before a kick
    (anticipations) are never counted, so pushes stay. In place. Returns stats."""
    idx = np.arange(len(beats))
    hits = np.array(sorted(n.start for i in midi.instruments if i.is_drum for n in i.notes
                           if n.pitch in LATE_DRUMS and beats[0] <= n.start <= beats[-1]))
    if len(hits) == 0:
        return {"sections": []}
    pos = np.interp(hits, beats, idx)
    hits = hits[np.abs(pos - np.round(pos)) <= 0.1]
    bass = sorted({round(n.start, 4) for i in midi.instruments if not i.is_drum for n in i.notes
                   if n.pitch < LATE_BASS})
    ev = []                                   # (time, kind, lag seconds)
    for t in bass:
        k = int(np.clip(np.searchsorted(beats, t), 1, len(beats) - 1))
        cell = (beats[k] - beats[k - 1]) / 4
        before = hits[hits <= t + BASS_ONTIME * cell]
        if not len(before):
            continue
        lag = (t - before[-1]) / cell
        if abs(lag) <= BASS_ONTIME:
            ev.append((t, "on", 0.0))
        elif BASS_LATE[0] <= lag <= BASS_LATE[1]:
            ev.append((t, "late", t - before[-1]))
        else:
            ev.append((t, "other", 0.0))       # not near a kick: neither breaks nor extends a run
    sections, i = [], 0
    while i < len(ev):
        if ev[i][1] != "late":
            i += 1
            continue
        j = i
        while j + 1 < len(ev) and ev[j + 1][1] != "on":
            j += 1
        late = [x for x in ev[i:j + 1] if x[1] == "late"]
        if len(late) >= BASS_LATE_RUN:
            sections.append(late)
        i = j + 1
    moved = 0
    keys = [n for inst in midi.instruments if not inst.is_drum for n in inst.notes]
    for late in sections:
        for t, _, lag in late:                  # only the chord that starts with the late bass note moves
            for n in keys:
                if abs(n.start - t) <= CHORD_GAP:
                    n.start -= lag
                    n.end -= lag
                    moved += 1
    return {"sections": [[round(late[0][0], 2), round(late[-1][0], 2), len(late)] for late in sections],
            "notes": int(moved)}


def _signed(shift, bpb):
    return shift - bpb if shift > bpb // 2 else shift


def _shift_for(align, beats, downbeats, onsets, phase):
    """downbeat_shift that makes align.py use bar phase `phase` with these beats and onsets."""
    _, _, bpb, detected = grid(align, beats, downbeats, onsets)
    return _signed((detected - phase) % bpb, bpb)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--keys", required=True, help="keyboard MIDI before alignment (gated.mid)")
    ap.add_argument("--drums", help="drum MIDI before alignment (drums_gated.mid); enables drum sync")
    ap.add_argument("--beats", required=True, help="Beat This! JSON with beats and downbeats")
    ap.add_argument("--align-dir", default=str(Path(__file__).resolve().parents[2] / "ml" / "beat_align"),
                    help="folder with align.py and drum_sync.py (default: ml/beat_align of this repository)")
    ap.add_argument("--out-dir", required=True, type=Path)
    ap.add_argument("--name", default="song")
    ap.add_argument("--triplets", action="store_true",
                    help="let align.py choose, beat by beat, between the 16th grid and an 8th-triplet grid "
                         "(align.py --triplets) for version 6")
    ap.add_argument("--crash-phase", action="store_true",
                    help="version 6: crash cymbals decide the bar phase first (choose_bar_phase_crash); "
                         "the output is named 9_crash")
    ap.add_argument("--short-beats", action="store_true",
                    help="version 6: re-space Beat This! beats that are much too close together "
                         "(fix_short_beats); the output is named 9_short")
    ap.add_argument("--keep-runs", action="store_true",
                    help="after drum sync, move every note of an even keyboard run by the same amount "
                         "(keep_runs_together); the output is named 9_..+runs")
    ap.add_argument("--late-runs", action="store_true",
                    help="after alignment, move back 8th-spaced keyboard runs whose chord changes sit an 8th or "
                         "a 16th after the beat (fix_late_runs); the output is named 9_..+lruns")
    ap.add_argument("--tempo-gaps", action="store_true",
                    help="merge short double-speed bursts inside slow stretches (fix_fast_bursts) and fill beats "
                         "Beat This! skipped inside steady stretches (fix_missed_beats); output tag 'gaps'")
    ap.add_argument("--bass-anchor", action="store_true",
                    help="move keyboard chords with a bass note onto an on-beat kick/snare within BASS_TOL 16th "
                         "cells (anchor_bass); output tag 'bass'")
    ap.add_argument("--check-beats", action="store_true",
                    help="keep each beat fix (--tempo-gaps, --short-beats) only if it does not lower the bar "
                         "consistency of Beat This! downbeats (bar_consistency)")
    ap.add_argument("--bass-warp", action="store_true",
                    help="stretch keyboard time bar by bar so bass notes land on beat-1 kicks/snares "
                         "(warp_to_bass); output tag 'warp'")
    ap.add_argument("--other", type=Path,
                    help="MIDI of the other instruments (guitar, bass, ...); their onsets only count for the intro "
                         "fix (--short-beats), so an intro without keyboard or drums still gets beats")
    ap.add_argument("--compound-as-4", action="store_true",
                    help="when align.py would write a compound meter (6/8, 12/8), write 4/4 instead: one dotted-"
                         "quarter beat becomes a quarter beat split in 8th triplets, two compound bars one 4/4 bar")
    ap.add_argument("--bass-late", action="store_true",
                    help="pull back keyboard sections whose bass notes come 0.9-1.6 16th cells after on-beat "
                         "kicks/snares 3+ times in a row (pull_late_bass); output tag 'blate'")
    ap.add_argument("--late-fix", action="store_true",
                    help="version 6: pull back keyboard sections whose chord changes come 0.07-0.2 s after "
                         "on-beat kicks/snares (fix_late_changes); the output is named 9_late")
    ap.add_argument("--tempo-map", action="store_true",
                    help="also write version 6 with tempo events from the Beat This! beats (9_tempo)")
    ap.add_argument("--bar-shifts", action="store_true",
                    help="also write version 6 with one odd-length bar where the bar phase changes inside "
                         "the song, confirmed by crashes (9_bars); 4-beat-unit meters only")
    ap.add_argument("--all-variants", action="store_true",
                    help="also write the in-between versions (default: only 1_current and 6_beats+runs+ends+chords)")
    a = ap.parse_args()
    sys.path.insert(0, a.align_dir)
    import align
    import drum_sync as ds

    def use_keyboard_triplets(beat_list, ph):
        """Before an align.py call with triplets: decide the triplet beats from keyboard notes only."""
        if force_triplets:
            chosen = set(range(-8, len(beat_list) + 16))   # compound feel: every beat on the triplet grid
            align.choose_triplet_beats = lambda _positions: chosen
            return
        if a.triplets:
            bt = np.unique(np.asarray(beat_list, float))
            i = np.arange(len(bt))
            chosen = strict_triplet_beats([float(np.interp(n.start, bt, i)) + ph for inst in s1.instruments
                                           if not inst.is_drum for n in inst.notes])
            align.choose_triplet_beats = lambda _positions: chosen   # experiment: stricter triplet beats

    b = json.load(open(a.beats))
    base = pretty_midi.PrettyMIDI(a.keys)
    if a.drums:
        base.instruments += pretty_midi.PrettyMIDI(a.drums).instruments
    other_onsets = ([n.start for i in pretty_midi.PrettyMIDI(a.other).instruments for n in i.notes]
                    if a.other else [])
    a.out_dir.mkdir(parents=True, exist_ok=True)
    tmp = a.out_dir / "_tmp"
    tmp.mkdir(exist_ok=True)
    report = {}

    def write(midi, tag):
        path = tmp / f"{tag}_in.mid"
        midi.write(str(path))
        return path

    def synced(beat_list):
        """Drum sync first (as align.py would do it with these beats), so the note fixes and the grid see
        the same onsets align.py quantizes. Alignment then runs with drum_sync=False."""
        m = copy.deepcopy(base)
        if a.drums:
            ds.drum_sync(m, beats=beat_list)
            if a.keep_runs:
                report["keep_runs"] = keep_runs_together(base, m, np.unique(np.asarray(beat_list, float)))
        return m

    def onsets_of(m):
        return [n.start for i in m.instruments for n in i.notes]

    # 1_current: align.py exactly as the pipeline runs it (drum sync inside)
    cur = tmp / "current_aligned.mid"
    r0 = align.align_midi(str(write(base, "current")), str(cur), beats=b["beats"], downbeats=b["downbeats"],
                          drum_sync=bool(a.drums))
    outs = {"1_current": cur}

    # note fixes without the beat fix (--all-variants)
    if a.all_variants:
        s0 = synced(b["beats"])
        beats, sub, bpb, _ = grid(align, b["beats"], b["downbeats"], onsets_of(s0))
        report["runs"] = fix_runs(s0, beats, sub, bpb, r0.beat_offset)
        run = tmp / "runs_aligned.mid"
        align.align_midi(str(write(s0, "runs")), str(run), beats=b["beats"], downbeats=b["downbeats"],
                         drum_sync=False, downbeat_shift=_shift_for(align, b["beats"], b["downbeats"],
                                                                     onsets_of(s0), r0.beat_offset))
        outs["2_runs"] = run
        report["ends_only"] = fix_ends(str(cur), str(tmp / "ends.mid"))
        report["runs_and_ends"] = fix_ends(str(run), str(tmp / "runs_ends.mid"))
        outs["3_ends"] = tmp / "ends.mid"
        outs["4_runs+ends"] = tmp / "runs_ends.mid"
        report["chords_only"] = fix_chord_ends(str(cur), str(tmp / "chords.mid"))
        report["runs_ends_chords"] = fix_chord_ends(str(tmp / "runs_ends.mid"), str(tmp / "all.mid"))
        outs["5_chords"] = tmp / "chords.mid"
        outs["5b_runs+ends+chords_no_beat_fix"] = tmp / "all.mid"

    # 6: fix A (fill half tempo) + conditional fix B (bar phase), then the three note fixes
    nb, added = fill_half_tempo(b["beats"])
    force_triplets = False
    if a.compound_as_4:
        found, dbpm, bb = align.detect_compound(np.unique(np.asarray(nb, float)), onsets_of(base), b["downbeats"])
        if found:
            b2, d2 = align.fix_beats(np.unique(np.asarray(nb, float)), np.asarray(b["downbeats"], float), dbpm, bb)
            b2, d2 = np.asarray(b2, float), np.asarray(d2, float)
            cr = np.array([n.start for i in base.instruments if i.is_drum for n in i.notes if n.pitch in CRASHES])
            near = lambda ds: sum(int(np.any(np.abs(cr - x) <= 0.08)) for x in ds) if len(cr) else 0
            parity = max((0, 1), key=lambda q: (near(d2[q::2]), -q))
            nb, b["downbeats"] = list(b2), list(d2[parity::2])
            force_triplets = True
            report["compound_as_4"] = {"dotted_quarter_bpm": round(float(dbpm), 2), "bar_parity": int(parity)}
    kb_onsets = [n.start for i in base.instruments if not i.is_drum for n in i.notes]
    dr_onsets = [n.start for i in base.instruments if i.is_drum for n in i.notes]
    crash_on = [n.start for i in base.instruments if i.is_drum for n in i.notes if n.pitch in CRASHES]
    checks = report.setdefault("beat_fix_checks", {}) if a.check_beats else None

    def checked(name, fn, beat_list):
        """Run one beat fix; with --check-beats keep it only if bar consistency with Beat This! downbeats
        does not drop (bar_consistency)."""
        new, fixes = fn(beat_list)
        new = list(np.asarray(new, float))
        if checks is not None and fixes:
            bpb_ = align.estimate_beats_per_bar(np.asarray(beat_list), np.asarray(b["downbeats"]))
            before = bar_consistency(beat_list, b["downbeats"], bpb_)
            after = bar_consistency(new, b["downbeats"], bpb_)
            keep = after >= before - CHECK_SLACK
            checks[name] = {"before": round(before, 3), "after": round(after, 3), "kept": bool(keep)}
            if not keep:
                return list(beat_list), []
        return new, fixes

    if a.tempo_gaps:
        bpb_now = lambda x: align.estimate_beats_per_bar(np.asarray(x), np.asarray(b["downbeats"]))
        nb, bursts = checked("fast_bursts", fix_fast_bursts, nb)
        nb, missed = checked("missed_beats", fix_missed_beats, nb)
        new_d, doubles = fix_double_runs(nb, b["downbeats"])
        if doubles:     # Beat This! downbeats inside a double-speed run are double-speed too: judge by the rest
            out_d = [d for d in b["downbeats"] if not any(f["start_s"] <= d <= f["end_s"] for f in doubles)]
            before = bar_consistency(nb, out_d, bpb_now(nb))
            after = bar_consistency(new_d, out_d, bpb_now(new_d))
            keep = checks is None or after >= before - CHECK_SLACK
            if checks is not None:
                checks["double_runs"] = {"before": round(before, 3), "after": round(after, 3), "kept": bool(keep),
                                         "downbeats_outside_runs": len(out_d)}
            if keep:
                nb = list(np.asarray(new_d, float))
            else:
                doubles = []
        report["double_runs"] = doubles
        nb, barc = checked("bar_counts", lambda x: fix_bar_counts(x, b["downbeats"], bpb_now(x)), nb)
        report["fast_bursts"], report["missed_beats"], report["bar_counts"] = bursts, missed, barc
    if a.short_beats:
        nb, ends = fill_half_intro(nb)
        nb = list(nb)
        report["half_intro"] = ends
        nb, intro = fix_intro_beats(nb, [n.start for i in base.instruments for n in i.notes] + other_onsets,
                                     b["downbeats"])
        nb = list(nb)
        report["intro_beats"] = intro
        nb, sparse = checked("sparse_bars", lambda x: fix_sparse_bars(
            x, b["downbeats"], [n.start for i in base.instruments for n in i.notes] + other_onsets,
            align.estimate_beats_per_bar(np.asarray(x), np.asarray(b["downbeats"]))), nb)
        report["sparse_bars"] = sparse
        def pulses(x):
            out = []
            for on in (kb_onsets, dr_onsets):   # keyboard and drums separately (their onsets differ by a few ms)
                x, f = fix_pulse_beats(x, on)
                out += f
            return x, out
        steps = [("short_beats", fix_short_beats), ("pulse_beats", pulses),
                 ("held_bars", lambda x: fix_held_bars(x, crash_on, kb_onsets, align.estimate_beats_per_bar(
                     np.asarray(x), np.asarray(b["downbeats"]))))]

        def run_steps(x, use):
            got = {}
            for (name, fn), on in zip(steps, use):
                if on:
                    x, got[name] = fn(x)
                    x = list(np.asarray(x, float))
            return x, got
        if a.check_beats:
            # these fixes can need each other (a beat taken out in one place and put back in another), so all
            # 8 combinations are tried and the one with the best bar consistency is kept (fewest fixes on ties)
            bpb_ = align.estimate_beats_per_bar(np.asarray(nb), np.asarray(b["downbeats"]))
            score_without = round(bar_consistency(nb, b["downbeats"], bpb_), 4)
            best = None
            for use in itertools.product((False, True), repeat=len(steps)):
                x, got = run_steps(nb, use)
                if any(on and not got.get(name) for (name, _), on in zip(steps, use)):
                    continue                      # a step that changes nothing is the same as leaving it out
                sc = bar_consistency(x, b["downbeats"], bpb_)
                key = (round(sc, 4), -sum(use))
                if best is None or key > best[0]:
                    best = (key, use, x, got)
            (sc, _), use, nb, got = best
            checks["short_bundle"] = {"used": [n for (n, _), on in zip(steps, use) if on],
                                      "score": sc, "score_without": score_without}
        else:
            nb, got = run_steps(nb, (True,) * 3)
        short_fixes, pulse_fixes, held = (got.get(n, []) for n, _ in steps)
        report["short_beats"] = [{k: v for k, v in f.items() if k != "_end"} for f in short_fixes]
        report["pulse_beats"] = pulse_fixes
        report["held_bars"] = held
    s1 = synced(list(nb))
    if a.late_fix:
        report["late_fix"] = fix_late_changes(s1, np.asarray(nb, float))
    on1 = onsets_of(s1)
    probe = tmp / "_probe_phase.mid"
    r_nb = align.align_midi(str(write(s1, "synced")), str(probe), beats=list(nb), downbeats=b["downbeats"],
                            drum_sync=False)   # align.py's own phase (first downbeat + drum backbeat rule)
    g_beats, g_sub, g_bpb, g_detected = grid(align, nb, b["downbeats"], on1)
    choose = choose_bar_phase_crash if a.crash_phase else choose_bar_phase
    phase, info = choose(base, g_beats, g_sub, b["downbeats"], g_bpb, r_nb.beat_offset)
    if a.bass_late:
        report["bass_late"] = pull_late_bass(s1, g_beats)
    if a.bass_anchor:
        report["bass_anchor"] = anchor_bass(s1, g_beats, phase, g_bpb)
    if a.bass_warp:
        report["bass_warp"] = warp_to_bass(s1, g_beats, phase, g_bpb)
    beats0, _, bpb0, _ = grid(align, b["beats"], b["downbeats"], onsets_of(base))
    report["beats_fix"] = {
        "beats_added": added, "beats_per_bar": int(g_bpb), "bar_phase": phase, **info,
        "downbeat_on_barline_before": round(downbeat_agreement(beats0, b["downbeats"], bpb0, r0.beat_offset)[0], 3),
        "downbeat_on_barline_after": round(downbeat_agreement(g_beats, b["downbeats"], g_bpb, phase)[0], 3),
        "runs": fix_runs(s1, g_beats, g_sub, g_bpb, phase)}
    dst = tmp / "beats_aligned.mid"
    use_keyboard_triplets(nb, phase)
    r1 = align.align_midi(str(write(s1, "beats")), str(dst), beats=list(nb), downbeats=b["downbeats"],
                          drum_sync=False, downbeat_shift=_signed((g_detected - phase) % g_bpb, g_bpb),
                          triplets=a.triplets or force_triplets)
    report["beats_fix"]["triplet_beats"] = int(r1.triplet_beats)
    report["beat_times"] = [round(float(x), 3) for x in g_beats]
    if (r1.beat_offset, r1.beats_per_bar, r1.compound) != (phase, g_bpb, g_sub == 6):
        raise RuntimeError(f"align.py used phase {r1.beat_offset}, {r1.beats_per_bar} beats/bar, compound "
                           f"{r1.compound}; expected {phase}, {g_bpb}, {g_sub == 6}")
    if a.late_runs and g_sub == 4:
        report["late_runs"] = fix_late_runs(str(dst), str(tmp / "beats_lruns.mid"))
        dst = tmp / "beats_lruns.mid"
    report["beats_fix"]["ends"] = fix_ends(str(dst), str(tmp / "beats_ends.mid"))
    report["beats_fix"]["chords"] = fix_chord_ends(str(tmp / "beats_ends.mid"), str(tmp / "beats_all.mid"))
    intro_bars = (report.get("intro_beats") or {}).get("intro_bars")
    if intro_bars and g_sub == 4:
        linked = link_intro_bars(g_beats, b["downbeats"], intro_bars, phase, g_bpb)
        info_b = apply_intro_bars(str(tmp / "beats_all.mid"), str(tmp / "beats_meter.mid"), linked,
                                  r1.beat_offset, g_bpb)
        report["intro_meter"] = info_b
        if info_b:
            Path(tmp / "beats_all.mid").write_bytes(Path(tmp / "beats_meter.mid").read_bytes())
    tags = [t for t, on in (("gaps", a.tempo_gaps), ("short", a.short_beats), ("crash", a.crash_phase), ("late", a.late_fix), ("runs", a.keep_runs), ("lruns", a.late_runs), ("bass", a.bass_anchor), ("warp", a.bass_warp), ("blate", a.bass_late)) if on]
    v6 = "9_" + "+".join(tags) if tags else "6_beats+runs+ends+chords"
    v9 = v6 + "+" if tags else "9_"
    outs[v6] = tmp / "beats_all.mid"
    if a.tempo_map:
        report["tempo_map"] = add_tempo_map(str(tmp / "beats_all.mid"), str(tmp / "tempo.mid"), r1.beat_times,
                                            0 if report.get("intro_meter") else r1.beat_offset, g_bpb, r1.compound)
        outs[v9 + "tempo"] = tmp / "tempo.mid"
    if a.bar_shifts and g_sub == 4:
        acc, rej = find_bar_shifts(base, g_beats, b["downbeats"], g_bpb, phase)
        src, bphase = tmp / "beats_all.mid", phase
        if acc and acc[0]["written_beat"] <= 2 * g_bpb:
            # the song's opening already sits on another bar phase: start the score on that phase instead of
            # putting an odd-length bar in the first two bars
            bphase = (phase - acc[0]["to"]) % g_bpb
            use_keyboard_triplets(nb, bphase)
            align.align_midi(str(write(s1, "bars_phase")), str(tmp / "bars_aligned.mid"), beats=list(nb),
                             downbeats=b["downbeats"], drum_sync=False,
                             downbeat_shift=_signed((g_detected - bphase) % g_bpb, g_bpb), triplets=a.triplets or force_triplets)
            fix_ends(str(tmp / "bars_aligned.mid"), str(tmp / "bars_ends.mid"))
            fix_chord_ends(str(tmp / "bars_ends.mid"), str(tmp / "bars_all.mid"))
            src = tmp / "bars_all.mid"
            acc, rej = find_bar_shifts(base, g_beats, b["downbeats"], g_bpb, bphase)
        report["bar_shifts"] = {"start_phase": int(bphase), "accepted": acc, "rejected": rej,
                                "bars": add_bar_shifts(str(src), str(tmp / "bars.mid"), acc, g_bpb)}
        outs[v9 + "bars"] = tmp / "bars.mid"
    for k, p in outs.items():
        Path(a.out_dir / f"{a.name} - {k}.mid").write_bytes(Path(p).read_bytes())
    json.dump(report, open(a.out_dir / f"{a.name} - report.json", "w"), indent=1, ensure_ascii=False)
    print(json.dumps(report, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
