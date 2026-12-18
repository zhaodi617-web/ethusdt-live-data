"""Frozen PB60 shadow candidate. Pure local engine; no network, orders or Telegram."""
import copy, hashlib, json, math
from collections import Counter

M = 60000
H = 60*M
VERSION = "V1-D-PB60-shadow-1.0"
SOURCE_VERSION = "v1_adaptive_audit_1.0_frozen"
SOURCE_PARAMS = {"fast10":.0015,"fast5":.0005,"acceleration":.001,"candle_vote":.0005,"volume_confirm":1.2,"large_move":.005,"neutral":.0005,"observation_tolerance_ms":90000}
MAX_LAG = 3*M
OUTCOME_TTL = 24*H
FEATURES = ("time","quote_time","price","target","directions","adaptive_reason",
            "r5","r10","previous_r10","acceleration","original_score")
def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, allow_nan=False,
        separators=(",",":")).encode()).hexdigest()

def ceiling(t):
    return ((t+M-1)//M)*M

def finite(x):
    return type(x) in (int,float) and math.isfinite(x)

def rows_from(doc):
    if (doc.get("version") != SOURCE_VERSION or doc.get("parameters") != SOURCE_PARAMS or doc.get("simulation_only") is not True
        or doc.get("telegram_enabled") is not False or doc.get("live_order_allowed") is not False
        or not isinstance(doc.get("rows"),list)):
        raise ValueError("source identity")
    rows = doc["rows"]
    times = [r["time"] for r in rows]
    if any(type(t)!=int or t<=0 for t in times) or any(a>=b for a,b in zip(times,times[1:])):
        raise ValueError("source timestamps")
    return rows

def prefix(rows):
    return digest([{k:r.get(k) for k in FEATURES} for r in rows])

def bars_from(*caches):
    m={}
    for cache in caches:
        for key,value in cache.items():
            t=int(key)
            if t<=0 or t%M or len(value)!=3 or any(not finite(x) or x<=0 for x in value):
                raise ValueError("invalid bar")
            hi,lo,c=value
            if not lo<=c<=hi:
                raise ValueError("invalid OHLC")
            b=tuple(value)
            if t in m and m[t]!=b:
                raise ValueError("conflicting confirmed bar")
            m[t]=b
    return m

def gate(row,bars):
    t=row["time"]; end=(t-M)//M*M-M
    keys=[end-i*M for i in reversed(range(60))]
    if any(k not in bars for k in keys):
        return {"status":"MISSING_INPUT","input_start":keys[0],"input_end":end+M}
    recent=[bars[k] for k in keys]
    hi=max(x[0] for x in recent); lo=min(x[1] for x in recent)
    c=recent[-1][2]; old_hi=max(x[0] for x in recent[:30])
    if hi<=lo: return {"status":"INVALID_RANGE"}
    p=(c-lo)/(hi-lo)
    a=row["directions"].get("A_original")
    if type(a)!=int or a not in (-1,0,1): status="INVALID_SOURCE"
    elif a>0: status="REJECT_ORIGINAL_UP"
    elif p<2/3: status="REJECT_POSITION"
    elif c>old_hi: status="REJECT_PRIOR_HIGH"
    else: status="ACCEPT"
    return {"status":status,"position":p,"close":c,"older_high":old_hi,
            "input_start":keys[0],"input_end":end+M,
            "input_hash":digest([[k,bars[k]] for k in keys])}

def evidence_ok(evidence,now):
    for k in ("source_read_ms","minutes_read_ms"):
        if type(evidence.get(k))!=int or not 0<=now-evidence[k]<=M:
            raise ValueError("read evidence stale or future: "+k)
    for k in ("source_sha","minutes_sha","fast_sha"):
        s=evidence.get(k)
        if not isinstance(s,str) or len(s)!=40 or any(c not in "0123456789abcdef" for c in s):
            raise ValueError("missing immutable snapshot identifier "+k)

def initialize(doc,now,evidence):
    evidence_ok(evidence,now)
    rows=rows_from(doc)
    if rows and rows[-1]["time"]>evidence["source_read_ms"]: raise ValueError("future source")
    return {"version":VERSION,"activated_at":now,"count":len(rows),"prefix":prefix(rows),
            "last_time":rows[-1]["time"] if rows else 0,"next_allowed":now,
            "events":[],"gap_slots":0,"preactivation_rows":0,"locked_rows":0,
            "last_run_ms":now,"initial_evidence":dict(evidence),"telegram_enabled":False}

def evaluate(state,doc,caches,now,evidence):
    """No writes. Return a new ledger only on success. Decision uses captured snapshot.
    Actual first-visible timestamp is a read-completion upper bound, not Telegram arrival."""
    evidence_ok(evidence,now)
    if state.get("version")!=VERSION or state.get("telegram_enabled") is not False:
        raise ValueError("state identity")
    if now<state["last_run_ms"]: raise ValueError("clock rollback")
    rows=rows_from(doc)
    if len(rows)<state["count"] or prefix(rows[:state["count"]])!=state["prefix"]:
        raise ValueError("source regression or historical rewrite")
    if rows and rows[-1]["time"]>evidence["source_read_ms"]: raise ValueError("future source")
    bars=bars_from(*caches)
    s=copy.deepcopy(state)
    # Fixed observed D opportunity clock: reject/late/missing still consumes 60m.
    for r in rows[s["count"]:]:
        t=r["time"]
        last=s["last_time"]
        if last: s["gap_slots"]+=max(0,t//(5*M)-last//(5*M)-1)
        s["last_time"]=t
        if t<s["activated_at"]:
            s["preactivation_rows"]+=1; continue
        ds=r.get("directions") or {}
        if type(ds.get("D_adaptive")) is not int or ds.get("D_adaptive")!=1 or r.get("adaptive_reason")!="FRESH_ACCELERATION":
            continue
        if t<s["next_allowed"]:
            s["locked_rows"]+=1; continue
        s["next_allowed"]=t+H
        event={"id":str(t),"source_time":t,"target":t+H,"decision_ms":now,
               "source_reference":r.get("price"),"delay_ms":now-t,
               "source_quote_ms":r.get("quote_time"),"evidence":dict(evidence)}
        if (r.get("target")!=t+H or type(r.get("quote_time"))!=int or
                not 0<=t-r["quote_time"]<=3*M or not finite(r.get("price")) or r["price"]<=0):
            event["status"]="INVALID_SOURCE"
        elif now-t>MAX_LAG:
            event["status"]="LATE"
        else:
            event.update(gate(r,{k:v for k,v in bars.items() if k+M<=evidence["minutes_read_ms"]}))
            if event["status"]=="ACCEPT":
                # No retrospective entry from before the actual decision.
                event["entry_bar_start"]=ceiling(now)
                event["exit_bar_start"]=ceiling(t+H)
                event["outcome"]="PENDING"
        s["events"].append(event)
    # Outcome never changes acceptance. Exact bars only; absence remains pending until TTL.
    for e in s["events"]:
        if e.get("outcome")!="PENDING": continue
        a,b=e["entry_bar_start"],e["exit_bar_start"]
        if evidence["minutes_read_ms"]<b+M: continue
        if a not in bars or b not in bars:
            if now>=b+M+OUTCOME_TTL: e["outcome"]="MISSING_OUTCOME"
            continue
        entry=bars[a][2]; exitp=bars[b][2]; ret=exitp/entry-1
        # Entry price is a bar close: adverse excursion starts with next bar.
        # High/low in the entry bar occurred before entry and must not be used.
        path=[bars[k] for k in range(a+M,b+M,M) if k in bars]
        e.update(outcome="HIT" if ret>.0005 else "MISS" if ret<-.0005 else "FLAT",
                 entry_price=entry,exit_price=exitp,gross_return=ret,net_proxy=ret-.001,
                 verified_ms=now,verification_evidence=dict(evidence),
                 complete_path=len(path)==(b-a)//M,
                 adverse_proxy=(min(x[1] for x in path)/entry-1) if len(path)==(b-a)//M and path else None)
    s.update(count=len(rows),prefix=prefix(rows),last_run_ms=now)
    return s

def summary(state):
    e=state["events"]; statuses=Counter(x["status"] for x in e)
    acc=[x for x in e if x["status"]=="ACCEPT"]
    out=Counter(x.get("outcome") for x in acc)
    resolved=[x for x in acc if x.get("outcome") in ("HIT","MISS","FLAT")]
    direction=out["HIT"]+out["MISS"]
    return {"fixed_opportunities":len(e),"statuses":dict(statuses),
            "accepted":len(acc),"outcomes":dict(out),"valid_directions":direction,
            "direction_rate":out["HIT"]/direction if direction else None,
            "positive_net":sum(x["net_proxy"]>0 for x in resolved),
            "mean_net_proxy":sum(x["net_proxy"] for x in resolved)/len(resolved) if resolved else None,
            "unobserved_slot_gaps":state["gap_slots"],"telegram_enabled":False}
