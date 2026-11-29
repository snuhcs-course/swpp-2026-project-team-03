"""GPU05: connect short phrases across MuScriptor labels and arrange the core dataset."""
from __future__ import annotations

import argparse
import bisect
import copy
import csv
import json
import math
import traceback
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pretty_midi
import soundfile as sf

import core_base as core
import onset_base as onset
import riff_base as riff

base = core.base
SOURCE = Path('/work/drum_sync_priority_20261125/transcription')
R_SOURCE = Path('/work/core_riff_boundary_unified_20261127')
STEMS = Path('/work/piano_other_20261123/results')
LIVE_STEMS = Path('/work/live_duration_priority_20261125/stems')
OUT = Path('/work/core_latent_parts_boundary_unified_20261127')
MANIFEST = Path('/experiment/core_manifest.tsv')
VARIANTS = ('A_all_labels', 'B_midi_parts', 'C_audio_parts', 'D_no_part_penalty')


@dataclass
class RankedNote:
    note: pretty_midi.Note
    program: int
    value: float
    reference: bool = False
    active: bool = False

    @property
    def score(self):
        return (1000.0 if self.reference else self.value) + 0.005 * self.active


@dataclass
class Fragment:
    bar: int
    program: int
    notes: list
    ticks: tuple[int, ...]
    pitch: float
    first_pitch: int
    last_pitch: int
    first_time: float
    last_time: float
    sounding: float
    repeated: float


def load_parts(folder, song):
    source = SOURCE / folder / song
    state = json.loads((source / 'status.json').read_text(encoding='utf-8'))
    if state['status'] != 'complete':
        raise ValueError('Incomplete transcription')
    raw = core.piano_group(pretty_midi.PrettyMIDI(str(source / 'raw.mid')))
    aligned = core.piano_group(pretty_midi.PrettyMIDI(str(source / 'aligned.mid')))
    coverage, coverage_stats = base.raw_coverage(raw, float(state['duration_sec']))
    beat = 60.0 / float(aligned.get_tempo_changes()[1][0])
    isolated = core.isolated_short_bursts(aligned, beat)
    premerged = riff.premerged_notes(aligned, coverage)
    cleaned, cleaning = core.bar_base.clean_by_program(aligned, coverage)
    bounds, bars = core.bar_base.segment_bars(aligned, cleaned)
    rfolder = R_SOURCE / folder / song
    rstate = json.loads((rfolder / 'status.json').read_text(encoding='utf-8'))
    reference_path = rfolder / 'R.mid'
    if rstate['status'] != 'complete' or base.sha256(reference_path) != rstate['variants']['R']['sha256']:
        raise ValueError('R reference hash or status mismatch')
    reference = pretty_midi.PrettyMIDI(str(reference_path))
    if len(reference.instruments) != 1:
        raise ValueError('Expected one R keyboard track')
    inverse = {v:k for k,v in core.LABEL.items()}
    main = {int(k)-1:inverse[v] for k,v in rstate['variants']['R']['main_by_bar'].items()}
    if set(main) != set(bars):
        raise ValueError('R bars differ from aligned input')
    gate = {int(k)-1 for k in rstate['riff_candidates_by_bar']}
    exact = copy.deepcopy(cleaned)
    onset.melody_motifs.mark_motifs(exact, aligned, beat, 'exact_pitch')
    _, exact_bars = core.bar_base.segment_bars(aligned, exact)
    mixed = {bar:exact_bars[bar] if bar in gate else bars[bar] for bar in bars}
    return dict(source=source, aligned=aligned, coverage=coverage, beat=beat,
                coverage_stats=coverage_stats, isolated=isolated, cleaning=cleaning,
                bounds=bounds, bars=mixed, main=main, reference=reference,
                reference_path=reference_path, rstate_path=rfolder/'status.json')


def fragments_of(parts):
    result = {}
    pm,beat = parts['aligned'],parts['beat']
    for bar,by_program in parts['bars'].items():
        for program,entries in by_program.items():
            notes = [x for x,begins in entries if begins]
            if not notes: continue
            by_tick = defaultdict(list)
            for item in notes:
                by_tick[pm.time_to_tick(item.note.start)].append(item)
            ticks = sorted(by_tick)
            line = [max(by_tick[t], key=lambda x:x.note.pitch) for t in ticks]
            result[(bar,program)] = Fragment(
                bar,program,notes,tuple(ticks),
                sum(x.note.pitch for x in line)/len(line),
                line[0].note.pitch,line[-1].note.pitch,
                line[0].note.start,line[-1].note.start,
                base.union_seconds([x.note for x in notes])/beat,
                sum(bool(x.repeated) for x in notes)/len(notes))
    return result


