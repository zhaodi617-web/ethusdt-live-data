#!/usr/bin/env python3
"""Independent PC60 forward ledger candidate; local files only; no network or notification."""
import argparse, hashlib, json, re, time
from pathlib import Path
from pc60_shadow import M, VERSION, RULE_SHA, read_rows, report, finite
SCHEMA="pc60-forward-ledger-v1"
FRESH_MS=10*M
SCORE_FIELDS=("snapshot","minute","visible_fixed","visible_rolling")
def require(ok,reason):
    if not ok: raise ValueError(reason)
def sha(b): return hashlib.sha256(b).hexdigest()
def validate_source_commit(commit):
    require(isinstance(commit,str) and bool(re.fullmatch(r"[0-9a-f]{40}",commit)),"INVALID_SOURCE_COMMIT")
def read_cache(path,now):
    raw=Path(path).read_bytes(); c=json.loads(raw);require(isinstance(c,dict),"INVALID_CACHE")
    ks=[]
    for k,v in c.items():
        require(k.isdigit(),"INVALID_BAR_TIME");t=int(k)
        require(t%M==0 and t+M<=now,"FUTURE_OR_UNALIGNED_BAR")
        require(isinstance(v,list) and len(v)==3 and all(finite(x) and x>0 for x in v) and v[1]<=v[2]<=v[0],"INVALID_BAR")
        ks.append(t)
    return c,dict(sha256=sha(raw),first_ms=min(ks) if ks else None,last_close_ms=max(ks)+M if ks else None,count=len(ks))
def read_verified_cache(base_path,fast_path,now):
    base,meta=read_cache(base_path,now)
    meta["base_sha256"]=meta["sha256"]
    meta["fast_cache_status"]="NOT_CONFIGURED" if fast_path is None else "MISSING"
    if fast_path is None or not Path(fast_path).is_file():
        return base,meta
    fast,fmeta=read_cache(fast_path,now)
    overlap=set(base)&set(fast)
    require(all(base[k]==fast[k] for k in overlap),"CACHE_OVERLAP_CONFLICT")
    meta.update(fast_sha256=fmeta["sha256"],fast_count=fmeta["count"],
                overlap_count=len(overlap),fast_last_close_ms=fmeta["last_close_ms"])
    if not overlap:
        # Do not assume cross-cache consistency if there is no overlapping bar.
        meta["fast_cache_status"]="NO_OVERLAP"
        return base,meta
    merged={**base,**fast}
    ks=[int(k) for k in merged]
    meta.update(sha256=sha(json.dumps(merged,sort_keys=True,separators=(",",":"),allow_nan=False).encode()),
                first_ms=min(ks),last_close_ms=max(ks)+M,count=len(ks),
                fast_cache_status="MATCHED",fast_added_count=len(merged)-len(base))
    return merged,meta
