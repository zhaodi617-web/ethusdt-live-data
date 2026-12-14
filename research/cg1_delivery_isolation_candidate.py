"""CG1 isolated delivery ledger candidate. Import only; self-tests never send Telegram.
Not a production activation or a change to eligibility, scores or message text.
"""
import copy
import json
import subprocess
import time
import uuid
from pathlib import Path

BRANCH = 'cg1-delivery-isolation-v1'
FILE = 'models/cg_v1/cg_direction_telegram_state.json'
VERSION = 'cg1_delivery_isolation_candidate_1'


def git(root, *args):
    try:
        p = subprocess.run(['git', '-C', str(root), *args], capture_output=True,
                           text=True, timeout=12, check=True)
        return p.stdout.strip()
    except (subprocess.SubprocessError, OSError):
        raise RuntimeError('isolated git operation failed') from None


class GitLedger:
    """Only the isolated branch is writable; no force push, rebase or main write."""
    def __init__(self, root):
        self.root = Path(root)
        self.head = git(root, 'rev-parse', 'HEAD')
        if self.remote() != self.head:
            raise RuntimeError('checkout not at isolated remote head')

    def remote(self):
        git(self.root, 'fetch', '--quiet', 'origin', 'refs/heads/' + BRANCH)
        return git(self.root, 'rev-parse', 'FETCH_HEAD')

    def load(self):
        return json.loads((self.root / FILE).read_text())

    def save(self, state):
        parent = self.head
        if git(self.root, 'rev-parse', 'HEAD') != parent or self.remote() != parent:
            raise RuntimeError('isolated branch changed; no overwrite')
        path = self.root / FILE
        raw = json.dumps(state, sort_keys=True, allow_nan=False, indent=2) + '\n'
        path.write_text(raw)
        git(self.root, 'add', '--', FILE)
        if git(self.root, 'diff', '--cached', '--name-only') != FILE:
            raise RuntimeError('unexpected staged paths')
        git(self.root, 'commit', '-m', 'Record isolated CG1 delivery transition')
        commit = git(self.root, 'rev-parse', 'HEAD')
        # Retry only the same commit, never another Telegram request. A remote
        # acknowledgement lost in transit is reconciled by exact commit identity.
        for attempt in range(4):
            try:
                remote = self.remote()
            except RuntimeError:
                remote = None
            if remote == commit:
                if git(self.root, 'show', 'FETCH_HEAD:' + FILE) != raw.strip():
                    raise RuntimeError('isolated ledger readback mismatch')
                self.head = commit
                return
            if remote is not None and remote != parent:
                raise RuntimeError('isolated branch diverged; no overwrite')
            if remote == parent and attempt < 3:
                try:
                    git(self.root, 'push', 'origin', 'HEAD:refs/heads/' + BRANCH)
                except RuntimeError:
                    pass
            if attempt < 3:
                time.sleep(attempt + 1)
        raise RuntimeError('isolated ledger durability unconfirmed')


def validate_ids(ids):
    if not isinstance(ids, list) or any(not isinstance(x, str) for x in ids):
        raise ValueError('invalid legacy event ids')
    return set(ids)


