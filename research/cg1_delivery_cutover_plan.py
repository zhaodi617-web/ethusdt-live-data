"""Read-only migration gate for CG1. No Telegram, Git push, or activation path."""
import argparse
import json
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cg_direction_telegram as old
from research.cg1_delivery_isolation_candidate import FILE, VERSION, validate_ids


def read_state(path):
    data = json.loads(path.read_text())
    ids = validate_ids(data['sent_events'])
    if len(ids) != len(data['sent_events']):
        raise ValueError('duplicate IDs in source ledger')
    return data, ids


def compare(public, private, isolated, now):
    public, private, isolated = map(Path, (public, private, isolated))
    _, legacy = read_state(public / 'cg_direction_telegram_state.json')
    _, main = read_state(private / FILE)
    candidate, current = read_state(isolated / FILE)
    known = main | legacy
    records = candidate.get('delivery_records', {})
    if not isinstance(records, dict) or candidate.get('delivery_version', VERSION) != VERSION:
        raise ValueError('invalid isolated record version')
    if any(not isinstance(r, dict) or r.get('status') not in
           ('CLAIMED', 'ACK', 'UNKNOWN', 'EXPIRED') for r in records.values()):
        raise ValueError('invalid isolated status')
    if any(r['status'] == 'ACK' and k not in current for k, r in records.items()):
        raise ValueError('missing isolated acknowledged ID')
    source = private / 'models/cg_v1'
    pred = source / 'cg_direction_v1_predictions.jsonl'
    ver = source / 'cg_direction_v1_verifications.jsonl'
    def select(ids):
        with TemporaryDirectory() as d:
            state = Path(d) / 'state.json'
            state.write_text(json.dumps({'sent_events': sorted(ids)}))
            with patch.multiple(old, PREDICTIONS=pred, VERIFICATIONS=ver, STATE=state), \
                 patch('urllib.request.urlopen', side_effect=AssertionError('network forbidden')):
                return {key: (created, old.format_notification(message))
                        for created, key, message in old.collect_events(now) if key not in ids}
    before = select(known)
    after = {k: v for k, v in select(known | current).items() if k not in records}
    # No automatic activation. A real cutover also needs exclusive writer ownership,
    # a fresh checkout, and a reviewed integration/rollback plan.
    return dict(
        legacy_ids=len(legacy), private_main_ids=len(main), isolated_ids=len(current),
        missing_on_isolated=len(known-current), extra_on_isolated=len(current-known),
        old_eligible=len(before), isolated_eligible=len(after),
        matching_messages=before==after,
        unresolved=sum(r['status'] in ('CLAIMED','UNKNOWN') for r in records.values()),
        activation_authorized=False, read_only=True, simulated_sends=0,
        telegram_requests=0, private_writes=0,
        ready_for_review=(known<=current and before==after and not records))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--public',type=Path,required=True)
    p.add_argument('--private',type=Path,required=True)
    p.add_argument('--isolated',type=Path,required=True)
    p.add_argument('--asof-ms',type=int,default=None)
    a=p.parse_args()
    print(json.dumps(compare(a.public,a.private,a.isolated,
                             a.asof_ms if a.asof_ms is not None else time.time_ns()//1000000),
                     sort_keys=True))


if __name__=='__main__':
    main()
