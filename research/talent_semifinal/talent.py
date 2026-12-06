import json, math, time, runpy
from pathlib import Path
M=60000
VERSION='talent_semifinal_1.0'
def select(state, events, now):
    events=list(events)
    if len({(g,t) for g,t,p in events})!=len(events): raise ValueError('duplicate source identity')
    incoming={f'{g}:{t}' for g,t,p in events}
    if set(state['events'])-incoming: raise ValueError('source candidate disappeared')
    for group,t,price in sorted(events,key=lambda x:x[1]):
        if t<=state['activation'] or t>now: continue
        key=f'{group}:{t}'
        if key in state['events']:
            if state['events'][key]['price'] != price: raise ValueError('source candidate changed: '+key)
            continue
        if group not in ('V1','C') or not math.isfinite(price) or price<=0: raise ValueError('invalid candidate')
        prior=[x for x in state['events'].values() if x['group']==group and x['decision']=='ACCEPT']
        decision='ACCEPT' if not prior or t>=max(x['target'] for x in prior) else ('SKIP_LATE_DISCOVERY' if t<max(x['t'] for x in prior) else 'SKIP_OVERLAP')
        state['events'][key]=dict(group=group,t=t,target=t+30*M,d=1 if group=='V1' else -1,price=price,decision=decision,first_seen=now,capture_status='EXPIRED' if now>=t+30*M else 'LIVE_WINDOW',result='PENDING' if decision=='ACCEPT' else 'SKIPPED')
    return state

