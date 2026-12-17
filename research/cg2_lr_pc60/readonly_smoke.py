#!/usr/bin/env python3
"""Pinned real-data smoke; stdout contains fixed PASS/FAIL only. No network, files writes, or activation."""
import argparse, hashlib, json, sys, time
from pathlib import Path
from pc60_shadow import M, read_rows, report, finite, RULE_SHA

SOURCE_LAST=1797532574348
EXPECTED_RULE="5c2fe354c794cb8967cb58cbd73df42f0e43d7eaaaae815ac78bb790605e8fbd"

def require(ok, why):
    if not ok:
        raise ValueError(why)

def file_hash(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def smoke(obs, minute, *, local_mixed=False, now=None):
    now=int(time.time()*1000) if now is None else now
    raw_lines=Path(obs).read_text().splitlines()
    raw_lines=[l for l in raw_lines if l.strip()]
    if not local_mixed:
        require(len(raw_lines)==6625 and all("observed_at_ms" in json.loads(l) and "t" not in json.loads(l) for l in raw_lines),"full pinned raw input required")
    require(RULE_SHA==EXPECTED_RULE,"rule hash drift")
    original=(file_hash(obs),file_hash(minute))
    rows,skipped=read_rows(obs,now)
    require(len(rows)==6624 and rows[-1]["t"]==SOURCE_LAST,"pinned observation corpus mismatch")
    require(skipped==0 if local_mixed else skipped==1,"pinned skipped-row mismatch")
    cache=json.loads(Path(minute).read_text())
    keys=sorted(map(int,cache))
    require(len(keys)==19517 and all(b-a==M for a,b in zip(keys,keys[1:])),"minute cache incomplete")
    for k in keys:
        v=cache[str(k)]
        require(isinstance(v,list) and len(v)==3 and all(finite(x) and x>0 for x in v) and v[1]<=v[2]<=v[0] and k%M==0 and k+M<=now,"invalid or future candle")
    replay=report(rows,cache,now)
    # Compare the entire ordered historical event/result fingerprint; do not publish
    # private research scores, raw event timestamps or net returns in this public script.
    def result(v):
        return None if v is None else [v["result"],format(v["raw_pct"],".8f"),format(v["net_pct"],".8f")]
    proof=[[e["id"],result(e["verification"]["snapshot"]),result(e["verification"]["minute"])] for e in replay["events"]]
    fingerprint=hashlib.sha256(json.dumps(proof,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    require(fingerprint=="e27eb0eab347a3f6a9dbd5c281ede487edc8e1211a77107cfac03f0153b84478","historical reproduction fingerprint mismatch")
    forward=report(rows,cache,now,activation=SOURCE_LAST)
    require(not forward["events"] and not forward["telegram_enabled"] and not forward["formal_scores_written"],"historical events leaked to forward")
    require(original==(file_hash(obs),file_hash(minute)),"source input changed")
    return True

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--observations",required=True)
    p.add_argument("--minute-cache",required=True)
    p.add_argument("--local-mixed-projection",action="store_true",help="local test ONLY (partial raw + earlier projection)")
    p.add_argument("--now-ms",type=int)
    a=p.parse_args()
    # Never allow locally supplied time or mixed projection to bypass the actual CI check.
    if a.now_ms is not None and not a.local_mixed_projection:
        p.error("explicit timestamp only allowed for local mixed-projection test")
    try:
        smoke(a.observations,a.minute_cache,local_mixed=a.local_mixed_projection,now=a.now_ms)
    except Exception:
        # Deliberately do not print exception, paths, record contents or private scores in public CI.
        print("PC60 pinned read-only smoke: FAIL",file=sys.stderr)
        return 1
    print("PC60 pinned read-only smoke: PASS")
    return 0

if __name__=="__main__":
    raise SystemExit(main())
