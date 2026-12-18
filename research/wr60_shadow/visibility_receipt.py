"""WR60 publication visibility audit, local candidate. Never sends or writes remotely.
A first-observed read of a previously committed private state is conservative evidence,
not Telegram ACK and not proof that no earlier reader could see the event.
"""
import json
from wr60 import RULE_SHA, SCHEMA, M, H, enc, sha, git_blob, hex40, stamp, req, check, cache_valid, stats
from git_capture import git, pin
from wr60 import utc_now

RECEIPT_SCHEMA='wr60-published-visibility-v1'
STATE_PATH='research/wr60_v1/state.json'

def event_map(s):
    req(s.get('schema')==SCHEMA and s.get('rule_sha256')==RULE_SHA,'RULE_STATE_MISMATCH')
    a=s['activation_ms']; n=s['last_run_ms']
    req(stamp(a) and stamp(n) and a<=n,'BAD_STATE_CLOCK')
    accepted=[x for x in s['opportunities'] if x['decision']=='ACCEPT']
    by_t={x['t']:x for x in accepted}; events={x['t']:x for x in s['events']}
    req(len(by_t)==len(accepted)==len(events)==len(s['events']) and set(by_t)==set(events),'BAD_EVENT_SET')
    out={}
    for t,e in events.items():
        o=by_t[t];d=e['decision_ms'];target=e['target']
        req(stamp(t) and a<t<=d<=n and target==t+H and d==o['first_decision_ms'],'BAD_EVENT_CLOCK')
        # The opportunity (including source provenance and first decision) is frozen by the selector.
        out[str(t)]=dict(t=t,decision_ms=d,target=target,identity=sha(enc(o)))
    return out

def read_committed_state(repo,commit):
    """Caller must fetch/pin the designated private branch head. No lazy fetch, no writes."""
    commit=pin(repo,commit)
    blob=git(repo,'rev-parse','--verify',commit+':'+STATE_PATH).decode().strip()
    req(hex40(blob) and git(repo,'cat-file','-t',blob).decode().strip()=='blob','BAD_STATE_BLOB')
    raw=git(repo,'cat-file','blob',blob); observed=utc_now()
    req(git_blob(raw)==blob,'STATE_BLOB_MISMATCH')
    return raw,dict(commit=commit,blob=blob,sha256=sha(raw),read_ms=observed,path=STATE_PATH)

def update(current,published_raw,published_meta,previous,cache,now):
    """Only a verified prior published state may qualify. New current events stay awaiting."""
    req(stamp(now),'BAD_CLOCK');cache_valid(cache,now)
    cur=event_map(current);a=current['activation_ms'];req(current['last_run_ms']<=now,'STATE_FROM_FUTURE')
    if previous is None:
        req(published_raw is None and published_meta is None and not cur,'INITIAL_RECEIPT_REQUIRES_ZERO_EVENTS')
        receipts={}
    else:
        req(previous['schema']==RECEIPT_SCHEMA and previous['rule_sha256']==RULE_SHA and previous['activation_ms']==a,'RECEIPT_STATE_MISMATCH')
        req(previous['last_run_ms']<=now,'RECEIPT_CLOCK_BACKWARD')
        receipts={k:dict(v) for k,v in previous['receipts'].items()}
        req(published_raw is not None and isinstance(published_meta,dict),'PUBLISHED_STATE_REQUIRED')
        m=published_meta;r=m.get('read_ms')
        req(m.get('path')==STATE_PATH and hex40(m.get('commit')) and hex40(m.get('blob')) and m.get('blob')==git_blob(published_raw) and m.get('sha256')==sha(published_raw),'PUBLISHED_PROVENANCE_INVALID')
        req(stamp(r) and previous['last_run_ms']<=r<=now,'PUBLISHED_READ_CLOCK_INVALID')
        pub=json.loads(published_raw);p=event_map(pub)
        req(pub['activation_ms']==a and pub['last_run_ms']<=r,'PUBLISHED_ACTIVATION_OR_CLOCK_INVALID')
        req(set(receipts)<=set(p)<=set(cur),'PUBLISHED_EVENT_DISAPPEARED')
        for k,e in p.items():
            req(e==cur[k],'PUBLISHED_EVENT_CHANGED')
            if k not in receipts:
                receipts[k]={**e,'first_read_ms':r,'commit':m['commit'],'blob':m['blob'],'snapshot_sha256':m['sha256'],'verification':{'status':'PENDING','value':None}}
    for k,r in receipts.items():
        req(k in cur and all(r[z]==cur[k][z] for z in cur[k]),'RECEIPT_EVENT_CHANGED')
        seen=r['first_read_ms'];req(stamp(seen) and r['decision_ms']<=seen<=now,'BAD_RECEIPT_CLOCK')
        timely=seen-r['t']<=10*M and seen<r['target']
        q=check(cache,seen,r['target'],now) if timely else dict(status='NOT_TIMELY',value=None)
        old=r['verification']
        if old['value'] is not None:
            req(q['value'] is None or q['value']==old['value'],'LOCKED_RECEIPT_RESULT_CHANGED');q=old
        r.update(timely=timely,verification=q)
    eligible=[{'verification':{'published':r['verification']}} for r in receipts.values() if r['timely']]
    return dict(schema=RECEIPT_SCHEMA,rule_sha256=RULE_SHA,activation_ms=a,last_run_ms=now,receipts=receipts,
                counts=dict(accepted=len(cur),observed_published=len(receipts),awaiting_publication_read=len(cur)-len(receipts),late=sum(not r['timely'] for r in receipts.values())),
                published_fixed=stats(eligible,'published'),
                delays_ms=sorted(r['first_read_ms']-r['t'] for r in receipts.values()),
                publication_wait_ms=sorted(r['first_read_ms']-r['decision_ms'] for r in receipts.values()),
                telegram_ack_count=0,scope='FIRST_OBSERVED_PRIVATE_GIT_READ_NOT_TELEGRAM_ACK')