def connection(a,b,beat):
    if a.bar == b.bar:
        common = len(set(a.ticks)&set(b.ticks))/max(1,min(len(a.ticks),len(b.ticks)))
        register = max(0.0,1.0-abs(a.pitch-b.pitch)/18.0)
        separate = a.last_time < b.first_time or b.last_time < a.first_time
        return max(0.55*common*register,0.42*register if separate else 0.0)
    if abs(a.bar-b.bar)>1: return 0.0
    left,right = (a,b) if a.bar<b.bar else (b,a)
    gap = (right.first_time-left.last_time)/beat
    motion = abs(right.first_pitch-left.last_pitch)
    return (max(0.0,1.0-abs(gap-1.0)/4.0)*max(0.0,1.0-motion/13.0)
            +(0.25 if a.program==b.program else 0.0))


def window_groups(nodes,beat,penalize):
    parent=list(range(len(nodes)))
    def find(x):
        while parent[x]!=x:
            parent[x]=parent[parent[x]]; x=parent[x]
        return x
    for i,a in enumerate(nodes):
        for j in range(i+1,len(nodes)):
            b=nodes[j]
            strength=connection(a,b,beat)
            if strength >= (0.42 if a.bar==b.bar else 0.55):
                parent[find(j)]=find(i)
    groups=defaultdict(list)
    for i,node in enumerate(nodes): groups[find(i)].append(node)
    assignments,scores={},{}
    for root,group in groups.items():
        bars={f.bar for f in group}; programs={f.program for f in group}
        onsets=sum(len(f.ticks) for f in group)
        repeat=sum(f.repeated*len(f.ticks) for f in group)/max(1,onsets)
        sustain=sum(min(f.sounding,4) for f in group)
        score=(0.24*min(1,len(bars)/2)+0.22*min(1,onsets/6)
               +0.20*min(1,sustain/5)+0.20*repeat
               +0.14*min(1,(len(programs)-1)/2))
        if penalize: score-=0.10
        scores[root]=score
        for f in group: assignments[(f.bar,f.program)]=root
    return assignments,scores


