#!/usr/bin/env python3
"""WR60 independent local research candidate. No network, Telegram, trades or production writes."""
import argparse, bisect, collections, hashlib, json, math, os, re, time
from pathlib import Path
M=60_000; H=60*M; SCHEMA='wr60-forward-shadow-v1'
RULE=dict(v1_rule_version='1.0_restored_2026_11_24',cg2_rule_version='1.2',v1_state='EARLY_DOWN->UNCERTAIN:WITHDRAW_CANDIDATE',v1_max_age_min=5,quote_max_age_min=5,
          advanced_max_age_min=10,prior_cvd_min=30,spot_prior_max=0,spot_current_gt=0,futures_gt=0,
          one_first_qualifier_per_cycle=True,cooldown_min=60,horizon_min=60,
          flat_abs_pct=.05,cost_pct=.10,max_discovery_lag_min=10,prior_cg2_up_window_min=60,
          matching='latest currently visible V1 at-or-before CG2 observation, freeze first decision',
          novelty='diagnostic, no suppression of broad events')
def enc(x):return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def sha(x):return hashlib.sha256(x).hexdigest()
RULE_SHA=sha(enc(RULE))
def req(x,msg):
    if not x:raise ValueError(msg)
def finite(x):return isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x)
def stamp(x):return finite(x) and x>=0 and x==int(x)
def hex40(x):return isinstance(x,str) and re.fullmatch('[0-9a-f]{40}',x) is not None
def git_blob(raw):return hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\x00'+raw).hexdigest()
def simple(x):return x if finite(x) else None
def utc_now():return time.time_ns()//1_000_000
def snapshot(raw,meta,kind,now,allow_tail=False):
    req(isinstance(raw,bytes) and isinstance(meta,dict),'BAD_SNAPSHOT')
    req(meta.get('kind')==kind and hex40(meta.get('commit')) and hex40(meta.get('blob')),'BAD_PROVENANCE')
    seen=meta.get('read_ms');start=meta.get('first_line')
    req(stamp(seen) and seen<=now and stamp(start) and start>=1,'BAD_CAPTURE_CLOCK_OR_SCOPE')
    req(meta.get('sha256')==sha(raw),'CONTENT_HASH_MISMATCH')
    full=meta.get('scope')=='FULL' and start==1
    if full:req(git_blob(raw)==meta['blob'],'GIT_BLOB_MISMATCH')
    else:req(allow_tail and meta.get('scope')=='TAIL_READ_ONLY','FULL_SOURCE_REQUIRED')
    out=dict(kind=kind,commit=meta['commit'],blob=meta['blob'],read_ms=seen,scope=meta['scope'],
             first_line=start,bytes=len(raw),sha256=sha(raw))
    if kind=='alert':
        req(full,'FULL_ALERT_REQUIRED');j=json.loads(raw)
        req(isinstance(j,dict) and stamp(j.get('last_observed')) and j['last_observed']<=seen,'BAD_ALERT_WATERMARK')
        req(stamp(j.get('activated_at_ms')) and j['activated_at_ms']<=j['last_observed'],'BAD_ALERT_ACTIVATION')
        req(isinstance(j.get('events'),list),'BAD_ALERT_EVENTS')
        ids=set();events=[]
        for e in j['events']:
            req(isinstance(e,dict) and isinstance(e.get('id'),str) and e['id'] not in ids and
                stamp(e.get('observed_at_ms')) and e['observed_at_ms']<=j['last_observed'] and
                e.get('direction') in (-1,1) and not isinstance(e.get('direction'),bool),'BAD_ALERT_EVENT')
            ids.add(e['id']);events.append(dict(id=e['id'],t=e['observed_at_ms'],direction=e['direction']))
        out.update(last=j['last_observed'],activation=j['activated_at_ms'],events=events);return out
    ts=[];rows=[]
    for i,line in enumerate(raw.splitlines(keepends=True),start):
        req(line.strip(),'BLANK_SOURCE_LINE');j=json.loads(line)
        req(isinstance(j,dict),'BAD_SOURCE_ROW');t=j.get('observed_at_ms')
        req(stamp(t) and t<=seen,'SOURCE_TIME_INVALID')
        req(not ts or t>ts[-1],'SOURCE_NOT_STRICTLY_ORDERED')
        ts.append(t);rows.append(dict(t=t,line=i,sha256=sha(line.rstrip(b'\r\n')),j=j))
    req(rows,'EMPTY_SOURCE');out.update(rows=rows,times=ts,last=ts[-1],row_count=len(rows))
    return out
