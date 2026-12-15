"""Infer bar harmony from all candidate keyboard notes."""
from __future__ import annotations
from collections import Counter
from core_base import CHORDS as CORE_CHORDS

CHORDS = tuple(sorted({frozenset(chord) for chord in CORE_CHORDS}, key=lambda chord: (len(chord), tuple(sorted(chord)))))

def infer_chords(main_notes: list, bounds: list[float], beat: float) -> tuple[dict, dict]:
    """Rank triad/seventh templates by main-note sounding time in each bar."""
    chords = {}
    evidence = {}
    for bar in range(len(bounds) - 1):
        weights = Counter()
        for item in main_notes:
            note = item.note
            left, right = max(bounds[bar], note.start), min(bounds[bar + 1], note.end)
            if right > left:
                weights[note.pitch % 12] += min((right - left) / beat, 2.0)
        if len(weights) < 2:
            for neighbor in (bar - 1, bar + 1):
                if not 0 <= neighbor < len(bounds) - 1:
                    continue
                for item in main_notes:
                    note = item.note
                    left, right = max(bounds[neighbor], note.start), min(bounds[neighbor + 1], note.end)
                    if right > left:
                        weights[note.pitch % 12] += 0.4 * min((right - left) / beat, 2.0)
        if not weights:
            chords[bar] = ()
            evidence[bar] = {'pitch_classes': [], 'chords': []}
            continue
        ranked = []
        for chord in CHORDS:
            inside = sum(weight for pc, weight in weights.items() if pc in chord)
            outside = sum(weight for pc, weight in weights.items() if pc not in chord)
            value = inside - 0.8 * outside - 0.05 * (len(chord) - 3)
            ranked.append((value, chord))
        ranked.sort(key=lambda item: (-item[0], len(item[1]), tuple(sorted(item[1]))))
        best = ranked[0][0]
        plausible = tuple(chord for value, chord in ranked if value >= best - 0.10)[:3]
        chords[bar] = plausible
        evidence[bar] = {'pitch_classes': sorted(weights),
                         'chords': [sorted(chord) for chord in plausible],
                         'score': round(best, 4)}
    return chords, evidence
