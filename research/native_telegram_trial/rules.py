"""Read-only native signal candidate. No network, orders or Telegram."""
import math

STEP = 300000

def evaluate(rows, now_ms):
    # rows: synchronized original timestamps and normalized numeric fields
    if len(rows) < 49:
        return {"status":"UNCERTAIN","reason":"WARMUP"}
    w = rows[-49:]
    keys = ("p","oi","b","s","basis","long")
    if any(not all(math.isfinite(x[k]) for k in keys) or x["p"]<=0 or x["oi"]<=0 or min(x["b"],x["s"])<0 or not 0<=x["long"]<=1 for x in w):
        return {"status":"UNCERTAIN","reason":"INVALID"}
    if any(y["t"]-x["t"]!=STEP for x,y in zip(w,w[1:])):
        return {"status":"UNCERTAIN","reason":"GAP"}
    age = now_ms-w[-1]["t"]
    if not 2*STEP<=age<3*STEP:
        return {"status":"UNCERTAIN","reason":"STALE_OR_UNCLOSED"}
    def ratio(v):
        b=sum(x["b"] for x in v)
        s=sum(x["s"] for x in v)
        return 100*b/(b+s) if b+s>0 else math.nan
    u,old=w[-1],w[-13]
    p=[x["p"] for x in w]
    den=sum(abs(y-x) for x,y in zip(p,p[1:]))
    er=abs(p[-1]-p[0])/den if den else 0
    high=max(p[-25:])/min(p[-25:])-1>=.01
    b=ratio(w[-6:])
    bl=b<=49 and u["oi"]>old["oi"] and u["p"]<old["p"] and u["basis"]>old["basis"] and u["long"]>=old["long"]
    sb=b<=49 and ratio(w[-12:-6])>=51 and u["p"]<min(p[-13:-1]) and er<.3
    tags=[]
    if bl: tags.append("TRAP60-BL-LV" if er<.3 and not high else "TRAP60-BL")
    if sb: tags.append("SB60-R-RANGE")
    return {"status":"UP" if tags else "UNCERTAIN","tags":tags,"source_t":u["t"],"decision_slot":u["t"]+2*STEP,"horizon_minutes":60,"research_only":True}
