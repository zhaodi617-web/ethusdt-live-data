#!/usr/bin/env python3
"""PC60 frozen research selector. Read local JSONL/cache/state, emit JSON; no network or file writes."""
import argparse, bisect, hashlib, json, math, time
from pathlib import Path
M=60_000
VERSION='CG2-LR-PC60-v1-candidate'
COST=.10
RULE=dict(horizon_minutes=60,cooldown_minutes=60,lookback_minutes=720,oi_1h_min_pct=.4,futures_imbalance_min=.05,spot_imbalance_min_exclusive=0,spot_change_min=0,price_return_15m_min_exclusive=0,price_return_1h_max=0,previous_cvd_period_minutes=30,flat_abs_pct=.05,simulated_cost_pct=COST)
RULE_SHA=hashlib.sha256(json.dumps(RULE,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def finite(x): return isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x)
def compact(j):
    if 't' in j: return j
    c=j.get('candidate') or {}; f=c.get('features') or {}; g=c.get('advanced_features') or {}
    return dict(t=j.get('observed_at_ms'),mt=c.get('reference_market_time_ms'),px=c.get('reference_price'),oi=f.get('all_oi_change_1h_pct'),r1=f.get('price_return_1h_pct'),r15=f.get('price_return_15m_pct'),spot=g.get('spot_imbalance'),fut=g.get('futures_imbalance'),cy=g.get('cvd_period_start_ms'),ok=j.get('model_inputs_usable') is True)
def read_rows(path,now):
    rows=[]; prior=None; skipped=0
    for l in Path(path).read_text().splitlines():
        if not l.strip(): continue
        x=compact(json.loads(l));t=x.get('t')
        if not finite(t) or int(t)!=t: raise ValueError('invalid observation timestamp')
        if prior is not None and t<=prior: raise ValueError('duplicate or unordered observation timestamp')
        prior=t
        if t>now: raise ValueError('future observation timestamp')
        if not finite(x.get('mt')) or not finite(x.get('px')) or x['px']<=0: skipped+=1;continue
        rows.append(x)
    return rows,skipped

def select(rows,activation=None):
    # Prior source observations can warm up lookbacks but cannot start forward events/cooldown.
    ts=[x['t'] for x in rows]; cycles={}; last=None; events=[]
    for i,x in enumerate(rows):
        t=x['t'];cy=x.get('cy'); vals=[x.get(k) for k in ('oi','r1','r15','spot','fut','cy')]
        p=cycles.get(cy-30*M) if finite(cy) else None
        idx=bisect.bisect_right(ts,t-720*M,0,i)-1
        if (activation is None or t>activation) and (last is None or t>=last+60*M) and x.get('ok') is True and all(finite(v) for v in vals) and p is not None and idx>=0 and x['px']<rows[idx]['px'] and x['r1']<=0 and x['r15']>0 and x['spot']>0 and x['fut']>=.05 and x['oi']>=.4 and x['spot']>=p['spot']:
            events.append(dict(id=f'{VERSION}:{int(t)}',t=t,reference_market_time_ms=x['mt'],reference_price=x['px'],target=t+60*M,prior_12h_observation_ms=rows[idx]['t'],prior_cycle_observation_ms=p['t'],cvd_period_ms=cy,r15=x['r15'],r1=x['r1'],spot=x['spot'],spot_change=x['spot']-p['spot'],futures=x['fut'],oi=x['oi']))
            last=t
        if x.get('ok') is True and finite(cy) and finite(x.get('spot')): cycles[cy]=x
    return events

def outcome(p,q):
    if not finite(p) or p<=0 or not finite(q) or q<=0:return None
    raw=100*(q/p-1); return dict(raw_pct=raw,net_pct=raw-COST,result='HIT' if raw>.05 else 'MISS' if raw<-.05 else 'FLAT')
def close(cache,t,now):
    ceil=((int(t)+M-1)//M)*M
    if ceil>now:return None
    v=cache.get(str(ceil-M))
    if not isinstance(v,list) or len(v)!=3 or not all(finite(z) and z>0 for z in v) or not v[1]<=v[2]<=v[0]:return None
    return v[2]
def verify(e,rows,cache,now):
    t=e['t'];target=e['target']; ts=[x['t'] for x in rows]; i=bisect.bisect_left(ts,target); snapshot=None
    if i<len(rows) and rows[i]['t']<=now: snapshot=outcome(e['reference_price'],rows[i]['px'])
    out=dict(snapshot=snapshot,snapshot_status='PENDING' if target>now else 'MISSING' if snapshot is None else 'VERIFIED',minute=outcome(close(cache,t,now),close(cache,target,now)))
    out['minute_status']='PENDING' if target>now else 'MISSING' if out['minute'] is None else 'VERIFIED'
    seen=e.get('first_seen_ms')
    if seen is not None:
        # Never silently turn a late discovery into a timely signal; preserve both horizons.
        entry=close(cache,seen,now)
        out['visible_fixed']=outcome(entry,close(cache,target,now)) if seen<target else None
        roll=seen+60*M;out['visible_rolling']=outcome(entry,close(cache,roll,now));out['visible_rolling_status']='PENDING' if roll>now else 'MISSING' if out['visible_rolling'] is None else 'VERIFIED'
    return out

def report(rows,cache,now,activation=None,previous=None):
    if activation is not None and activation>now:raise ValueError('activation cannot be future')
    old={}
    if previous is not None:
        if activation is None or previous.get('version')!=VERSION or previous.get('rule_sha256')!=RULE_SHA or previous.get('activation_ms')!=activation:raise ValueError('state protocol mismatch')
        if previous.get('run_ms',now)>now:raise ValueError('state time moved backward')
        old={e['id']:e for e in previous.get('events',[])}
    events=select(rows,activation)
    if not set(old).issubset({e['id'] for e in events}):raise ValueError('historical event disappeared; stop rather than overwrite')
    for e in events:
        if activation is not None:
            if e['id'] in old:
                o=old[e['id']]
                if any(o.get(k)!=v for k,v in e.items()):raise ValueError('historical event changed')
                seen=o['first_seen_ms']
            else:seen=now
            if not e['t']<=seen<=now:raise ValueError('invalid first seen time')
            e['first_seen_ms']=seen;e['visibility_lag_ms']=seen-e['t'];e['late_discovery']=seen-e['t']>10*M;e['expired_when_seen']=seen>=e['target']
        e['verification']=verify(e,rows,cache,now)
    return dict(version=VERSION,rule_sha256=RULE_SHA,mode='HISTORICAL_REPLAY' if activation is None else 'FORWARD_DRY_RUN',activation_ms=activation,run_ms=now,source_last_ms=rows[-1]['t'] if rows else None,source_count=len(rows),events=events,telegram_enabled=False,formal_scores_written=False)

def main():
    p=argparse.ArgumentParser();p.add_argument('--observations',required=True);p.add_argument('--minute-cache');p.add_argument('--previous-state');p.add_argument('--activation-ms',type=int);p.add_argument('--now-ms',type=int,default=None);p.add_argument('--replay',action='store_true');args=p.parse_args()
    if args.replay==(args.activation_ms is not None):p.error('choose exactly one: --replay or --activation-ms')
    if args.previous_state and args.replay:p.error('replay cannot import a forward state')
    now=args.now_ms if args.now_ms is not None else int(time.time()*1000);rows,skipped=read_rows(args.observations,now);cache=json.loads(Path(args.minute_cache).read_text()) if args.minute_cache else {};prev=json.loads(Path(args.previous_state).read_text()) if args.previous_state else None
    out=report(rows,cache,now,args.activation_ms,prev);out['invalid_price_rows_skipped']=skipped;print(json.dumps(out,indent=2,allow_nan=False))
if __name__=='__main__':main()