def run_cycle(store, legacy_ids, collect, send, clock):
    """collect receives acknowledged IDs, returns (created_ms,id,text,max_age_ms).
    send returns a validated Telegram API receipt, not phone delivery evidence.
    An uncertain or preexisting claim is NEVER permission to send again.
    """
    state = store.load()
    sent = validate_ids(state['sent_events'])
    records = state.get('delivery_records', {})
    if not isinstance(records, dict) or state.get('delivery_version', VERSION) != VERSION:
        raise ValueError('invalid delivery state')
    if any(not isinstance(r, dict) or r.get('status') not in
           ('CLAIMED', 'ACK', 'UNKNOWN', 'EXPIRED') for r in records.values()):
        raise ValueError('invalid delivery record')
    if any(r['status'] == 'ACK' and k not in sent for k, r in records.items()):
        raise ValueError('acknowledgement missing from sent IDs')
    merged = sent | validate_ids(legacy_ids)
    if merged != sent:
        state['sent_events'] = sorted(merged)
        store.save(state)
    sent = merged
    state['delivery_version'] = VERSION
    state['delivery_records'] = records
    for created, event_id, message, max_age in collect(set(sent)):
        if event_id in sent or event_id in records:
            continue
        now = clock()
        if not 0 <= now - created <= max_age:
            continue
        # Unique owner avoids two concurrent identical Git commits granting both send permission.
        record = {'status': 'CLAIMED', 'claimed_ms': now, 'claim_id': uuid.uuid4().hex}
        records[event_id] = record
        store.save(state)  # remote confirmation MUST precede transport
        if not 0 <= clock() - created <= max_age:
            record['status'] = 'EXPIRED'
            store.save(state)
            continue
        try:
            attempted = clock()
            if not 0 <= attempted - created <= max_age:
                record['status'] = 'EXPIRED'
                store.save(state)
                continue
            receipt = send(message)
            settled = clock()
            if (not isinstance(receipt, dict) or type(receipt.get('message_id')) is not int
                    or receipt['message_id'] <= 0 or type(receipt.get('telegram_date_ms')) is not int
                    or not attempted - 999 <= receipt['telegram_date_ms'] <= settled):
                raise ValueError('invalid receipt')
        except Exception:
            record.update(status='UNKNOWN', settled_ms=clock())
            store.save(state)
            raise RuntimeError('delivery unconfirmed; do not resend') from None
        record.update(status='ACK', attempted_ms=attempted, settled_ms=settled, message_id=receipt['message_id'],
                      telegram_date_ms=receipt['telegram_date_ms'])
        sent.add(event_id)
        state['sent_events'] = sorted(sent)
        store.save(state)  # if this fails the durable CLAIMED blocks duplicate transport
    return state