def need_time(t):return ((int(t)+M-1)//M)*M
def classify_missing(result,t,now,cache_meta):
    if result is not None:return "VERIFIED"
    target_close=need_time(t)
    if now<target_close:return "PENDING"
    if cache_meta["last_close_ms"] is None or cache_meta["last_close_ms"]<target_close:return "WAITING_CACHE"
    return "MISSING_ENDPOINT"
def summarize(events,key,*,timely_only=False):
    ev=[e for e in events if not timely_only or e.get("timely")]
    xs=[e["verification"].get(key) for e in ev];valid=[v for v in xs if v is not None]
    return dict(opportunities=len(ev),verified=len(valid),hit=sum(v["result"]=="HIT" for v in valid),miss=sum(v["result"]=="MISS" for v in valid),flat=sum(v["result"]=="FLAT" for v in valid),net_mean_pct=sum(v["net_pct"] for v in valid)/len(valid) if valid else None,positive_net=sum(v["net_pct"]>0 for v in valid))
def compute(rows,cache,cache_meta,raw,source_commit,now,mode,previous=None,run_id="0",attempt="1"):
    validate_source_commit(source_commit)
    require(rows and rows[-1]["t"]<=now,"MISSING_OR_FUTURE_SOURCE")
    require(now-rows[-1]["t"]<=FRESH_MS,"STALE_SOURCE")
    if mode=="initialize":
        require(previous is None,"ALREADY_INITIALIZED")
        activation=now;prev_core=None;last_source=None
    else:
        require(mode=="observe" and previous is not None,"NOT_INITIALIZED")
        require(previous.get("schema")==SCHEMA and previous.get("rule_sha256")==RULE_SHA,"STATE_VERSION_MISMATCH")
        require(previous["last_run_ms"]<=now,"CLOCK_MOVED_BACKWARD")
        watermark=previous["source"]
        require(len(raw)>=watermark["byte_length"] and sha(raw[:watermark["byte_length"]])==watermark["sha256"],"SOURCE_PREFIX_CHANGED")
        activation=previous["activation_ms"];prev_core=previous["core"];last_source=watermark["last_observed_ms"]
    core=report(rows,cache,now,activation,prev_core)
    old={e["id"]:e for e in prev_core["events"]} if prev_core else {}
    for e in core["events"]:
        e["timely"]=not e["late_discovery"] and not e["expired_when_seen"]
        v=e["verification"]
        # Verified values are immutable. If a later cache omits them, retain the
        # locked result; if values conflict, stop and preserve preceding state.
        if e["id"] in old:
            ov=old[e["id"]]["verification"]
            for k in SCORE_FIELDS:
                if ov.get(k) is not None:
                    require(v.get(k) is None or v[k]==ov[k],"VERIFIED_RESULT_CHANGED")
                    v[k]=ov[k]
        v["minute_status"]=classify_missing(v["minute"],e["target"],now,cache_meta)
        v["visible_fixed_status"]="EXPIRED_AT_DISCOVERY" if e["expired_when_seen"] else classify_missing(v.get("visible_fixed"),e["target"],now,cache_meta)
        v["visible_rolling_status"]=classify_missing(v.get("visible_rolling"),e["first_seen_ms"]+60*M,now,cache_meta)
    events=core["events"]
    new_rows=[r["t"] for r in rows if last_source is not None and r["t"]>last_source]
    gaps=[]
    if last_source is not None:
        for a,b in zip([last_source]+new_rows,new_rows):
            if b-a>FRESH_MS:gaps.append([a,b])
    summary=dict(signal_count=len(events),timely_count=sum(e["timely"] for e in events),late_count=sum(not e["timely"] for e in events),source_minute=summarize(events,"minute"),visible_fixed_timely=summarize(events,"visible_fixed",timely_only=True),visible_rolling_timely=summarize(events,"visible_rolling",timely_only=True))
    out=dict(schema=SCHEMA,rule_sha256=RULE_SHA,activation_ms=activation,last_run_ms=now,source=dict(commit=source_commit,sha256=sha(raw),byte_length=len(raw),last_observed_ms=rows[-1]["t"]),cache=cache_meta,core=core,summary=summary)
    journal=dict(schema=SCHEMA,run_id=run_id,attempt=attempt,mode=mode,status="OK",run_ms=now,source_commit=source_commit,source_last_ms=rows[-1]["t"],source_age_ms=now-rows[-1]["t"],new_observations=len(new_rows),source_gaps=gaps,previous_run_gap_ms=now-previous["last_run_ms"] if previous else None,new_signals=len(events)-len(old),summary=summary)
    return out,journal
def write_new(p,obj):
    # Journal must be unique: refuse to overwrite an earlier run record.
    with p.open("x",encoding="utf-8") as f:json.dump(obj,f,indent=2,allow_nan=False);f.write("\n")
def main():
    p=argparse.ArgumentParser();p.add_argument("--observations",required=True);p.add_argument("--minute-cache",required=True);p.add_argument("--fast-minute-cache");p.add_argument("--out-dir",required=True);p.add_argument("--mode",required=True,choices=["initialize","observe"]);p.add_argument("--source-commit",required=True);p.add_argument("--run-id",required=True);p.add_argument("--attempt",required=True);a=p.parse_args()
    require(re.fullmatch(r"[0-9]+",a.run_id) and re.fullmatch(r"[0-9]+",a.attempt),"INVALID_RUN_ID")
    out=Path(a.out_dir);out.mkdir(parents=True,exist_ok=True);jn=out/"journal";jn.mkdir(exist_ok=True)
    journal_path=jn/f"{a.run_id}-{a.attempt}.json";state_path=out/"state.json"
    require(not journal_path.exists(),"DUPLICATE_RUN")
    now=int(time.time()*1000)
    try:
        raw=Path(a.observations).read_bytes();rows,skipped=read_rows(a.observations,now)
        cache,meta=read_verified_cache(a.minute_cache,a.fast_minute_cache,now)
        prev=json.loads(state_path.read_text()) if state_path.exists() else None
        state,journal=compute(rows,cache,meta,raw,a.source_commit,now,a.mode,prev,a.run_id,a.attempt);journal["invalid_price_rows"]=skipped
        tmp=out/"state.json.tmp";tmp.write_text(json.dumps(state,indent=2,allow_nan=False)+"\n")
        write_new(journal_path,journal);tmp.replace(state_path);print("PC60 independent forward audit: OK")
    except Exception as e:
        # Store only fixed machine-readable reason codes; no traceback, tokens or source data in logs.
        reason=str(e)
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,79}",reason): reason="INPUT_OR_ENGINE_FAILURE"
        if journal_path.exists():journal_path.unlink()
        (out/"state.json.tmp").unlink(missing_ok=True)
        write_new(journal_path,dict(schema=SCHEMA,run_id=a.run_id,attempt=a.attempt,mode=a.mode,status="FAIL",run_ms=now,source_commit=a.source_commit,reason=reason))
        print("PC60 independent forward audit: FAIL")
        return 2
    return 0
if __name__=="__main__":raise SystemExit(main())
