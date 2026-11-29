"""Read-only R main-selection audit; injected module sources are held in memory."""
import glob
import json
import os
import pretty_midi

ROOT='/work/core_latent_parts_v2_20261127'
SOURCE='/work/drum_sync_priority_20261125/transcription'
R_SOURCE='/work/core_riff_continuity_20261126'


def compute(core,bar_base,riff,rel):
    folder=os.path.join(SOURCE,rel)
    status=json.load(open(os.path.join(folder,'status.json')))
    raw=core.piano_group(pretty_midi.PrettyMIDI(os.path.join(folder,'raw.mid')))
    aligned=core.piano_group(pretty_midi.PrettyMIDI(os.path.join(folder,'aligned.mid')))
    coverage,_=core.base.raw_coverage(raw,float(status['duration_sec']))
    beat=60.0/float(aligned.get_tempo_changes()[1][0])
    core.isolated_short_bursts(aligned,beat)
    premerged=riff.premerged_notes(aligned,coverage)
    cleaned,_=bar_base.clean_by_program(aligned,coverage)
    bounds,bars=bar_base.segment_bars(aligned,cleaned)
    _,baseline=core.main_selection(bounds,bars,coverage)
    inverse={v:k for k,v in core.LABEL.items()}
    old_choice={int(k)-1:inverse[v] for k,v in baseline.items()}
    features_trans=riff.collect_features(aligned,premerged,bounds,beat,'transposed')
    features_exact=riff.collect_features(aligned,premerged,bounds,beat,'exact_pitch')
    gate=riff.riff_candidates(features_trans['features'],old_choice,bars)
    allowed={bar:set(by_program) for bar,by_program in bars.items()}
    S=riff.select_sequence(riff.baseline_scores(bars,coverage),allowed,0.10,0.10)
    gated={bar:{S[bar]}|gate.get(bar,set()) for bar in allowed}
    R=riff.select_sequence(riff.local_scores(bars,coverage,features_exact['features'],True),
                           gated,0.10,0.10)
    return (baseline,{str(bar+1):core.LABEL[program] for bar,program in R.items()},
            gate,sum(item.repeated for item in cleaned))


def repeated_ids_tolerant(notes,beat):
    from collections import defaultdict
    by_pitch=defaultdict(list)
    for note in notes:by_pitch[note.pitch].append(note)
    marked=set()
    for group in by_pitch.values():
        group.sort(key=lambda n:n.start)
        for i in range(len(group)-2):
            a,b,c=group[i:i+3]
            gaps=(b.start-a.start,c.start-b.start)
            if (all(.375*beat-1e-6<=gap<=2*beat+1e-6 for gap in gaps)
                    and c.start-a.start<=4*beat+1e-6):
                marked.update((id(a),id(b),id(c)))
    return marked


def main():
    paths=glob.glob(ROOT+'/*/*/status.json')
    old_core,old_bar,old_riff=make_version('old')
    old={}
    for path in paths:
        rel=os.path.relpath(os.path.dirname(path),ROOT)
        old[rel]=compute(old_core,old_bar,old_riff,rel)
    fixed_core,fixed_bar,fixed_riff=make_version('fixed')
    baseline_changed=R_changed=gate_changed=gate_value_changed=old_mismatch=0
    rows=[]
    fixed={}
    for path in paths:
        rel=os.path.relpath(os.path.dirname(path),ROOT)
        new=compute(fixed_core,fixed_bar,fixed_riff,rel)
        fixed[rel]=new
        prior=old[rel]
        stored=json.load(open(os.path.join(R_SOURCE,rel,'status.json')))
        stored_R=stored['variants']['R']['main_by_bar']
        mismatch=sum(v!=stored_R.get(k) for k,v in prior[1].items())
        b=sum(v!=new[0].get(k) for k,v in prior[0].items())
        r=sum(v!=new[1].get(k) for k,v in prior[1].items())
        g=len(prior[2].keys()^new[2].keys())
        gate_values=[bar+1 for bar in prior[2].keys()|new[2].keys()
                     if prior[2].get(bar)!=new[2].get(bar)]
        old_mismatch+=mismatch;baseline_changed+=b;R_changed+=r;gate_changed+=g
        gate_value_changed+=len(gate_values)
        if mismatch or b or r or gate_values:
            main_bars=[int(k) for k,v in prior[1].items() if v!=new[1].get(k)]
            gate_bars=[bar+1 for bar in prior[2].keys()^new[2].keys()]
            rows.append((rel,mismatch,b,r,g,main_bars,gate_bars,sorted(gate_values)))
    print('TOTAL songs',len(paths),'old_R_vs_stored_mismatch',old_mismatch,
          'baseline_main_bars_changed',baseline_changed,'R_main_bars_changed',R_changed,
          'riff_gate_presence_changed',gate_changed,
          'riff_gate_values_changed',gate_value_changed)
    for row in sorted(rows):print(*row)
    fixed_core.base.repeated_ids=repeated_ids_tolerant
    repeat_changed=repeat_R_changed=0
    repeat_rows=[]
    for path in paths:
        rel=os.path.relpath(os.path.dirname(path),ROOT)
        new=compute(fixed_core,fixed_bar,fixed_riff,rel)
        prior=fixed[rel]
        repeat_changed+=new[3]-prior[3]
        diff=sum(value!=new[1].get(bar) for bar,value in prior[1].items())
        repeat_R_changed+=diff
        if new[3]!=prior[3] or diff:
            main_bars=[int(k) for k,v in prior[1].items() if v!=new[1].get(k)]
            repeat_rows.append((rel,new[3]-prior[3],diff,main_bars))
    print('REPEAT_TOLERANCE newly_flagged_clean_notes',repeat_changed,
          'R_main_bars_changed',repeat_R_changed,'songs_changed',len(repeat_rows))
    for row in sorted(repeat_rows):print(*row)


if __name__=='__main__':main()
