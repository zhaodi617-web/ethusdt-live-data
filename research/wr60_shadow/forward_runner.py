"""WR60 isolated candidate runner: exact committed inputs, stage only, no network/write credentials.
A trusted external workflow performs a single non-force commit to the isolated branch.
"""
import argparse, json, re
from pathlib import Path
from wr60 import RULE_SHA, SCHEMA, utc_now, req, sha, git_blob, hex40, run, merge_cache
from git_capture import git, pin, capture_all
from visibility_receipt import STATE_PATH, read_committed_state, update
ROOT='research/wr60_v1'
RECEIPTS=ROOT+'/publication_receipts.json'
HEAD=ROOT+'/head.json'
JOURNAL=ROOT+'/journal/'
FILES=(STATE_PATH,RECEIPTS,HEAD)

def encode(x):return (json.dumps(x,indent=2,allow_nan=False)+'\n').encode()
def id_valid(x):return isinstance(x,str) and re.fullmatch(r'[0-9]+-[0-9]+',x) is not None
def exists(repo,c,path):return git(repo,'ls-tree','--name-only',c,'--',path).decode().strip()==path

def exact(repo,c,path):
    req(exists(repo,c,path),'MISSING_COMMITTED_FILE')
    b=git(repo,'rev-parse','--verify',c+':'+path).decode().strip()
    req(hex40(b) and git(repo,'cat-file','-t',b).decode().strip()=='blob','BAD_COMMITTED_FILE')
    raw=git(repo,'cat-file','blob',b);req(git_blob(raw)==b,'COMMITTED_BLOB_MISMATCH');return raw

def previous(repo,c,mode,runid):
    c=pin(repo,c);req(id_valid(runid),'BAD_RUN_ID')
    req(not exists(repo,c,JOURNAL+runid+'.json'),'DUPLICATE_RUN')
    presence=[exists(repo,c,f) for f in FILES]
    if mode=='initialize':
        req(not any(presence),'ALREADY_INITIALIZED_OR_PARTIAL_STATE');return None,None,None,None
    req(mode=='observe' and all(presence),'NOT_INITIALIZED_OR_PARTIAL_STATE')
    state_raw,meta=read_committed_state(repo,c)
    receipt_raw=exact(repo,c,RECEIPTS);head=json.loads(exact(repo,c,HEAD))
    req(head.get('schema')=='wr60-ledger-head-v1' and head.get('rule_sha256')==RULE_SHA and id_valid(head.get('run_id')),'BAD_LEDGER_HEAD')
    j=json.loads(exact(repo,c,JOURNAL+head['run_id']+'.json'))
    req(j.get('run_id')==head['run_id'] and j.get('status')=='OK' and j.get('rule_sha256')==RULE_SHA,'BAD_HEAD_JOURNAL')
    digests={'state_sha256':sha(state_raw),'receipts_sha256':sha(receipt_raw)}
    req(all(head.get(k)==v and j.get(k)==v for k,v in digests.items()),'LEDGER_HEAD_HASH_MISMATCH')
    return json.loads(state_raw),json.loads(receipt_raw),state_raw,meta

def evaluate(repo,commit,mode,runid,public,pc,private,qc,out,capture=capture_all):
    # New output directory avoids accidental reuse; no working-tree ledger files read.
    out=Path(out);out.mkdir(parents=True,exist_ok=False,mode=0o700)
    journal=out/'journal.json'; start=utc_now(); previous_checked=False
    try:
        prior,receipts,prior_raw,meta=previous(repo,commit,mode,runid)
        previous_checked=True
        r,_=capture(public,pc,private,qc)
        v,mv=r['v1'];cg,mc=r['cg2'];al,ma=r['alert'];base=json.loads(r['base'][0]);fast=json.loads(r['fast'][0]);now=utc_now()
        s=run(v,mv,cg,mc,al,ma,base,fast,now,mode,prior);cache,_=merge_cache(base,fast,now)
        p=update(s,prior_raw,meta,receipts,cache,now)
        sr,pr=encode(s),encode(p);digests={'state_sha256':sha(sr),'receipts_sha256':sha(pr)}
        head=dict(schema='wr60-ledger-head-v1',rule_sha256=RULE_SHA,run_id=runid,**digests)
        j=dict(rule_sha256=RULE_SHA,schema='wr60-run-journal-v1',run_id=runid,mode=mode,status='OK',started_ms=start,completed_ms=utc_now(),prior_commit=commit,**digests,
               source_commits={'public':pc,'private':qc},source_ages_ms={k:now-s['sources'][k]['last'] for k in ('v1','cg2')},
               gaps=s['gaps'],engine_summary=s['summary'],published_counts=p['counts'],published_fixed=p['published_fixed'],receipt_delays_ms=p['delays_ms'],telegram_enabled=False)
        for name,data in [('state.json',sr),('publication_receipts.json',pr),('head.json',encode(head)),('journal.json',encode(j))]:
            with (out/name).open('xb') as f:f.write(data)
        print('WR60_FORWARD_OK');return 0
    except Exception as e:
        # If prior integrity/identity fails, do not stage ANY journal onto a possibly invalid branch.
        if not previous_checked:print('WR60_LEDGER_GATE_FAIL');return 3
        for name in ('state.json','publication_receipts.json','head.json'):(out/name).unlink(missing_ok=True)
        if journal.exists():print('WR60_OUTPUT_TRANSACTION_FAIL');return 3
        reason=str(e);reason=reason if re.fullmatch('[A-Z][A-Z0-9_]{0,79}',reason) else 'INPUT_OR_ENGINE_FAILURE'
        j=dict(schema='wr60-run-journal-v1',rule_sha256=RULE_SHA,run_id=runid,mode=mode,status='FAIL',reason=reason,started_ms=start,completed_ms=utc_now(),prior_commit=commit,telegram_enabled=False)
        with journal.open('xb') as f:f.write(encode(j))
        print('WR60_FORWARD_FAILED '+reason);return 2

def main():
    p=argparse.ArgumentParser()
    for k in ('ledger-repo','ledger-commit','public-repo','public-commit','private-repo','private-commit','out-dir','run-id','attempt'):p.add_argument('--'+k,required=True)
    p.add_argument('--mode',choices=['initialize','observe'],required=True);a=p.parse_args()
    req(re.fullmatch('[0-9]+',a.run_id) and re.fullmatch('[0-9]+',a.attempt),'BAD_RUN_ID')
    return evaluate(a.ledger_repo,a.ledger_commit,a.mode,a.run_id+'-'+a.attempt,a.public_repo,a.public_commit,a.private_repo,a.private_commit,a.out_dir)
if __name__=='__main__':raise SystemExit(main())
