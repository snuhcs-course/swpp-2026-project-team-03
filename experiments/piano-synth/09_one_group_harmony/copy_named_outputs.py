"""Copy all 24 verified experiment MIDIs into readable local song-name folders."""

from __future__ import annotations

import csv
import hashlib
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'remote'
DEST = ROOT / '곡명별 MIDI'
CORE_INDEX = ROOT.parent / 'rocky-core-local-window-20261126' / '곡명별 MIDI 목록.csv'
VARIANTS = {
    'baseline': ('01_메인 1종', 'baseline_one_group.mid'),
    'exact_rhythm_top1': ('02_리듬 일치·상위 1종 추가', 'exact_rhythm_top1.mid'),
    'harmony_top2_max2': ('03_화음 prior·최대 2종', 'harmony_top2_max2.mid'),
    'harmony_top2_max3': ('04_화음 prior·최대 3종', 'harmony_top2_max3.mid'),
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    with CORE_INDEX.open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    titles = {(row['source_folder'], row['song']): row['display_title'] for row in rows}
    if len(titles) != 24 or len(set(titles.values())) != 24:
        raise ValueError('Expected 24 unique core-song display names')
    records = []
    for (folder, song), title in titles.items():
        status = json.loads((SOURCE / folder / song / 'status.json').read_text(encoding='utf-8'))
        if status['status'] != 'complete':
            raise ValueError(f'Incomplete song: {title}')
        for variant, (directory, filename) in VARIANTS.items():
            source = SOURCE / folder / song / filename
            expected = status['variants'][variant]['sha256']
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
                raise ValueError(f'Named MIDI copy failed validation: {target}')
            records.append((title, variant, str(target.relative_to(ROOT)), expected,
                            status['variants'][variant]['notes_out']))
    index = ROOT / '곡명별 MIDI 목록.csv'
    with index.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(('display_title', 'variant', 'midi_path', 'sha256', 'notes'))
        writer.writerows(records)
    print(f'24 songs x 4 variants = {len(records)} named MIDI copies; hashes verified')


if __name__ == '__main__':
    main()
