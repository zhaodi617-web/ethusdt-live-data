"""SB60-R-RANGE isolated evaluator; no OI dependency."""
import math
STEP=300000

def evaluate_sb(rows, now_ms):
    if len(rows)<49:
        return {"status":"UNCERTAIN","reason":"WARMUP"}
    w=rows[-49:]
    if any(not all(math.isfinite(x[k]) for k in ("p","b","s")) or x["p"]<=0 or min(x["b"],x["s"])<0 for x in w):
        return {"status":"UNCERTAIN","reason":"INVALID"}
    if any(y["t"]-x["t"]!=STEP for x,y in zip(w,w[1:])):
        return {"status":"UNCERTAIN","reason":"GAP"}
    if not 2*STEP<=now_ms-w[-1]["t"]<3*STEP:
        return {"status":"UNCERTAIN","reason":"STALE_OR_UNCLOSED"}
    def ratio(v):
        b=sum(x["b"] for x in v); s=sum(x["s"] for x in v)
        return 100*b/(b+s) if b+s>0 else math.nan
    p=[x["p"] for x in w]
    den=sum(abs(y-x) for x,y in zip(p,p[1:]))
    er=abs(p[-1]-p[0])/den if den else 0
    sb=ratio(w[-6:])<=49 and ratio(w[-12:-6])>=51 and p[-1]<min(p[-13:-1]) and er<.3
    return {"status":"UP" if sb else "UNCERTAIN","tags":["SB60-R-RANGE"] if sb else [],"source_t":w[-1]["t"],"decision_slot":w[-1]["t"]+2*STEP,"horizon_minutes":60,"research_only":True}