def capture_meta(s):return {k:v for k,v in s.items() if k not in ('rows','times','events')}
def provenance(s,r):
    return dict(commit=s['commit'],blob=s['blob'],line=r['line'],sha256=r['sha256'],
                t=r['t'],snapshot_read_ms=s['read_ms'])
def cg_fields(r):
    j=r['j'];c=j.get('candidate') or {};g=c.get('advanced_features') or {}
    return dict(t=r['t'],px=c.get('reference_price'),mt=c.get('reference_market_time_ms'),
        cy=g.get('cvd_period_start_ms'),adv=g.get('source_collected_at_ms'),spot=g.get('spot_imbalance'),
        fut=g.get('futures_imbalance'),version=j.get('rule_version'),candidate_version=c.get('rule_version'),usable=j.get('model_inputs_usable') is True)
def cg_bad(x):
    t=x['t']
    if x['version']!='1.2' or x['candidate_version']!='1.2':return 'CG2_RULE_VERSION'
    if not x['usable']:return 'CG2_UNUSABLE'
    if not all(finite(x[k]) for k in ['px','spot','fut']) or x['px']<=0:return 'CG2_BAD_FEATURE'
    if not all(stamp(x[k]) for k in ['mt','adv','cy']):return 'CG2_BAD_TIME'
    if x['mt']>t or x['adv']>t or x['cy']>t:return 'CG2_FUTURE_INPUT'
    if t-x['mt']>5*M:return 'CG2_STALE_QUOTE'
    if t-x['adv']>10*M:return 'CG2_STALE_ADVANCED'
    return None
def v1_bad(r,t):
    if r is None:return 'NO_V1_ASOF'
    if t-r['t']>5*M:return 'STALE_V1_ASOF'
    j=r['j'];x=j.get('candidate') or {}
    if j.get('rule_version')!='1.0_restored_2026_11_24':return 'V1_RULE_VERSION'
    if j.get('timestamps_valid') is not True or not stamp(j.get('ticker_time_ms')) or j['ticker_time_ms']>r['t'] or not finite(x.get('reference_price')) or x['reference_price']<=0:return 'V1_BAD_INPUT'
    if not (j.get('anchor_signal')=='EARLY_DOWN' and j.get('candidate_signal')=='UNCERTAIN' and j.get('observation_state')=='WITHDRAW_CANDIDATE'):return 'V1_NOT_DOWN_WITHDRAWAL'
    return None
def novelty(alert,t):
    if alert is None:return dict(status='UNKNOWN',reason='NO_ALERT_CAPTURE',prior=[])
    prior=[e for e in alert['events'] if e['direction']==1 and t-H<=e['t']<=t]
    if prior:return dict(status='PRIOR_UP_RECORDED',prior=prior,watermark=alert['last'],read_ms=alert['read_ms'],commit=alert['commit'])
    if alert['activation']>t-H or alert['last']<t:
        return dict(status='UNKNOWN',reason='ALERT_WINDOW_NOT_COVERED',prior=[],watermark=alert['last'],read_ms=alert['read_ms'])
    return dict(status='NO_RECORDED_UP_COVERED',prior=[],watermark=alert['last'],read_ms=alert['read_ms'],commit=alert['commit'])
def alert_integrity(alert,previous):
    # The mutable notification ledger may revise result fields, never identity/time/direction.
    if alert is None:return 'MISSING'
    old=(previous or {}).get('alert_index')
    if old is None:return 'FIRST_CAPTURE'
    new={e['id']:[e['t'],e['direction']] for e in alert['events']}
    if alert['last']<old['watermark'] or alert['activation']!=old['activation'] or any(new.get(k)!=v for k,v in old['events'].items()):
        return 'CONTINUITY_UNVERIFIED'
    return 'CONTINUOUS'
