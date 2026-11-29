"""Verify 24 GPU05 results and copy them under recognizable song names."""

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
        raise ValueError('Expected 24 unique core song titles')
    records = []
    for folder, song, title in songs:
        status = json.loads((SOURCE / folder / song / 'status.json').read_text(encoding='utf-8'))
        if status['status'] != 'complete':
            raise ValueError(f'Incomplete song: {title}')
        source = SOURCE / folder / song / 'bar_label_then_R.mid'
        expected = status['sha256']
        if sha256(source) != expected:
            raise ValueError(f'Source hash mismatch: {title}')
        target = DEST / f'{title}.mid'
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            if sha256(target) != expected:
                raise FileExistsError(f'Existing named copy differs: {target}')
        else:
            shutil.copy2(source, target)
        if sha256(target) != expected or target.read_bytes()[:4] != b'MThd':
            raise ValueError(f'Invalid named MIDI: {target}')
        records.append((title, str(target.relative_to(ROOT)), expected,
                        status['notes_out'], status['mapped_bars'],
                        status['result']['bars_changed_vs_R']))
    with (ROOT / '곡명별 MIDI 목록.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(('display_title', 'midi_path', 'sha256', 'notes',
                         'mapped_bars', 'main_bars_changed_vs_R'))
        writer.writerows(records)
    print(f'24 verified named MIDI copies')


if __name__ == '__main__':
    main()