def evaluate(state,bars,now):
    for x in state['events'].values():
        if 'endpoint_close' in x:
            k=((x['target']+M-1)//M)*M-M
            if k not in bars or bars[k][2]!=x['endpoint_close']:
                issue=dict(error='ENDPOINT_CHANGED_OR_MISSING',group=x['group'],t=x['t'])
                if issue not in state.setdefault('integrity',[]): state['integrity'].append(issue)
    for x in state['events'].values():
        if x['result'] not in ('PENDING','MISSING_ENDPOINT'): continue
        end=((x['target']+M-1)//M)*M
        if end>now: continue
        if end-M not in bars: x['result']='MISSING_ENDPOINT'; continue
        ret=100*x['d']*(bars[end-M][2]/x['price']-1)
        x['endpoint_close']=bars[end-M][2]
        x.update(control_opposite_net=-ret-.1, result='HIT' if ret>.05 else 'MISS' if ret<-.05 else 'FLAT',ret=ret,net=ret-.1)
    for x in state['events'].values():
        if x['result'] not in ('HIT','MISS','FLAT'): continue
        keys=list(range(((x['t']+M-1)//M)*M,x['target']-M+1,M))
        if not keys or any(k not in bars for k in keys):
            x['path']='MISSING_PATH'; continue
        fav=[]; adv=[]; path='NONE'
        for k in keys:
            hi,lo,_=bars[k]; p=x['price']
            f=100*(hi/p-1 if x['d']==1 else 1-lo/p)
            a=100*(1-lo/p if x['d']==1 else hi/p-1)
            fav.append(f); adv.append(a)
            if path=='NONE' and (f>=.3 or a>=.3):
                path='BOTH_UNKNOWN' if f>=.3 and a>=.3 else 'TARGET_FIRST' if f>=.3 else 'REVERSE_FIRST'
        x.update(path=path,mfe=max(0,*fav),mae=max(0,*adv))
    return state

def visibility_proxy(state,bars,now):
    # First confirmed close at or after local discovery; never reset target.
    for x in state['events'].values():
        if x['decision']!='ACCEPT': continue
        start=((x['first_seen']+M-1)//M)*M
        end=((x['target']+M-1)//M)*M
        x['discovery_lag_seconds']=(x['first_seen']-x['t'])/1000
        if x['first_seen']>=x['target'] or start>=end: x['proxy_status']='NO_REMAINING_WINDOW'; continue
        if now<end: x['proxy_status']='PENDING'; continue
        if start-M not in bars or end-M not in bars:
            x['proxy_status']='MISSING'; continue
        entry=bars[start-M][2]; exit=bars[end-M][2]
        if not all(math.isfinite(v) and v>0 for v in (entry,exit)):
            x['proxy_status']='INVALID'; continue
        x.update(proxy_status='COMPLETE',proxy_entry_close_ms=start,proxy_net=100*x['d']*(exit/entry-1)-.1)
    return state

def checkpoint(state,g):
    rows=sorted((x for x in state['events'].values() if x['group']==g and x['decision']=='ACCEPT'),key=lambda x:x['t'])
    prefix=[]; n=0
    for x in rows:
        prefix.append(x); n+=x['result'] in ('HIT','MISS')
        if n==20: break
    valid=[x for x in prefix if x['result'] in ('HIT','MISS','FLAT')]
    h=sum(x['result']=='HIT' for x in prefix)
    net=sum(x['net'] for x in valid)/len(valid) if valid else None
    opposite=sum(-x['ret']-.1 for x in valid)/len(valid) if valid else None
    complete=len(valid)==len(prefix) and all(x.get('path') not in (None,'MISSING_PATH') for x in prefix)
    return dict(directional=n,hits=h,net=net,opposite_net=opposite,complete=complete,sample_gate=bool(n==20 and h>=13 and complete and net>0),promotion_authorized=False)

def market_control(bars, activation, cutoff, direction):
    start=((activation+30*M-1)//(30*M))*30*M
    values=[]; missing=0
    for t in range(start,cutoff-30*M+1,30*M):
        if t-M not in bars or t+29*M not in bars:
            missing+=1; continue
        values.append(100*direction*(bars[t+29*M][2]/bars[t-M][2]-1)-.1)
    return dict(n=len(values),missing=missing,mean_net=sum(values)/len(values) if values else None)

def persist(path,state):
    tmp=path.with_suffix('.tmp'); tmp.write_text(json.dumps(state,indent=2,allow_nan=False)); tmp.replace(path)

def prior_after_activation(rows,t,activation):
    current=[x for x in rows if x.get('observed_at_ms')==t and x.get('timestamps_valid')]
    if len(current)!=1: return False
    y=current[0]
    return any(x.get('anchor_prediction_time_ms')==y.get('anchor_prediction_time_ms') and x.get('slot')==y.get('slot')-1 and x.get('timestamps_valid') and x.get('rule_version')==y.get('rule_version') and x.get('candidate_score')==3 and x.get('candidate_signal')=='EARLY_UP' and x['observed_at_ms']>activation and 210000<=t-x['observed_at_ms']<=390000 for x in rows)

def main():
    root=Path('private-storage/research'); dst=root/'talent_semifinal_v1'; dst.mkdir(parents=True,exist_ok=True)
    path=dst/'state.json'; now=int(time.time()*1000)
    state=json.loads(path.read_text()) if path.exists() else dict(version=VERSION,activation=now,events={})
    if state['version']!=VERSION: raise ValueError('version')
    audit=runpy.run_path(str(root/'advantage_portfolio_v1/audit.py'))
    # Reuse frozen V1 candidate extractor, but require both observations after activation.
    v=audit['readrows']('v1_lifecycle_observations.jsonl')
    candidates,_=audit['candidates'](v,[],[])
    events=[('V1',x['t'],x['price']) for x in candidates if x['t']>state['activation'] and prior_after_activation(v,x['t'],state['activation'])]
    src=json.loads(Path('research/v1_adaptive_audit/state.json').read_text())
    if src['version']!='v1_adaptive_audit_1.0_frozen': raise ValueError('source version')
    for r in src['rows']:
        p=r.get('price'); t=r['time']; q=r.get('quote_time')
        if r.get('original_score') in (-1,0,1) and r.get('directions',{}).get('C_fast')==-1 and audit['positive'](p) and isinstance(q,int) and 0<=t-q<=90000: events.append(('C',t,p))
    import copy
    trial=copy.deepcopy(state)
    try:
        select(trial,events,now)
    except ValueError as exc:
        state.setdefault('integrity',[]).append(dict(time=now,error=str(exc)))
        persist(path,state)
        raise
    state=trial
    bars={int(k):v for k,v in json.loads((root/'advantage_portfolio_v1/minute_cache.json').read_text()).items()}
    evaluate(state,bars,now)
    visibility_proxy(state,bars,now)
    for g in ('V1','C'):
        rows=sorted((x for x in state['events'].values() if x['group']==g and x['decision']=='ACCEPT'),key=lambda x:x['t']); prefix=[]; n=0
        for x in rows:
            prefix.append(x); n+=x['result'] in ('HIT','MISS')
            if n==20: break
        h=sum(x['result']=='HIT' for x in prefix); valid=[x for x in prefix if 'net' in x]; net=sum(x['net'] for x in valid)/len(valid) if valid else None
        print(g, 'HIT',h,'directional',n,'net',net,'sample_gate_only',n==20 and h>=13 and net>0 and all(x['result'] in ('HIT','MISS','FLAT') for x in prefix))
    state['checkpoint']={g:checkpoint(state,g) for g in ('V1','C')}
    for g,q in state['checkpoint'].items():
        rows=sorted((x for x in state['events'].values() if x['group']==g and x['decision']=='ACCEPT'),key=lambda x:x['t'])
        n=0; cutoff=now
        for x in rows:
            n+=x['result'] in ('HIT','MISS')
            if n==20: cutoff=x['target']; break
        q['market_control']=market_control(bars,state['activation'],cutoff,1 if g=='V1' else -1)
        q['integrity_clear']=not state.get('integrity')
        q['promotion_authorized']=False
    persist(path,state)
if __name__=='__main__': main()