def scan(v,c,alert,activation,now,previous_opportunities=None):
    """Only first decision is taken. New snapshots may append V1 rows but cannot rewrite prior CG2 decisions."""
    old={o['t']:o for o in (previous_opportunities or [])}
    req(len(old)==len(previous_opportunities or []),'DUPLICATE_PREVIOUS_STATE')
    cycles={};used=set();last=None;out=[]
    for r in c['rows']:
        x=cg_fields(r);t=r['t'];cy=x['cy'];bad=cg_bad(x)
        p=cycles.get(cy-30*M) if stamp(cy) else None
        if t>activation:
            if t in old:
                o=old[t];req(o['cg2']['sha256']==r['sha256'],'PRIOR_OPPORTUNITY_CHANGED')
                if o['decision'] in ('ACCEPT','COOLDOWN_SKIP'):used.add(o['cycle'])
                if o['decision']=='ACCEPT':last=t
                out.append(o)
            else:
                i=bisect.bisect_right(v['times'],t)-1;vr=v['rows'][i] if i>=0 else None
                vb=v1_bad(vr,t)
                reason=bad or ('NO_ADJACENT_CYCLE' if p is None else
                    'NO_SPOT_CROSS_OR_FUTURES' if p[0]['spot']>0 or not (x['spot']>0 and x['fut']>0) else vb)
                if reason is None and cy in used:reason='CYCLE_ALREADY_QUALIFIED'
                if reason is None:
                    used.add(cy)
                    decision='COOLDOWN_SKIP' if last is not None and t-last<H else 'ACCEPT'
                    if decision=='ACCEPT':last=t
                else:decision='REJECT'
                o=dict(t=t,cycle=simple(cy),decision=decision,reason=reason,
                    cg2=provenance(c,r),v1=provenance(v,vr) if vr else None,
                    previous_cycle=provenance(c,p[1]) if p else None,
                    price=simple(x['px']),spot=simple(x['spot']),futures=simple(x['fut']),
                    previous_spot=p[0]['spot'] if p else None,
                    first_decision_ms=now,source_visible_proxy_ms=max(v['read_ms'],c['read_ms']),
                    lag_ms=now-t,novelty=novelty(alert,t))
                out.append(o)
        if bad is None:cycles[cy]=(x,r)
    req(set(old)<=set(o['t'] for o in out),'OPPORTUNITY_DISAPPEARED')
    return out
def cache_valid(c,now):
    req(isinstance(c,dict),'BAD_CACHE')
    for k,x in c.items():
        req(isinstance(k,str) and k.isdigit() and int(k)%M==0 and int(k)+M<=now,'BAD_CACHE_TIME')
        req(isinstance(x,list) and len(x)==3 and all(finite(a) and a>0 for a in x) and x[1]<=x[2]<=x[0],'BAD_BAR')
def merge_cache(base,fast,now):
    cache_valid(base,now)
    if fast is None:return base,'BASE_ONLY'
    cache_valid(fast,now);o=base.keys()&fast.keys()
    req(all(base[k]==fast[k] for k in o),'CACHE_OVERLAP_CONFLICT')
    return ({**base,**fast},'MATCHED') if o else (base,'NO_OVERLAP')
