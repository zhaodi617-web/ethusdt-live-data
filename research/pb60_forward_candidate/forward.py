"""Shadow-only isolated state and per-run journal. No Telegram or order access."""
import argparse, copy, json, os, re, subprocess, time
from pathlib import Path
from pb60 import initialize,evaluate,summary,rows_from,bars_from,MAX_LAG,M

def serial(path,data):
    tmp=path.with_name(path.name+".tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False,sort_keys=True,allow_nan=False)+"\n",encoding="utf-8")
    os.replace(tmp,path)

def read_git(root,path):
    ref=subprocess.check_output(["git","-C",str(root),"rev-parse","HEAD"],text=True).strip()
    sha=subprocess.check_output(["git","-C",str(root),"rev-parse",f"{ref}:{path}"],text=True).strip()
    raw=subprocess.check_output(["git","-C",str(root),"show",f"{ref}:{path}"])
    return json.loads(raw),sha,int(time.time()*1000),ref

def cycle(state,doc,m,f,now,evidence,mode,upstream):
    # Upstream failure is a journal record, NEVER a replacement observation.
    if upstream not in ("success","manual"):
        return state,dict(status="UPSTREAM_"+upstream.upper(),scoring=False)
    rr=rows_from(doc); bb=bars_from(m,f)
    if not rr or not bb: raise ValueError("empty source")
    t=rr[-1]["time"]
    end=(t-M)//M*M-M
    age=now-t
    avail=sum(end-i*M in bb for i in range(60))
    base=dict(source_age_ms=age,latest_source_time=t,minute_count=avail,
              latest_source_has_directions=bool(rr[-1].get("directions")),scoring=False)
    if mode=="initialize":
        if state is not None: raise ValueError("already initialized")
        if not 0<=age<=MAX_LAG or avail!=60:
            return None,dict(base,status="INITIALIZATION_BLOCKED")
        return initialize(doc,now,evidence),dict(base,status="INITIALIZED_NO_BACKFILL")
    if state is None: return None,dict(base,status="NOT_INITIALIZED")
    ns=evaluate(state,doc,(m,f),now,evidence)
    appended=ns["events"][len(state["events"]):]
    status="STALE_SOURCE" if age>MAX_LAG else "MISSING_MINUTES" if avail!=60 else "WARMUP_OR_GAP" if not rr[-1].get("directions") else "OBSERVED"
    return ns,dict(base,status=status,new_opportunities=len(appended),
                   new_decisions=[{"id":e["id"],"status":e["status"]} for e in appended],
                   summary=summary(ns),scoring=True)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--public-root");p.add_argument("--private-root");p.add_argument("--ledger-dir",required=True)
    p.add_argument("--stage-dir",required=True);p.add_argument("--mode",choices=["initialize","observe"],required=True)
    p.add_argument("--upstream",choices=["success","manual","failure","cancelled","skipped","timed_out","neutral","action_required","stale","startup_failure"],required=True)
    p.add_argument("--run-id",required=True);p.add_argument("--attempt",required=True)
    a=p.parse_args()
    if not re.fullmatch(r"[1-9][0-9]*",a.run_id) or not re.fullmatch(r"[1-9][0-9]*",a.attempt):
        raise SystemExit("invalid run identity")
    ledger=Path(a.ledger_dir); stage=Path(a.stage_dir); stage.mkdir(parents=True,exist_ok=True)
    key=f"{a.run_id}-{a.attempt}.json"; journal=ledger/"journal"/key
    if journal.exists(): raise SystemExit("duplicate run identity")
    old=json.loads((ledger/"state.json").read_text()) if (ledger/"state.json").exists() else None
    report=dict(run_id=a.run_id,attempt=a.attempt,upstream=a.upstream,mode=a.mode,model="PB60-shadow-1.0",
                recorded_at_ms=int(time.time()*1000),telegram_enabled=False)
    rc=0
    try:
        if a.upstream not in ("manual","success"):
            new,detail=cycle(old,None,None,None,0,None,a.mode,a.upstream)
        else:
            d,ds,dt,dc=read_git(a.public_root,"research/v1_adaptive_audit/state.json")
            m,ms,mt,mc=read_git(a.private_root,"research/advantage_portfolio_v1/minute_cache.json")
            f,fs,ft,fc=read_git(a.private_root,"research/fast_verify_minutes_v1/bars.json")
            if mc!=fc: raise ValueError("split private commit")
            now=int(time.time()*1000)
            ev=dict(source_read_ms=dt,minutes_read_ms=max(mt,ft),source_sha=ds,minutes_sha=ms,
                    fast_sha=fs,minute_main_read_ms=mt,minute_fast_read_ms=ft,source_commit=dc,minute_commit=mc)
            new,detail=cycle(old,d,m,f,now,ev,a.mode,a.upstream)
            report["evidence"]=ev
        report.update(detail)
        if new is not None and new!=old: serial(stage/"state.json",new)
        if report["status"]=="INITIALIZATION_BLOCKED": rc=2
    except Exception as error:
        # Avoid leaking private content/credential-bearing shell messages.
        report.update(status="ENGINE_FAILURE",error_type=type(error).__name__,scoring=False)
        rc=2
    serial(stage/key,report)
    print("PB60 shadow status:",report["status"])
    return rc
if __name__=="__main__":raise SystemExit(main())
