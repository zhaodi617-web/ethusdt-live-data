"""Shared confirmed OKX minute cache; no model or notification writes."""
import json, math, time, urllib.request, urllib.parse
from pathlib import Path
M=60000
CACHE='research/fast_verify_minutes_v1/bars.json'
def positive(x):
    return type(x) in (int,float) and math.isfinite(x) and x>0
def merge(base, added):
    result=dict(base)
    for k,v in added.items():
        if type(k) is not int or k%M or not isinstance(v,list) or len(v)!=3 or not all(map(positive,v)) or not v[1]<=v[2]<=v[0]:
            raise ValueError('invalid confirmed candle')
        if k in result and result[k]!=v:
            raise ValueError('confirmed candle conflict')
        result[k]=v
    return result
def load(path):
    p=Path(path)
    if not p.exists(): return {}
    obj=json.loads(p.read_text())
    return merge({}, {int(k):v for k,v in obj.items()})
def parse(rows,now):
    out={}
    for row in rows:
        if len(row)<9: raise ValueError('invalid OKX row')
        if str(row[8])!='1': continue
        t=int(row[0]); o,h,l,c=map(float,row[1:5])
        if t+M>now or t%M or not all(map(positive,(o,h,l,c))) or not l<=min(o,c)<=max(o,c)<=h:
            raise ValueError('invalid confirmed OKX row')
        out=merge(out,{t:[h,l,c]})
    return out
def fetch(now):
    query=urllib.parse.urlencode({'instId':'ETH-USDT-SWAP','bar':'1m','after':str(now//M*M),'limit':'100'})
    req=urllib.request.Request('https://www.okx.com/api/v5/market/history-candles?'+query,headers={'User-Agent':'ObserverLadder/fast-verify-v1','Accept':'application/json'})
    with urllib.request.urlopen(req,timeout=12) as r:
        raw=r.read(200001)
    if len(raw)>200000: raise ValueError('response size')
    obj=json.loads(raw)
    if obj.get('code')!='0': raise ValueError('OKX rejection')
    bars=parse(obj['data'],now)
    if not bars or max(bars)+M<now-3*M: raise ValueError('stale OKX response')
    return bars
def overlay(root,base):
    return merge(base,load(Path(root)/CACHE))
def compact(bars,frozen,now):
    # Retain all unarchived bars. Remove only older bars independently present
    # with exactly identical values in the frozen archive.
    merge(frozen,bars)
    kept={k:v for k,v in bars.items() if k+M>=now-120*M or k not in frozen}
    if len(kept)>20000: raise ValueError('fast cache capacity; archive catch-up required')
    return kept

def main():
    import sys
    root=Path(sys.argv[1]); p=root/CACHE; now=time.time_ns()//1000000
    bars=merge(load(p),fetch(now))
    frozen=load(root/'research/advantage_portfolio_v1/minute_cache.json')
    bars=compact(bars,frozen,now)
    p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_suffix('.tmp')
    tmp.write_text(json.dumps(bars,sort_keys=True,separators=(',',':'),allow_nan=False)+'\n')
    tmp.replace(p)
    print(json.dumps({'bars':len(bars),'latest_close_ms':max(bars)+M,'checked_ms':now}))
if __name__=='__main__': main()