def boundary(t):return ((int(t)+M-1)//M)*M
def px(c,t,now):
    k=boundary(t)-M
    return c[str(k)][2] if k+M<=now and str(k) in c else None
def check(c,entry,target,now):
    if entry>=target:return dict(status='EXPIRED',value=None)
    a=px(c,entry,now);b=px(c,target,now)
    if a is not None and b is not None:
        g=100*(b/a-1);x='FLAT' if abs(g)<=.05 or math.isclose(abs(g),.05,abs_tol=1e-12) else 'HIT' if g>0 else 'MISS'
        return dict(status='VERIFIED',value=dict(entry=a,exit=b,gross_pct=g,net_pct=g-.10,result=x))
    last=max((int(k)+M for k in c),default=-1)
    return dict(status='PENDING' if boundary(target)>now else 'WAITING_CACHE' if last<boundary(target) else 'MISSING_ENDPOINT',value=None)
def stats(events,k):
    vals=[e['verification'][k]['value'] for e in events if e['verification'][k]['value'] is not None]
    n=len(vals);h=sum(x['result']=='HIT' for x in vals);m=sum(x['result']=='MISS' for x in vals);net=sorted(x['net_pct'] for x in vals)
    mean=lambda v:sum(v)/len(v) if v else None
    return dict(opportunities=len(events),verified=n,coverage=n/len(events) if events else None,hit=h,miss=m,flat=n-h-m,
        directional=h+m,hit_rate=h/(h+m) if h+m else None,net_mean_pct=mean(net),ex_max_pct=mean(net[:-1]),
        ex_two_max_pct=mean(net[:-2]),positive_net=sum(x>0 for x in net))
def run(raw_v,mv,raw_c,mc,raw_alert,ma,base,fast,now,mode,previous=None):
    v=snapshot(raw_v,mv,'v1',now);c=snapshot(raw_c,mc,'cg2',now)
    alert=snapshot(raw_alert,ma,'alert',now) if raw_alert is not None else None
    req(now-v['last']<=10*M and now-c['last']<=10*M,'STALE_LIVE_SOURCE')
    cache,cs=merge_cache(base,fast,now)
    if mode=='initialize':req(previous is None,'ALREADY_INITIALIZED');activation=now
    else:
        req(mode=='observe' and previous is not None,'NOT_INITIALIZED')
        req(previous['schema']==SCHEMA and previous['rule_sha256']==RULE_SHA,'RULE_STATE_MISMATCH')
        req(previous['last_run_ms']<=now,'CLOCK_BACKWARD');activation=previous['activation_ms']
        for raw,s,k in [(raw_v,v,'v1'),(raw_c,c,'cg2')]:
            p=previous['sources'][k]
            req(len(raw)>=p['bytes'] and sha(raw[:p['bytes']])==p['sha256'],'SOURCE_PREFIX_CHANGED')
            req(s['read_ms']>=p['read_ms'],'CAPTURE_CLOCK_BACKWARD')
    integrity=alert_integrity(alert,previous)
    effective_alert=alert if integrity in ('FIRST_CAPTURE','CONTINUOUS') else None
    index=(dict(watermark=alert['last'],activation=alert['activation'],
             events={e['id']:[e['t'],e['direction']] for e in alert['events']}) if effective_alert is not None
             else (previous or {}).get('alert_index'))
    opp=scan(v,c,effective_alert,activation,now,previous['opportunities'] if previous else None)
    prev={e['t']:e for e in previous['events']} if previous else {}
    events=[]
    for o in opp:
        if o['decision']!='ACCEPT':continue
        t=o['t'];seen=o['first_decision_ms'];target=t+H;timely=seen-t<=10*M and seen<target
        nv=o['novelty'];novel_seen=max(seen,nv.get('read_ms',seen))
        nz=timely and nv['status']=='NO_RECORDED_UP_COVERED' and novel_seen-t<=10*M and novel_seen<target
        not_time=dict(status='NOT_TIMELY',value=None)
        q=dict(source=check(cache,t,target,now),visible_fixed=check(cache,seen,target,now) if timely else not_time,
               visible_rolling=check(cache,seen,seen+H,now) if timely else not_time,
               novelty_visible=check(cache,novel_seen,target,now) if nz else dict(status='NOT_NOVEL_OR_UNKNOWN_OR_LATE',value=None))
        if t in prev:
            for k,a in prev[t]['verification'].items():
                if a['value'] is not None:
                    req(q[k]['value'] is None or q[k]['value']==a['value'],'LOCKED_RESULT_CHANGED');q[k]=a
        events.append(dict(t=t,decision_ms=seen,target=target,timely=timely,novel_timely=nz,
              novelty_status=nv['status'],verification=q))
    req(set(prev)<=set(e['t'] for e in events),'EVENT_DISAPPEARED')
    timely=[e for e in events if e['timely']];nvt=[e for e in events if e['novel_timely']]
    gaps={}
    if previous:
        for s,k in [(v,'v1'),(c,'cg2')]:
            wm=previous['sources'][k]['last'];ts=[wm]+[t for t in s['times'] if t>wm];gaps[k]=[[a,b] for a,b in zip(ts,ts[1:]) if b-a>10*M]
    return dict(schema=SCHEMA,rule_sha256=RULE_SHA,activation_ms=activation,last_run_ms=now,
        sources=dict(v1=capture_meta(v),cg2=capture_meta(c),alert=capture_meta(alert) if alert else None),
        alert_integrity=integrity,alert_index=index,cache=dict(status=cs,count=len(cache),sha256=sha(enc(cache))),opportunities=opp,events=events,gaps=gaps,
        summary=dict(opportunities=len(opp),accepted=len(events),timely=len(timely),novel_timely=len(nvt),
            decisions=dict(collections.Counter(o['decision'] for o in opp)),
            rejects=dict(collections.Counter(o['reason'] for o in opp if o['reason'] is not None)),
            novelty_counts=dict(collections.Counter(e['novelty_status'] for e in events)),
            source=stats(events,'source'),visible_fixed=stats(timely,'visible_fixed'),
            visible_rolling=stats(timely,'visible_rolling'),novel_visible=stats(nvt,'novelty_visible'),
            delays_ms=sorted(e['decision_ms']-e['t'] for e in events)),
        telegram_enabled=False,official_scores_written=False,live_order_allowed=False)
def tail_smoke(raw_v,mv,raw_c,mc,now):
    """Scope-limited source schema/freshness smoke; never forward initialization or scores."""
    v=snapshot(raw_v,mv,'v1',now,allow_tail=True);c=snapshot(raw_c,mc,'cg2',now,allow_tail=True)
    req(now-v['last']<=10*M and now-c['last']<=10*M,'STALE_LIVE_SOURCE')
    return dict(mode='TAIL_READ_ONLY_SMOKE',asof_ms=now,v1=capture_meta(v),cg2=capture_meta(c),
        v1_source_age_ms=now-v['last'],cg2_source_age_ms=now-c['last'],
        cg2_usable=sum(cg_bad(cg_fields(r)) is None for r in c['rows']),forward_events=0,
        formal_scores_written=False,telegram_enabled=False,full_blob_validation=False)
def write_new(p,j):
    with p.open('x') as f:f.write(json.dumps(j,indent=2,allow_nan=False)+'\n')
def cli():
    p=argparse.ArgumentParser()
    for x in ['v1','v1-meta','cg2','cg2-meta','minute-cache','out-dir','run-id','attempt']:p.add_argument('--'+x,required=True)
    for x in ['alert','alert-meta','fast-minute-cache']:p.add_argument('--'+x)
    p.add_argument('--mode',choices=['initialize','observe'],required=True);a=p.parse_args()
    req(re.fullmatch('[0-9]+',a.run_id) and re.fullmatch('[0-9]+',a.attempt),'BAD_RUN_ID')
    req(bool(a.alert)==bool(a.alert_meta),'ALERT_CAPTURE_PAIR_REQUIRED')
    out=Path(a.out_dir);out.mkdir(parents=True,exist_ok=True);jdir=out/'journal';jdir.mkdir(exist_ok=True)
    lock=out/'.writer.lock';fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY);os.close(fd)
    try:
        jp=jdir/f'{a.run_id}-{a.attempt}.json';sp=out/'state.json';tmp=out/'state.tmp';marker=out/'.pending-transaction'
        req(not jp.exists(),'DUPLICATE_RUN');req(not marker.exists(),'INCOMPLETE_TRANSACTION_REVIEW_REQUIRED')
        now=utc_now()
        try:
            read=lambda p:Path(p).read_bytes()
            obj=lambda p:json.loads(read(p))
            rv,mv,rc,mc=read(a.v1),obj(a.v1_meta),read(a.cg2),obj(a.cg2_meta)
            ra,ma=(read(a.alert),obj(a.alert_meta)) if a.alert else (None,None)
            base=obj(a.minute_cache);fast=obj(a.fast_minute_cache) if a.fast_minute_cache else None
            previous=obj(sp) if sp.exists() else None;now=utc_now()
            state=run(rv,mv,rc,mc,ra,ma,base,fast,now,a.mode,previous)
            tmp.write_text(json.dumps(state,indent=2,allow_nan=False)+'\n')
            j=dict(schema=SCHEMA,run_id=a.run_id,attempt=a.attempt,run_ms=now,status='OK',mode=a.mode,
                   summary=state['summary'],state_sha256=sha(tmp.read_bytes()))
            write_new(marker,dict(run_id=a.run_id,attempt=a.attempt,state_sha256=j['state_sha256']))
            tmp.replace(sp);write_new(jp,j);marker.unlink();print('WR60 LOCAL: OK');return 0
        except Exception as e:
            tmp.unlink(missing_ok=True);reason=str(e)
            if not re.fullmatch('[A-Z][A-Z0-9_]{0,79}',reason):reason='INPUT_OR_ENGINE_FAILURE'
            if not jp.exists():write_new(jp,dict(schema=SCHEMA,run_id=a.run_id,attempt=a.attempt,run_ms=now,status='FAIL',
                reason=reason,transaction_review_required=marker.exists()))
            print('WR60 LOCAL: FAIL');return 2
    finally:lock.unlink(missing_ok=True)
if __name__=='__main__':raise SystemExit(cli())
