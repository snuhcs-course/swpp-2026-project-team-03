"""Verify v3 remote results and copy 24 songs into readable local directories."""

from __future__ import annotations

import csv
import hashlib
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'remote_v3'
DEST = ROOT / '곡명별 MIDI'
MANIFEST = ROOT.parent / 'rocky-core-dataset-20261126' / 'core_manifest.tsv'
VARIANTS = {
    'S': '01_전환 벌점',
    'L': '02_지역 리프',
    'M1': '03_반복 멜로디 원음',
    'M2': '04_반복 멜로디 조옮김',
    'R': '05_리프 반복타건 보존',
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
        raise ValueError('Expected 24 unique core songs')
    records = []
    for folder, song, title in songs:
        status = json.loads((SOURCE / folder / song / 'status.json').read_text(encoding='utf-8'))
        if status['status'] != 'complete' or set(status['variants']) != set(VARIANTS):
            raise ValueError(f'Incomplete song: {title}')
        for variant, directory in VARIANTS.items():
            source = SOURCE / folder / song / f'{variant}.mid'
            details = status['variants'][variant]
            expected = details['sha256']
            if sha256(source) != expected:
                raise ValueError(f'Source hash mismatch: {title} {variant}')
            target = DEST / directory / f'{title}.mid'
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                if sha256(target) != expected:
                    raise FileExistsError(f'Existing named copy differs: {target}')
            else:
                shutil.copy2(source, target)
            if sha256(target) != expected or target.read_bytes()[:4] != b'MThd':
                raise ValueError(f'Named copy invalid: {target}')
            records.append((title, variant, str(target.relative_to(ROOT)), expected,
                            details['notes_out'], details['switches'],
                            details['one_bar_islands'], details['bars_changed_vs_B0']))
    index = ROOT / '곡명별 MIDI 목록.csv'
    with index.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(('display_title', 'variant', 'midi_path', 'sha256', 'notes',
                         'switches', 'one_bar_islands', 'bars_changed_vs_B0'))
        writer.writerows(records)
    print(f'24 songs x 5 variants = {len(records)} verified MIDI copies')


if __name__ == '__main__':
    main()
