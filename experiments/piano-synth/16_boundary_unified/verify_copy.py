"""Verify GPU05 hashes and copy 24-song MIDI into named local folders."""
from __future__ import annotations

import csv
import hashlib
import json
import shutil
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REMOTE = ROOT / 'remote'
DEST = ROOT / '곡명별 MIDI'
REVIEW = ROOT.parent / 'rocky-piano-synth-4song-comparison'
VARIANTS = {
    'A_all_labels': ('46_All_labels_unified_boundary', '01_라벨 무시·공통 경계 수정'),
    'B_midi_parts': ('47_MIDI_parts_unified_boundary', '02_MIDI 파트 복원·공통 경계 수정'),
    'C_audio_parts': ('48_Audio_parts_unified_boundary', '03_음향 보조·공통 경계 수정'),
    'D_no_part_penalty': ('49_No_penalty_unified_boundary', '04_파트 벌점 제거·공통 경계 수정'),
}
DISPLAY = {
    'DAY6_예뻤어': 'DAY6 - 예뻤어',
    'back number_Heroine': 'back number - Heroine',
    'My Chemical Romance_Welcome to the Black Parade': 'My Chemical Romance - Welcome to the Black Parade',
    '실리카겔_Big Void': '실리카겔 - Big Void',
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def copy_verified(source: Path, target: Path, expected: str) -> None:
    if sha256(source) != expected or source.read_bytes()[:4] != b'MThd':
        raise ValueError(f'Bad source MIDI: {source}')
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        if sha256(target) != expected:
            raise FileExistsError(f'Existing copy differs: {target}')
    else:
        shutil.copy2(source, target)
    if sha256(target) != expected:
        raise ValueError(f'Bad copy: {target}')


def main() -> None:
    with (ROOT/'core_manifest.tsv').open(encoding='utf-8-sig', newline='') as stream:
        songs = list(csv.reader(stream, delimiter='\t'))
    if len(songs) != 24 or len({row[2] for row in songs}) != 24:
        raise ValueError('Expected 24 unique core titles')
    index = REVIEW/'INDEX.csv'
    with index.open(encoding='utf-8-sig', newline='') as stream:
        existing = list(csv.DictReader(stream))
    by_key = {(row['song'], row['experiment_file']):row for row in existing}
    if len(by_key) != len(existing):
        raise ValueError('Duplicate review index')
    rows=[]
    totals=Counter()
    for folder,song,title in songs:
        folder_source=REMOTE/folder/song
        status=json.loads((folder_source/'status.json').read_text(encoding='utf-8'))
        if status['status'] != 'complete' or set(status['variants']) != set(VARIANTS):
            raise ValueError(f'Incomplete song: {title}')
        for variant,(number,subfolder) in VARIANTS.items():
            info=status['variants'][variant]
            source=folder_source/f'{variant}.mid'
            target=DEST/subfolder/f'{title}.mid'
            copy_verified(source,target,info['sha256'])
            totals[variant]+=info['notes_out']
            rows.append((title,variant,str(target.relative_to(ROOT)),info['sha256'],
                         info['notes_out'],info['added_notes'],info['selected_fragments']))
            if title in DISPLAY:
                display=DISPLAY[title]
                file_name=f'{number}.mid'
                review_target=REVIEW/display/file_name
                copy_verified(source,review_target,info['sha256'])
                by_key[(display,file_name)]={
                    'song':display,'experiment_file':file_name,
                    'source_relative_to_workspace':str(source.relative_to(ROOT.parent)),
                    'copy_relative_to_review_folder':str(review_target.relative_to(REVIEW)),
                    'sha256':info['sha256'],'bytes':str(review_target.stat().st_size),
                }
    with (ROOT/'곡명별 MIDI 목록.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.writer(stream)
        writer.writerow(('display_title','variant','local_path','sha256','notes','added_vs_R','selected_fragments'))
        writer.writerows(rows)
    fields=('song','experiment_file','source_relative_to_workspace',
            'copy_relative_to_review_folder','sha256','bytes')
    with index.open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=fields)
        writer.writeheader()
        writer.writerows(by_key[key] for key in sorted(by_key))
    print('Verified 96 MIDI, copied 96 named MIDI and 16 four-song comparison MIDI')
    print(dict(totals))


if __name__=='__main__': main()
