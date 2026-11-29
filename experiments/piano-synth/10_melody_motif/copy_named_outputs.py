"""Verify and copy the 24 core songs into readable variant directories."""

from __future__ import annotations

import csv
import hashlib
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'remote'
DEST = ROOT / '곡명별 MIDI'
MANIFEST = ROOT.parent / 'rocky-core-dataset-20261126' / 'core_manifest.tsv'
MODES = {'exact_pitch': '음높이·리듬 일치', 'transposed': '조옮김 허용·리듬 일치'}
VARIANTS = {
    'baseline': ('메인 1종', 'baseline_one_group.mid'),
    'exact_rhythm_top1': ('리듬 일치·상위 1종 추가', 'exact_rhythm_top1.mid'),
    'harmony_top2_max2': ('화음 prior·최대 2종', 'harmony_top2_max2.mid'),
    'harmony_top2_max3': ('화음 prior·최대 3종', 'harmony_top2_max3.mid'),
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    with MANIFEST.open(encoding='utf-8-sig', newline='') as stream:
        songs = list(csv.reader(stream, delimiter='\t'))
    if len(songs) != 24 or len({row[2] for row in songs}) != 24:
        raise ValueError('Expected 24 unique core-song titles')
    records = []
    for folder, song, title in songs:
        status = json.loads((SOURCE / folder / song / 'status.json').read_text(encoding='utf-8'))
        if status['status'] != 'complete' or set(status['modes']) != set(MODES):
            raise ValueError(f'Incomplete song: {title}')
        for mode, mode_label in MODES.items():
            for variant, (variant_label, filename) in VARIANTS.items():
                source = SOURCE / folder / song / mode / filename
                details = status['modes'][mode]['variants'][variant]
                expected = details['sha256']
                if sha256(source) != expected:
                    raise ValueError(f'Source hash mismatch: {title} {mode} {variant}')
                target = DEST / mode_label / variant_label / f'{title}.mid'
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    if sha256(target) != expected:
                        raise FileExistsError(f'Existing named copy differs: {target}')
                else:
                    shutil.copy2(source, target)
                if sha256(target) != expected or target.read_bytes()[:4] != b'MThd':
                    raise ValueError(f'Named copy failed validation: {target}')
                records.append((title, mode, variant, str(target.relative_to(ROOT)),
                                expected, details['notes_out']))
    index = ROOT / '곡명별 MIDI 목록.csv'
    with index.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(('display_title', 'mode', 'variant', 'midi_path', 'sha256', 'notes'))
        writer.writerows(records)
    print(f'24 songs x 2 motif modes x 4 variants = {len(records)} verified MIDI copies')


if __name__ == '__main__':
    main()
