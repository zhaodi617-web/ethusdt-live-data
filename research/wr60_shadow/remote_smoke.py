"""Manual-only smoke: full pinned local Git capture -> in-memory zero-event initialization.
No persistent state, no score or notification; output only aggregate health."""
import argparse,json
from pathlib import Path
from git_capture import capture_all
from wr60 import run,utc_now,req
def main():
    p=argparse.ArgumentParser()
    for k in ('public-repo','public-commit','private-repo','private-commit'):p.add_argument('--'+k,required=True)
    a=p.parse_args()
    try:
        r,_=capture_all(a.public_repo,a.public_commit,a.private_repo,a.private_commit)
        v,mv=r['v1'];c,mc=r['cg2'];al,ma=r['alert'];base=json.loads(r['base'][0]);fast=json.loads(r['fast'][0]);now=utc_now()
        s=run(v,mv,c,mc,al,ma,base,fast,now,'initialize')
        z=run(v,mv,c,mc,al,ma,base,fast,now,'observe',s)
        req(not s['opportunities'] and not s['events'] and not z['events'],'UNEXPECTED_HISTORICAL_EVENT')
        print(json.dumps(dict(status='READ_ONLY_ZERO_EVENT_SMOKE_OK',rule_sha256=s['rule_sha256'],
            source_age_ms={k:now-s['sources'][k]['last'] for k in ('v1','cg2')},
            row_counts={k:s['sources'][k]['row_count'] for k in ('v1','cg2')},
            cache_status=s['cache']['status'],cache_rows=s['cache']['count'],
            formal_ledger_initialized=False,telegram_enabled=False)))
        return 0
    except Exception as e:
        # Fixed reason codes only; never leak private repository data/credentials.
        import re
        reason=str(e)
        if not re.fullmatch('[A-Z][A-Z0-9_]{0,79}',reason):reason='INPUT_OR_ENGINE_FAILURE'
        print(json.dumps(dict(status='READ_ONLY_SMOKE_FAIL',reason=reason)))
        return 2
if __name__=='__main__':raise SystemExit(main())
