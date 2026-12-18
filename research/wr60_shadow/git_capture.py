#!/usr/bin/env python3
"""Read-only exact-byte capture from explicitly pinned, authorized, present Git checkouts.
No clone/fetch/push or credentials. The caller must fetch and authorize the commits.
"""
import argparse, json, os, subprocess
from pathlib import Path
from wr60 import git_blob,sha,hex40,req,utc_now,snapshot,cache_valid,merge_cache,run
PATHS={
    'v1':('public','v1_lifecycle_observations.jsonl'),
    'cg2':('private','models/cg_v2/cg_direction_v2_observations.jsonl'),
    'alert':('private','research/cg2_alert/state.json'),
    'base':('private','research/advantage_portfolio_v1/minute_cache.json'),
    'fast':('private','research/fast_verify_minutes_v1/bars.json')
}
def git(repo,*args):
    env={**os.environ,'GIT_OPTIONAL_LOCKS':'0','GIT_TERMINAL_PROMPT':'0','GIT_NO_LAZY_FETCH':'1'}
    # Never log arbitrary git stderr, which can contain endpoint/credential data.
    p=subprocess.run(['git','-C',str(repo),*args],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=False)
    req(p.returncode==0,'GIT_READ_FAILURE')
    return p.stdout
def pin(repo,commit):
    req(hex40(commit),'INVALID_COMMIT')
    actual=git(repo,'rev-parse','--verify',commit+'^{commit}').decode().strip()
    req(actual==commit,'COMMIT_ID_MISMATCH')
    return actual
def capture_one(repo,commit,kind,rel):
    # Fixed allowlist; never permit caller input to select secret paths.
    req(kind in PATHS and PATHS[kind][1]==rel,'PATH_NOT_ALLOWED')
    expected=git(repo,'rev-parse','--verify',commit+':'+rel).decode().strip()
    req(hex40(expected),'INVALID_BLOB')
    req(git(repo,'cat-file','-t',expected).decode().strip()=='blob','NOT_BLOB')
    raw=git(repo,'cat-file','blob',expected);read_ms=utc_now()
    req(git_blob(raw)==expected,'GIT_BLOB_MISMATCH')
    return raw,dict(kind=kind,commit=commit,blob=expected,scope='FULL',first_line=1,
                    sha256=sha(raw),read_ms=read_ms,path=rel)
def capture_all(pub,pub_commit,priv,priv_commit):
    p=pin(pub,pub_commit);q=pin(priv,priv_commit);result={}
    for k,(which,rel) in PATHS.items():
        result[k]=capture_one(pub if which=='public' else priv,p if which=='public' else q,k,rel)
    read_done=utc_now()
    for k in ('v1','cg2','alert'):
        raw,m=result[k];snapshot(raw,m,k,read_done)
    b,f=[json.loads(result[k][0]) for k in ('base','fast')]
    merge_cache(b,f,read_done)
    return result,read_done
def cli():
    p=argparse.ArgumentParser()
    for k in ['public-repo','public-commit','private-repo','private-commit','out-dir']:p.add_argument('--'+k,required=True)
    a=p.parse_args();out=Path(a.out_dir)
    # Capture to a new directory; never reuse partial snapshots or overwrite input.
    out.mkdir(mode=0o700,parents=True,exist_ok=False)
    try:
        r,done=capture_all(a.public_repo,a.public_commit,a.private_repo,a.private_commit)
        for k,(raw,m) in r.items():
            with (out/f'{k}.raw').open('xb') as f:f.write(raw)
            with (out/f'{k}.meta.json').open('x') as f:json.dump(m,f,indent=2)
        with (out/'CAPTURE_COMPLETE.json').open('x') as f:
            json.dump(dict(status='OK',capture_done_ms=done,source_meta={k:m for k,(_,m) in r.items()}),f,indent=2)
        print('WR60 PINNED CAPTURE OK');return 0
    except Exception:
        (out/'CAPTURE_FAILED').touch();print('WR60 PINNED CAPTURE FAILED');return 2
if __name__=='__main__':raise SystemExit(cli())
