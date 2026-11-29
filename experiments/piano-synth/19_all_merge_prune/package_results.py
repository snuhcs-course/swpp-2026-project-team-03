"""Verify GPU05 all-merge outputs and copy named MIDI without creating ZIPs."""
from __future__ import annotations

import csv
import hashlib
import json
import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REMOTE = ROOT / 'remote'
DEST = ROOT / '곡명별 MIDI'
REVIEW = Path(os.environ.get('ROCKY_REVIEW_DIR', ROOT.parent / 'rocky-piano-synth-comparison'))
OLD = ROOT.parent / 'rocky-drum-sync-priority-20261125' / 'reduced'
VARIANTS = {'soft_chord': ('01_전체 병합·화음 점수', '51_All_merge_soft_chord.mid'),
            'weak_off_chord': ('02_전체 병합·약한 비화음 제거', '52_All_merge_weak_off_chord.mid')}
REVIEW_MANIFEST = ROOT / 'review_manifest.tsv'
DISPLAY = dict(csv.reader(REVIEW_MANIFEST.open(encoding='utf-8-sig'), delimiter='\t')) if REVIEW_MANIFEST.is_file() else {}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def copy_verified(source: Path, target: Path, expected: str) -> None:
    if sha256(source) != expected or source.read_bytes()[:4] != b'MThd':
        raise ValueError(f'Source MIDI mismatch: {source}')
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and sha256(target) != expected:
        raise FileExistsError(f'Different output exists: {target}')
    if not target.exists():
        shutil.copy2(source, target)
    if sha256(target) != expected:
        raise ValueError(f'Copied MIDI mismatch: {target}')


def main() -> None:
    with (ROOT / 'core_manifest.tsv').open(encoding='utf-8-sig', newline='') as stream:
        songs = list(csv.reader(stream, delimiter='\t'))
    if not songs:
        raise ValueError('Expected a nonempty core manifest')
    with (REVIEW / 'INDEX.csv').open(encoding='utf-8-sig', newline='') as stream:
        existing = list(csv.DictReader(stream))
    index = {(row['song'], row['experiment_file']): row for row in existing}
    if len(index) != len(existing):
        raise ValueError('Duplicate review index')
    rows = []
    for folder, song, title in songs:
        status = json.loads((REMOTE / folder / song / 'status.json').read_text(encoding='utf-8'))
        if status['status'] != 'complete' or status['title'] != title:
            raise ValueError(f'Incomplete GPU result: {title}')
        previous = json.loads((OLD / folder / song / 'duration_priority_status.json').read_text(encoding='utf-8'))
        row = {'title': title, 'old_all_merge_notes': previous['notes_out']}
        for name, (directory, review_name) in VARIANTS.items():
            info = status['variants'][name]
            source = REMOTE / folder / song / f'{name}.mid'
            target = DEST / directory / f'{title}.mid'
            copy_verified(source, target, info['sha256'])
            row[f'{name}_notes'] = info['notes_out']
            row[f'{name}_sha256'] = info['sha256']
            if title in DISPLAY:
                display = DISPLAY[title]
                review_target = REVIEW / display / review_name
                copy_verified(source, review_target, info['sha256'])
                index[(display, review_name)] = {
                    'song': display, 'experiment_file': review_name,
                    'source_relative_to_workspace': str(source.relative_to(ROOT.parent)),
                    'copy_relative_to_review_folder': str(review_target.relative_to(REVIEW)),
                    'sha256': info['sha256'], 'bytes': str(review_target.stat().st_size)}
        rows.append(row)
    with (ROOT / 'comparison.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    fields = ('song', 'experiment_file', 'source_relative_to_workspace',
              'copy_relative_to_review_folder', 'sha256', 'bytes')
    with (REVIEW / 'INDEX.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(index[key] for key in sorted(index))
    print('Verified MIDI and review copies')


if __name__ == '__main__':
    main()
