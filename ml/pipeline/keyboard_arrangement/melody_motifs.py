"""Mark notes in recurring multi-note melodic phrases across instrument labels."""

from __future__ import annotations

from collections import Counter, defaultdict

PHRASE_ONSETS = 5
SLOTS_PER_BEAT = 12
MAX_GAP_BEATS = 2.0
MIN_SPAN_BEATS = 1.0
MIN_REPEAT_SEPARATION_BEATS = 4.0


def mark_motifs(tagged: list, midi, beat: float, mode: str) -> dict:
    if mode not in {'exact_pitch', 'transposed'}:
        raise ValueError(f'Unknown motif mode: {mode}')
    for item in tagged:
        item.repeated = False

    by_program = defaultdict(list)
    for item in tagged:
        by_program[item.program].append(item)
    occurrences = defaultdict(list)

    for program, items in by_program.items():
        by_tick = defaultdict(list)
        for item in items:
            by_tick[midi.time_to_tick(item.note.start)].append(item)
        for voice in ('upper', 'lower'):
            line = []
            for tick, chord in sorted(by_tick.items()):
                key = (lambda item: (item.note.pitch, item.note.end, item.note.velocity))
                picked = max(chord, key=key) if voice == 'upper' else min(chord, key=key)
                line.append((tick, picked))
            for start in range(len(line) - PHRASE_ONSETS + 1):
                phrase = line[start:start + PHRASE_ONSETS]
                pitches = tuple(item.note.pitch for _, item in phrase)
                if len(set(pitches)) < 2:
                    continue  # One rapidly retriggered pitch is not a melody.
                gaps = tuple(round((phrase[i + 1][1].note.start - phrase[i][1].note.start)
                                   / beat * SLOTS_PER_BEAT)
                             for i in range(PHRASE_ONSETS - 1))
                if (min(gaps) <= 0 or max(gaps) > MAX_GAP_BEATS * SLOTS_PER_BEAT
                        or sum(gaps) < MIN_SPAN_BEATS * SLOTS_PER_BEAT):
                    continue
                pitch_shape = (pitches if mode == 'exact_pitch'
                               else tuple(pitch - pitches[0] for pitch in pitches))
                signature = (pitch_shape, gaps)
                occurrences[signature].append((phrase[0][0], phrase[-1][0],
                                               tuple(item for _, item in phrase), program))

    marked_ids = set()
    accepted_signatures = 0
    repeated_occurrences = 0
    min_separation = midi.resolution * MIN_REPEAT_SEPARATION_BEATS
    for group in occurrences.values():
        starts = sorted({start for start, _, _, _ in group})
        if len(starts) < 2 or starts[-1] - starts[0] < min_separation:
            continue
        group.sort(key=lambda item: item[0])
        if not any(second[0] >= first[1] and second[0] - first[0] >= min_separation
                   for first in group for second in group):
            continue
        accepted_signatures += 1
        repeated_occurrences += len({(start, program) for start, _, _, program in group})
        for _, _, notes, _ in group:
            marked_ids.update(id(item) for item in notes)

    by_label = Counter()
    for item in tagged:
        item.repeated = id(item) in marked_ids
        if item.repeated:
            by_label[int(item.program)] += 1
    return {'mode': mode, 'phrase_onsets': PHRASE_ONSETS,
            'same_pitch_retriggers_excluded': True,
            'cross_label_recurring_phrases': True,
            'accepted_phrase_signatures': accepted_signatures,
            'repeated_phrase_occurrences': repeated_occurrences,
            'marked_notes': len(marked_ids),
            'marked_notes_by_program': dict(by_label)}
