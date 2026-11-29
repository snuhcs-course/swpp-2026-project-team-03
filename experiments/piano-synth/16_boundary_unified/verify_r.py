"""Verify corrected R output hashes and copy 24 named MIDI plus four comparisons."""
from __future__ import annotations

import csv
import hashlib
import json
import shutil
from pathlib import Path

ROOT=Path(__file__).resolve().parent
REMOTE=ROOT/'remote_R'
DEST=ROOT/'곡명별 MIDI'/'00_R·공통 경계 수정'
REVIEW=ROOT.parent/'rocky-piano-synth-4song-comparison'
DISPLAY={
    'DAY6_예뻤어':'DAY6 - 예뻤어',
    'back number_Heroine':'back number - Heroine',
    'My Chemical Romance_Welcome to the Black Parade':'My Chemical Romance - Welcome to the Black Parade',
    '실리카겔_Big Void':'실리카겔 - Big Void',
}
REVIEW_NAME='45_R_Unified_boundary.mid'


def sha256(path:Path)->str:
    digest=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):
            digest.update(block)
    return digest.hexdigest()


def copy_verified(source:Path,target:Path,expected:str)->None:
    if sha256(source)!=expected or source.read_bytes()[:4]!=b'MThd':
        raise ValueError(f'Source mismatch: {source}')
    target.parent.mkdir(parents=True,exist_ok=True)
    if target.exists():
        if sha256(target)!=expected:
            raise FileExistsError(f'Existing output differs: {target}')
    else:
        shutil.copy2(source,target)
    if sha256(target)!=expected:
        raise ValueError(f'Copy mismatch: {target}')


def main()->None:
    with (ROOT/'core_manifest.tsv').open(encoding='utf-8-sig',newline='') as stream:
        songs=list(csv.reader(stream,delimiter='\t'))
    if len(songs)!=24:raise ValueError('Expected 24 core songs')
    with (REVIEW/'INDEX.csv').open(encoding='utf-8-sig',newline='') as stream:
        existing=list(csv.DictReader(stream))
    index={(row['song'],row['experiment_file']):row for row in existing}
    if len(index)!=len(existing):raise ValueError('Duplicate review index')
    rows=[];notes=0
    for folder,song,title in songs:
        status=json.loads((REMOTE/folder/song/'status.json').read_text(encoding='utf-8'))
        if status['status']!='complete':raise ValueError(f'Incomplete R: {title}')
        info=status['variants']['R']
        source=REMOTE/folder/song/'R.mid'
        target=DEST/f'{title}.mid'
        copy_verified(source,target,info['sha256'])
        notes+=info['notes_out']
        rows.append((title,str(target.relative_to(ROOT)),info['sha256'],info['notes_out']))
        if title in DISPLAY:
            display=DISPLAY[title]
            review_target=REVIEW/display/REVIEW_NAME
            copy_verified(source,review_target,info['sha256'])
            index[(display,REVIEW_NAME)]={
                'song':display,'experiment_file':REVIEW_NAME,
                'source_relative_to_workspace':str(source.relative_to(ROOT.parent)),
                'copy_relative_to_review_folder':str(review_target.relative_to(REVIEW)),
                'sha256':info['sha256'],'bytes':str(review_target.stat().st_size),
            }
    with (ROOT/'곡명별 R MIDI 목록.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.writer(stream)
        writer.writerow(('display_title','local_path','sha256','notes'))
        writer.writerows(rows)
    fields=('song','experiment_file','source_relative_to_workspace',
            'copy_relative_to_review_folder','sha256','bytes')
    with (REVIEW/'INDEX.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=fields)
        writer.writeheader()
        writer.writerows(index[key] for key in sorted(index))
    print(f'Verified 24 R MIDI, notes={notes}; copied 4 review MIDI')


if __name__=='__main__':main()
