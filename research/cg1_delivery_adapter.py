"""CG1 production adapter candidate. No invocation by import; explicit CLI mode only."""
import argparse
import json
import os
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cg_direction_telegram as notifier
from research.cg1_delivery_isolation_candidate import BRANCH, FILE, GitLedger, run_cycle, validate_ids

def read_ids(path):
    ids=json.loads(path.read_text())['sent_events']
    result=validate_ids(ids)
    if len(result)!=len(ids):
        raise ValueError('duplicate legacy IDs')
    return result

def now_ms():
    return time.time_ns()//1000000

def legacy_ids(public,private):
    return sorted(read_ids(public/'cg_direction_telegram_state.json')|read_ids(private/FILE))

def make_collect(private,clock):
    source=private/'models/cg_v1'
    pred=source/'cg_direction_v1_predictions.jsonl'
    ver=source/'cg_direction_v1_verifications.jsonl'
    if not pred.is_file() or not ver.is_file():
        raise RuntimeError('required private CG1 data missing')
    def collect(sent):
        with TemporaryDirectory() as d:
            state=Path(d)/'state.json'
            state.write_text(json.dumps({'sent_events':sorted(sent)}))
            with patch.multiple(notifier,PREDICTIONS=pred,VERIFICATIONS=ver,STATE=state):
                events=notifier.collect_events(clock())
        return [(t,k,m,notifier.PREDICTION_AGE_MS if k.startswith('prediction:')
                 else notifier.VERIFICATION_AGE_MS) for t,k,m in events]
    return collect

def execute(public,private,store,clock=now_ms,send=None):
    if send is None:
        raise RuntimeError('explicit transport required')
    result=run_cycle(store,legacy_ids(public,private),make_collect(private,clock),send,clock)
    records=result.get('delivery_records',{})
    return {'known_ids':len(result['sent_events']),
            'ack':sum(x['status']=='ACK' for x in records.values()),
            'unresolved':sum(x['status'] in ('CLAIMED','UNKNOWN') for x in records.values()),
            'expired':sum(x['status']=='EXPIRED' for x in records.values())}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--public',type=Path,required=True)
    p.add_argument('--private',type=Path,required=True)
    p.add_argument('--isolated',type=Path,required=True)
    p.add_argument('--mode',choices=['read-only','send'],required=True)
    a=p.parse_args()
    if a.mode=='read-only':
        from research.cg1_delivery_cutover_plan import compare
        print(json.dumps(compare(a.public,a.private,a.isolated,now_ms()),sort_keys=True))
        return
    if os.environ.get('GITHUB_REPOSITORY')!='zhaodi617-web/ethusdt-live-data' or os.environ.get('GITHUB_REF')!='refs/heads/main' or os.environ.get('CG1_ISOLATED_SEND_AUTHORIZED')!='true':
        raise RuntimeError('isolated production transport not authorized')
    # No fallback to the previous sender. If storage is unavailable, fail closed.
    store=GitLedger(a.isolated)
    print(json.dumps(execute(a.public,a.private,store,send=notifier.send_message),sort_keys=True))

if __name__=='__main__':
    main()