def self_test():
    import tempfile
    import unittest
    from unittest.mock import patch

    class Memory:
        def __init__(self, fail=0):
            self.state = {'sent_events': []}
            self.n = 0
            self.fail = fail
        def load(self):
            return copy.deepcopy(self.state)
        def save(self, s):
            self.n += 1
            if self.n == self.fail:
                raise RuntimeError('simulated save failure')
            self.state = copy.deepcopy(s)

    class Tests(unittest.TestCase):
        def setUp(self):
            self.calls = 0
            self.store = Memory()
            self.now = 1000
        def collect(self, sent):
            return [(900, 'prediction:1', 'test', 1000)]
        def send(self, text):
            self.calls += 1
            self.assertEqual(self.store.state['delivery_records']['prediction:1']['status'], 'CLAIMED')
            return {'message_id': 123, 'telegram_date_ms': 1000}
        def cycle(self, legacy=None, send=None):
            return run_cycle(self.store, legacy or [], self.collect, send or self.send, lambda: self.now)
        def test_claim_before_send_and_dedup(self):
            self.cycle(); self.cycle()
            self.assertEqual(self.calls, 1)
            self.assertEqual(self.store.state['sent_events'], ['prediction:1'])
        def test_preclaim_failure_no_send(self):
            self.store.fail = 1
            with self.assertRaises(RuntimeError): self.cycle()
            self.assertEqual(self.calls, 0)
        def test_ack_save_failure_no_resend(self):
            self.store.fail = 2
            with self.assertRaises(RuntimeError): self.cycle()
            self.cycle()
            self.assertEqual(self.calls, 1)
            self.assertEqual(self.store.state['delivery_records']['prediction:1']['status'], 'CLAIMED')
            self.assertEqual(self.store.state['sent_events'], [])
        def test_transport_unknown_no_resend(self):
            def uncertain(_):
                self.calls += 1
                raise TimeoutError()
            with self.assertRaises(RuntimeError): self.cycle(send=uncertain)
            self.cycle()
            self.assertEqual(self.calls, 1)
            self.assertEqual(self.store.state['delivery_records']['prediction:1']['status'], 'UNKNOWN')
        def test_legacy_no_replay(self):
            self.cycle(legacy=['prediction:1'])
            self.assertEqual(self.calls, 0)
        def test_expired_after_claim(self):
            times = iter([1000, 2000])
            run_cycle(self.store, [], self.collect, self.send, lambda: next(times))
            self.assertEqual(self.calls, 0)
            self.assertEqual(self.store.state['delivery_records']['prediction:1']['status'], 'EXPIRED')
        def test_unique_claim_owner(self):
            self.cycle()
            first = self.store.state['delivery_records']['prediction:1']['claim_id']
            self.store = Memory()
            self.cycle()
            second = self.store.state['delivery_records']['prediction:1']['claim_id']
            self.assertNotEqual(first, second)
        def test_future_receipt_no_resend(self):
            def invalid(_):
                self.calls += 1
                return {'message_id': 1, 'telegram_date_ms': 999999}
            with self.assertRaises(RuntimeError): self.cycle(send=invalid)
            self.cycle()
            self.assertEqual(self.calls, 1)
            self.assertEqual(self.store.state['delivery_records']['prediction:1']['status'], 'UNKNOWN')
        def test_main_churn_cannot_block_isolated_claim_or_ack(self):
            with tempfile.TemporaryDirectory() as d, patch('time.sleep'):
                root=Path(d); bare=root/'bare'; writer=root/'writer'; other=root/'other'
                subprocess.run(['git','init','--bare','-q',str(bare)],check=True)
                subprocess.run(['git','clone','-q',str(bare),str(writer)],check=True,capture_output=True)
                git(writer,'config','user.name','Synthetic');git(writer,'config','user.email','synthetic@example.invalid')
                git(writer,'checkout','-b','main')
                p=writer/FILE;p.parent.mkdir(parents=True);p.write_text('{"sent_events": []}\n')
                git(writer,'add',FILE);git(writer,'commit','-m','baseline');git(writer,'push','origin','main')
                git(writer,'checkout','-b',BRANCH);git(writer,'push','origin',BRANCH)
                subprocess.run(['git','clone','-q','-b','main',str(bare),str(other)],check=True,capture_output=True)
                git(other,'config','user.name','Synthetic');git(other,'config','user.email','synthetic@example.invalid')
                store=GitLedger(writer)
                def churn(n):
                    (other/'unrelated.txt').write_text(str(n))
                    git(other,'add','unrelated.txt');git(other,'commit','-m','main update '+str(n));git(other,'push','origin','main')
                churn(1)
                def send(_):
                    churn(2);churn(3)
                    return {'message_id':1,'telegram_date_ms':1000}
                run_cycle(store,[],self.collect,send,lambda:1000)
                self.assertEqual(store.load()['sent_events'],['prediction:1'])
                git(writer,'fetch','origin','main')
                self.assertEqual(git(writer,'show','FETCH_HEAD:unrelated.txt'),'3')
                self.assertEqual(json.loads(git(writer,'show','FETCH_HEAD:'+FILE)),{'sent_events':[]})
        def test_real_git_branch_isolation_and_conflict(self):
            with tempfile.TemporaryDirectory() as d, patch('time.sleep'):
                root = Path(d); bare = root/'bare'; work = root/'work'; second = root/'second'
                subprocess.run(['git','init','--bare','-q',str(bare)], check=True)
                subprocess.run(['git','clone','-q',str(bare),str(work)], check=True, capture_output=True)
                git(work,'config','user.name','Synthetic'); git(work,'config','user.email','synthetic@example.invalid')
                git(work,'checkout','-b','main')
                p = work/FILE; p.parent.mkdir(parents=True); p.write_text('{"sent_events": []}\n')
                git(work,'add',FILE); git(work,'commit','-m','Synthetic baseline'); git(work,'push','origin','main')
                git(work,'checkout','-b',BRANCH); git(work,'push','origin',BRANCH)
                subprocess.run(['git','clone','-q','-b',BRANCH,str(bare),str(second)],check=True,capture_output=True)
                git(second,'config','user.name','Synthetic');git(second,'config','user.email','synthetic@example.invalid')
                a = GitLedger(work); b = GitLedger(second)
                a.save({'sent_events':['prediction:1']})
                with self.assertRaises(RuntimeError): b.save({'sent_events':['prediction:2']})
                self.assertEqual(json.loads(git(work,'show','origin/main:'+FILE)), {'sent_events':[]})
                self.assertEqual(a.load(), {'sent_events':['prediction:1']})
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    import sys
    if sys.argv[1:] != ['--self-test']:
        raise SystemExit('Candidate is not activated. Only --self-test is allowed.')
    raise SystemExit(self_test())
