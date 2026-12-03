"""Estimate bar chords from the piano+other WAV, independently of MuScriptor MIDI."""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import soundfile as sf


RATE = 11025
FFT = 4096
HOP = 1024
MIN_SIMILARITY = 0.70
MIN_ROOT_MARGIN = 0.045
NAMES = ('C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B')
QUALITIES = {'': (0, 4, 7), 'm': (0, 3, 7), '5': (0, 7),
             '7': (0, 4, 7, 10), 'maj7': (0, 4, 7, 11), 'm7': (0, 3, 7, 10)}


def templates():
    out = []
    for root in range(12):
        for suffix, intervals in QUALITIES.items():
            vector = np.zeros(12, dtype=np.float32)
            for index, interval in enumerate(intervals):
                vector[(root + interval) % 12] = (1.0, 0.85, 0.7, 0.55)[index]
            vector /= np.linalg.norm(vector)
            out.append((root, suffix, frozenset((root + x) % 12 for x in intervals), vector))
    return out


TEMPLATES = templates()


def audio_bounds(bounds: list[float], alignment: dict) -> list[float]:
    """Map aligned MIDI bar boundaries back to the original recording timeline."""
    beats = np.asarray(alignment.get('beat_times') or [], dtype=float)
    period = float(alignment.get('beat_period') or 0)
    bpm = float(alignment.get('bpm') or 0)
    beat_duration = 60.0 / bpm if bpm > 0 else 0
    if (len(beats) < 2 or beat_duration <= 0 or period <= 0
            or not np.all(np.isfinite(beats)) or np.any(np.diff(beats) <= 0)):
        raise ValueError('Alignment has no usable audio beat map')
    indexes = np.asarray(bounds, dtype=float) / beat_duration - int(alignment.get('beat_offset') or 0)
    mapped = np.interp(indexes, np.arange(len(beats)), beats)
    before = indexes < 0
    after = indexes > len(beats) - 1
    mapped[before] = beats[0] + indexes[before] * period
    mapped[after] = beats[-1] + (indexes[after] - (len(beats) - 1)) * period
    return mapped.tolist()


def classify(chroma: np.ndarray) -> tuple[tuple[frozenset[int], ...], str | None, float, float]:
    """Return plausible pitch-class sets only when one root clearly fits the audio."""
    peak = float(chroma.max())
    if peak <= 0 or int(np.count_nonzero(chroma >= peak * 0.18)) < 2:
        return (), None, 0.0, 0.0
    unit = chroma / np.linalg.norm(chroma)
    ranked = sorted(((float(unit @ vec) - (0.025 if '7' in suffix else 0.0),
                      float(unit @ vec), root, suffix, pcs)
                     for root, suffix, pcs, vec in TEMPLATES), reverse=True)
    score, similarity, root, suffix, pcs = ranked[0]
    rival = next((value for value, _, other_root, _, _ in ranked[1:] if other_root != root), -1.0)
    margin = score - rival
    if similarity < MIN_SIMILARITY or margin < MIN_ROOT_MARGIN:
        return (), None, round(similarity, 4), round(margin, 4)
    plausible = tuple(item[4] for item in ranked if item[2] == root and item[0] >= score - 0.06)[:3]
    return plausible or (pcs,), NAMES[root] + suffix, round(similarity, 4), round(margin, 4)


def infer(path: Path, bounds: list[float]) -> tuple[dict[int, tuple[frozenset[int], ...]], list[dict]]:
    """Return high-confidence chords and a readable per-bar chart."""
    from scipy.signal import resample_poly, stft

    audio, sample_rate = sf.read(path, dtype='float32', always_2d=True)
    audio = audio.mean(axis=1)
    gcd = math.gcd(sample_rate, RATE)
    audio = resample_poly(audio, RATE // gcd, sample_rate // gcd).astype(np.float32)
    if len(audio) < FFT:
        raise ValueError('Audio is too short for chord estimation')
    frequencies, times, spectrum = stft(audio, fs=RATE, nperseg=FFT,
                                         noverlap=FFT - HOP, boundary=None, padded=False)
    selected = (frequencies >= 75) & (frequencies <= 1600)
    freq = frequencies[selected]
    pitch_classes = np.rint(69 + 12 * np.log2(freq / 440)).astype(int) % 12
    magnitude = np.abs(spectrum[selected]) / np.sqrt(freq[:, None])
    chroma = np.zeros((12, magnitude.shape[1]), dtype=np.float32)
    for pc in range(12):
        chroma[pc] = magnitude[pitch_classes == pc].sum(axis=0)
    energy = chroma.sum(axis=0)
    nonzero = energy[energy > 0]
    floor = float(np.percentile(nonzero, 15)) if len(nonzero) else 0.0
    chroma *= np.where(energy > 0, 1 / np.sqrt(np.maximum(energy, 1e-12)), 0)

    found = {}
    chart = []
    for bar, (start, end) in enumerate(zip(bounds, bounds[1:])):
        frames = (times >= start) & (times < end) & (energy >= floor * 0.6)
        vector = chroma[:, frames].sum(axis=1)
        candidates, symbol, similarity, margin = classify(vector)
        if candidates:
            found[bar] = candidates
        chart.append({'bar': bar + 1, 'symbol': symbol, 'similarity': similarity,
                      'root_margin': margin, 'frames': int(frames.sum())})
    return found, chart
