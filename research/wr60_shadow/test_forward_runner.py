import json,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from test_wr60 import T,M,warm,raw,meta,alert,vrow,crow
from forward_runner import *

class Runner(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.d=Path(self.tmp.name);self.repo=self.d/'repo';self.repo.mkdir()
        self.g('init');self.g('config','user.name','Test');self.g('config','user.email','test@example.invalid');(self.repo/'base').write_text('base');self.g('add','base');self.g('commit','-m','base');self.v,self.c=warm();self.clock=T
    def g(self,*a):return subprocess.check_output(['git','-C',str(self.repo),*a],stderr=subprocess.DEVNULL).decode().strip()
    def capture(self,*args):
        d={k:b for k,b in [('v1',raw(self.v)),('cg2',raw(self.c)),('alert',alert(self.clock)),('base',b'{}'),('fast',b'{}')]}
        return {k:(b,meta(b,k,self.clock)) for k,b in d.items()},self.clock
    def evaluate(self,mode,id,capture=None):
        out=self.d/('out-'+id)
        # State read time must be actual within this test clock; fake only test capture clock.
        with patch('forward_runner.utc_now',lambda:self.clock),patch('visibility_receipt.utc_now',lambda:self.clock):
            rc=evaluate(self.repo,self.g('rev-parse','HEAD'),mode,id,'public','a'*40,'private','b'*40,out,capture or self.capture)
        return rc,out
    def commit(self,out,id):
        for name,dest in [('state.json',STATE_PATH),('publication_receipts.json',RECEIPTS),('head.json',HEAD),('journal.json',JOURNAL+id+'.json')]:
            if (out/name).exists():p=self.repo/dest;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes((out/name).read_bytes());self.g('add',dest)
        self.g('commit','-m','run '+id)
    def initialize(self):
        rc,o=self.evaluate('initialize','1-1');self.assertEqual(rc,0);self.commit(o,'1-1');return o
    def test_initial_zero(self):
        o=self.initialize();s=json.loads((o/'state.json').read_bytes());r=json.loads((o/'publication_receipts.json').read_bytes());self.assertEqual(s['events'],[]);self.assertEqual(r['counts']['observed_published'],0)
    def test_observe_then_receipt_next_run(self):
        self.initialize();self.v.append(vrow(T+M));self.c.append(crow(T+M));self.clock=T+2*M;rc,o=self.evaluate('observe','2-1');self.assertEqual(rc,0);self.commit(o,'2-1');r=json.loads((o/'publication_receipts.json').read_bytes());self.assertEqual(r['counts']['awaiting_publication_read'],1);self.clock=T+5*M;rc,o=self.evaluate('observe','3-1');self.assertEqual(rc,0);r=json.loads((o/'publication_receipts.json').read_bytes());self.assertEqual(r['counts']['observed_published'],1);self.assertEqual(r['publication_wait_ms'],[3*M]);self.assertEqual(r['published_fixed']['directional'],0)
    def test_repeat_initialize_refused(self):
        self.initialize();rc,o=self.evaluate('initialize','2-1');self.assertEqual(rc,3);self.assertEqual(list(o.iterdir()),[])
    def test_observe_before_init_refused(self):
        rc,o=self.evaluate('observe','1-1');self.assertEqual(rc,3);self.assertEqual(list(o.iterdir()),[])
    def test_duplicate_attempt_refused(self):
        self.initialize()
        with self.assertRaisesRegex(ValueError,'DUPLICATE_RUN'):previous(self.repo,self.g('rev-parse','HEAD'),'observe','1-1')
    def test_capture_failure_journal_only(self):
        self.initialize();self.clock+=M
        def fail(*a):raise ValueError('GIT_READ_FAILURE')
        rc,o=self.evaluate('observe','2-1',fail);self.assertEqual(rc,2);self.assertEqual([p.name for p in o.iterdir()],['journal.json']);self.assertEqual(json.loads((o/'journal.json').read_bytes())['reason'],'GIT_READ_FAILURE')
        self.commit(o,'2-1');self.clock+=M;rc,o=self.evaluate('observe','3-1');self.assertEqual(rc,0)
    def test_hash_tamper_refused(self):
        self.initialize();(self.repo/STATE_PATH).write_bytes(b'{}');self.g('add',STATE_PATH);self.g('commit','-m','tamper');rc,o=self.evaluate('observe','2-1');self.assertEqual(rc,3);self.assertEqual(list(o.iterdir()),[])
    def test_uncommitted_state_ignored(self):
        self.initialize();(self.repo/STATE_PATH).write_bytes(b'{}');self.clock+=M;rc,o=self.evaluate('observe','2-1');self.assertEqual(rc,0)
    def test_partial_state_refused(self):
        self.initialize();self.g('rm',RECEIPTS);self.g('commit','-m','partial');rc,o=self.evaluate('observe','2-1');self.assertEqual(rc,3)
    def test_initialize_failure_not_activated(self):
        def fail(*a):raise ValueError('STALE_LIVE_SOURCE')
        rc,o=self.evaluate('initialize','1-1',fail);self.assertEqual(rc,2);self.commit(o,'1-1');self.clock+=M;rc,o=self.evaluate('initialize','2-1');self.assertEqual(rc,0)
if __name__=='__main__':unittest.main()
