"""Read-only guard for restoring a missed hourly research audit."""
import base64,json,os,time,urllib.request
STALE_MS=75*60000
PROTOCOL='advantage_portfolio_1.0_frozen'
URL='https://api.github.com/repos/zhaodi617-web/observer-ladder-private-data/contents/research/advantage_portfolio_v1/summary.json?ref=main'
def due(summary,now):
    if not isinstance(summary,dict) or summary.get('protocol')!=PROTOCOL or summary.get('research_only') is not True:
        raise ValueError('unexpected research summary')
    asof=summary.get('asof_ms')
    if type(asof) is not int or not 0<asof<=now:
        raise ValueError('invalid summary clock')
    return now-asof>=STALE_MS
def main():
    token=os.environ.pop('PRIVATE_DATA_TOKEN')
    req=urllib.request.Request(URL,headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json','User-Agent':'ObserverLadder-audit-fallback'})
    try:
        with urllib.request.urlopen(req,timeout=8) as r:
            raw=r.read(500001)
        if len(raw)>500000:raise ValueError('summary response too large')
        obj=json.loads(raw)
        if obj.get('encoding')!='base64':raise ValueError('unexpected encoding')
        summary=json.loads(base64.b64decode(''.join(obj['content'].split()),validate=True))
        now=time.time_ns()//1000000
        run=due(summary,now)
        print(json.dumps({'fallback_due':run,'age_seconds':(now-summary['asof_ms'])/1000}))
        with open(os.environ['GITHUB_OUTPUT'],'a') as f:f.write('run='+str(run).lower()+'\n')
    except Exception as e:
        print('Fallback guard failed: '+type(e).__name__)
        raise SystemExit(1) from None
if __name__=='__main__':main()