def select_groups(parts,fragments,variant):
    if variant=='A_all_labels':
        return {key:1.0 for key in fragments},{'groups_by_window':{},'selected_by_window':{}}
    selected={}; detail={'groups_by_window':{},'selected_by_window':{}}
    for first in range(0,len(parts['bounds'])-1,4):
        nodes=[f for f in fragments.values() if first<=f.bar<first+4]
        if not nodes: continue
        assignment,scores=window_groups(nodes,parts['beat'],variant!='D_no_part_penalty')
        anchored={assignment[(f.bar,f.program)] for f in nodes
                  if f.program==parts['main'].get(f.bar)}
        chosen={root for root,score in scores.items()
                if root in anchored or score>=(0.30 if variant=='D_no_part_penalty' else 0.35)}
        detail['groups_by_window'][str(first//4+1)]=len(scores)
        detail['selected_by_window'][str(first//4+1)]=len(chosen)
        for f in nodes:
            root=assignment[(f.bar,f.program)]
            if root in chosen: selected[(f.bar,f.program)]=scores[root]
    return selected,detail


def stem_paths(folder,song):
    if folder=='live':
        root=LIVE_STEMS/song
        return root/'piano.wav',root/'other.wav'
    root=STEMS/folder
    return root/f'{song}__piano.wav',root/f'{song}__other.wav'


def load_audio(folder,song):
    paths=stem_paths(folder,song)
    if not all(x.is_file() for x in paths): raise FileNotFoundError(paths)
    buffers=[]; rate=None
    for path in paths:
        data,new_rate=sf.read(path,dtype='float32',always_2d=True)
        if rate is not None and rate!=new_rate: raise ValueError('Stem sample rate mismatch')
        rate=new_rate; buffers.append(data.mean(axis=1))
    signal=np.zeros(max(len(x) for x in buffers),dtype=np.float32)
    for buf in buffers: signal[:len(buf)]+=buf
    return signal,rate


def onset_audio_score(signal,rate,note):
    """Pitch-specific attack evidence, not a classifier of acoustic instruments."""
    length=max(512,int(0.08*rate)); at=int(note.start*rate)
    if at<length or at+length+int(0.015*rate)>=len(signal): return 0.0
    old=signal[at-length:at]; new=signal[at+int(0.015*rate):at+int(0.015*rate)+length]
    win=np.hanning(length)
    before=np.abs(np.fft.rfft(old*win)); after=np.abs(np.fft.rfft(new*win))
    hz=pretty_midi.note_number_to_hz(note.pitch); ratios=[]
    for harmonic in (1,2,3):
        index=round(hz*harmonic*length/rate)
        if 2<=index<len(before)-2:
            ratios.append((after[index-1:index+2].max()+1e-7)/
                          (before[index-1:index+2].max()+1e-7))
    return max(0.0,min(1.0,math.log(max(ratios))/math.log(4.0))) if ratios else 0.0


def chord_score(note,bar,chords,reference,beat):
    templates=chords.get(bar,())
    score=(0.12 if any(note.pitch%12 in c for c in templates) else -0.08) if templates else 0.0
    clash=0
    for main in reference:
        if (min(main.end,note.end)-max(main.start,note.start)>=0.5*beat
                and abs(main.pitch-note.pitch)%12 in (1,6,11)):
            clash+=1
            if clash==2: break
    return score-0.11*clash


def arrange(parts,fragments,variant,signal=None,rate=0):
    selected,detail=select_groups(parts,fragments,variant)
    ref_notes=parts['reference'].instruments[0].notes
    reference=[RankedNote(copy.deepcopy(n),0,0.0,True) for n in ref_notes]
    chords,_=onset.infer_chords(reference,parts['bounds'],parts['beat'])
    candidates=[]; rejected=Counter(); evidence=[]
    for (bar,program),frag in sorted(fragments.items()):
        if (bar,program) not in selected: continue
        for tagged in frag.notes:
            note=tagged.note
            if any(r.pitch==note.pitch and r.start<note.end-1e-9
                   and note.start<r.end-1e-9 for r in ref_notes):
                rejected['duplicate_R_pitch']+=1; continue
            audio=onset_audio_score(signal,rate,note) if signal is not None else 0.0
            score=(0.25+0.30*selected[(bar,program)]
                   +0.18*min(1.0,parts['coverage'].get(program,0))
                   +0.17*bool(tagged.repeated)
                   +chord_score(note,bar,chords,ref_notes,parts['beat'])+0.22*audio)
            if variant!='A_all_labels' and score<0.37:
                rejected['weak_evidence']+=1; continue
            candidates.append(RankedNote(copy.deepcopy(note),program,score))
            evidence.append({'bar':bar+1,'label':core.LABEL[program],
                             'pitch':note.pitch,'start_tick':parts['aligned'].time_to_tick(note.start),
                             'end_tick':parts['aligned'].time_to_tick(note.end),
                             'score':round(score,4),'audio':round(audio,4)})
    candidates.sort(key=lambda x:(-x.score,x.note.start,x.note.pitch))
    accepted=[]
    for item in candidates:
        n=item.note
        if any(x.note.pitch==n.pitch and x.note.start<n.end-1e-9
               and n.start<x.note.end-1e-9 for x in accepted):
            rejected['duplicate_added_pitch']+=1
        else: accepted.append(item)
    reduced,reduction=base.reduce_notes(reference+accepted)
    original={(n.pitch,parts['aligned'].time_to_tick(n.start)) for n in ref_notes}
    output={(x.note.pitch,parts['aligned'].time_to_tick(x.note.start)) for x in reduced}
    if not original<=output: raise ValueError(f'R onsets lost: {len(original-output)}')
    detail.update(candidate_fragments=len(fragments),selected_fragments=len(selected),
                  candidate_notes=len(candidates),accepted_notes=len(accepted),
                  reference_notes=len(reference),added_notes=sum(not x.reference for x in reduced),
                  rejected=dict(rejected),reduction=reduction,evidence=evidence)
    return reduced,detail


def process(index,folder,song,title):
    target=OUT/folder/song
    record={'index':index,'folder':folder,'song':song,'title':title,'status':'started'}
    try:
        parts=load_parts(folder,song); fragments=fragments_of(parts)
        record.update(raw_sha256=base.sha256(parts['source']/'raw.mid'),
                      aligned_sha256=base.sha256(parts['source']/'aligned.mid'),
                      r_sha256=base.sha256(parts['reference_path']),
                      r_status_sha256=base.sha256(parts['rstate_path']),
                      isolated_filter=parts['isolated'],cleaning=parts['cleaning'],
                      coverage=parts['coverage_stats'],variants={})
        for variant in VARIANTS:
            signal=None; rate=0
            if variant=='C_audio_parts':
                signal,rate=load_audio(folder,song)
                record['audio_sha256']=[base.sha256(p) for p in stem_paths(folder,song)]
            notes,stats=arrange(parts,fragments,variant,signal,rate)
            result=core.write_midi(parts['aligned'],notes,target/f'{variant}.mid')
            record['variants'][variant]={**stats,**result}
            del signal
        record['status']='complete'
    except Exception as exc:
        record.update(status='error',error=f'{type(exc).__name__}: {exc}',
                      traceback=traceback.format_exc())
    base.atomic_json(target/'status.json',riff.json_safe(record))
    return record


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--start',type=int,required=True)
    parser.add_argument('--end',type=int,required=True)
    args=parser.parse_args()
    with MANIFEST.open(encoding='utf-8-sig',newline='') as stream:
        manifest=list(csv.reader(stream,delimiter='\t'))
    if not manifest or not (1 <= args.start <= args.end <= len(manifest)):
        raise ValueError('Expected a nonempty manifest and valid range')
    failed=0
    for index in range(args.start,args.end+1):
        folder,song,title=manifest[index-1]
        status=OUT/folder/song/'status.json'
        if status.is_file() and json.loads(status.read_text(encoding='utf-8'))['status']=='complete':
            print(f'{index} already complete',flush=True); continue
        result=process(index,folder,song,title)
        print(f"{index} {title}: {result['status']}",flush=True)
        failed+=result['status']!='complete'
    if failed: raise SystemExit(1)


if __name__=='__main__': main()
