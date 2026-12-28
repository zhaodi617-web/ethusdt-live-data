"""Public Binance USD-M read-only adapter; no retries on access denial."""
import json
import time
import urllib.request
from rules import evaluate

BASE="https://fapi.binance.com/futures/data/"
ENDPOINTS={
 "oi":"openInterestHist?symbol=ETHUSDT",
 "long":"globalLongShortAccountRatio?symbol=ETHUSDT",
 "taker":"takerlongshortRatio?symbol=ETHUSDT",
 "basis":"basis?pair=ETHUSDT&contractType=PERPETUAL",
}

def collect():
    sources={}
    for name,path in ENDPOINTS.items():
        req=urllib.request.Request(BASE+path+"&period=5m&limit=60",headers={"Accept":"application/json","User-Agent":"ObserverNative/1.0"})
        with urllib.request.urlopen(req,timeout=12) as r:
            data=json.load(r)
        if not isinstance(data,list) or not data:
            raise ValueError("missing "+name)
        m={int(x["timestamp"]):x for x in data}
        if len(m)!=len(data):
            raise ValueError("duplicate "+name)
        sources[name]=m
    now=int(time.time()*1000)
    ts=sorted(set.intersection(*(set(m) for m in sources.values())))
    rows=[]
    for t in ts:
        if t>now-600000: continue
        o,l,v,p=(sources[k][t] for k in ("oi","long","taker","basis"))
        rows.append(dict(t=t,oi=float(o["sumOpenInterest"]),long=float(l["longAccount"]),b=float(v["buyVol"]),s=float(v["sellVol"]),p=float(p["futuresPrice"]),basis=float(p["futuresPrice"])/float(p["indexPrice"])-1))
    return evaluate(rows,now)

if __name__=="__main__":
    try:
        print(json.dumps(collect()))
    except Exception as e:
        print(json.dumps({"status":"UNCERTAIN","reason":type(e).__name__,"http_status":getattr(e,"code",None)}))
        raise SystemExit(1)
