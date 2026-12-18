import copy,json,unittest,tempfile,subprocess
from pathlib import Path
from test_wr60 import T, M, H, init, observe_one, run_fixture, vrow, crow, bar
from visibility_receipt import *

def material(s,read):
    raw=json.dumps(s).encode();return raw,dict(commit='a'*40,blob=git_blob(raw),sha256=sha(raw),read_ms=read,path=STATE_PATH)
def cases():
    _,_,init_s=init();v,c,s=observe_one();z=update(init_s,None,None,None,{},T);return init_s,s,z
class Receipts(unittest.TestCase):
    def test_activation_zero(self):
        s,_,z=cases();self.assertEqual(z['counts']['observed_published'],0);self.assertEqual(z['telegram_ack_count'],0)
    def test_cannot_initialize_with_old_events(self):
        _,s,_=cases()
        with self.assertRaisesRegex(ValueError,'INITIAL_RECEIPT_REQUIRES_ZERO_EVENTS'):update(s,None,None,None,{},T+3*M)
    def test_unpublished_not_counted(self):
        s,z,p=cases();a,b=material(s,T+M);r=update(z,a,b,p,{},T+2*M);self.assertEqual(r['counts']['awaiting_publication_read'],1);self.assertEqual(r['published_fixed']['directional'],0)
    def test_read_receipt_not_decision(self):
        _,s,p=cases();a,b=material(s,T+4*M);r=update(s,a,b,p,{},T+4*M);x=next(iter(r['receipts'].values()));self.assertEqual(x['first_read_ms'],T+4*M);self.assertEqual(x['decision_ms'],T+2*M);self.assertEqual(r['publication_wait_ms'],[2*M]);self.assertTrue(x['timely'])
    def test_late_not_score(self):
        _,s,p=cases();a,b=material(s,T+12*M);r=update(s,a,b,p,{},T+12*M);self.assertEqual(r['counts']['late'],1);self.assertEqual(r['published_fixed']['directional'],0)
    def test_birth_receipt_immutable_and_fixed_target(self):
        _,s,p=cases();a,b=material(s,T+4*M);r=update(s,a,b,p,{},T+4*M);a,b=material(s,T+70*M);t=s['events'][0]['target'];cache={**bar(T+4*M,100),**bar(t,101)};rr=update(s,a,b,r,cache,T+70*M);self.assertEqual(rr['published_fixed']['hit'],1);self.assertAlmostEqual(rr['published_fixed']['net_mean_pct'],.9);self.assertEqual(next(iter(rr['receipts'].values()))['first_read_ms'],T+4*M)
    def test_no_historic_receipt_correction(self):
        _,s,p=cases();a,b=material(s,T+4*M);r=update(s,a,b,p,{},T+4*M);a,b=material(s,T+3*M)
        with self.assertRaisesRegex(ValueError,'PUBLISHED_READ_CLOCK_INVALID'):update(s,a,b,r,{},T+5*M)
    def test_corrupt_blob(self):
        _,s,p=cases();a,b=material(s,T+4*M);b['blob']='b'*40
        with self.assertRaisesRegex(ValueError,'PUBLISHED_PROVENANCE_INVALID'):update(s,a,b,p,{},T+4*M)
    def test_published_future(self):
        _,s,p=cases();a,b=material(s,T+5*M)
        with self.assertRaisesRegex(ValueError,'PUBLISHED_READ_CLOCK_INVALID'):update(s,a,b,p,{},T+4*M)
    def test_mutated_opportunity(self):
        _,s,p=cases();a,b=material(s,T+4*M);cur=copy.deepcopy(s);cur['opportunities'][0]['spot']=.77
        with self.assertRaisesRegex(ValueError,'PUBLISHED_EVENT_CHANGED'):update(cur,a,b,p,{},T+4*M)
    def test_missing_previous(self):
        _,s,p=cases()
        with self.assertRaisesRegex(ValueError,'PUBLISHED_STATE_REQUIRED'):update(s,None,None,p,{},T+3*M)
    def test_disappeared_receipt(self):
        z,s,p=cases();a,b=material(s,T+4*M);r=update(s,a,b,p,{},T+4*M);a,b=material(z,T+5*M)
        with self.assertRaisesRegex(ValueError,'PUBLISHED_EVENT_DISAPPEARED'):update(z,a,b,r,{},T+5*M)
    def test_locked_receipt_result(self):
        _,s,p=cases();a,b=material(s,T+4*M);r=update(s,a,b,p,{},T+4*M);t=s['events'][0]['target'];a,b=material(s,T+70*M);cache={**bar(T+4*M,100),**bar(t,101)};r=update(s,a,b,r,cache,T+70*M);a,b=material(s,T+71*M);cache.update(bar(t,99))
        with self.assertRaisesRegex(ValueError,'LOCKED_RECEIPT_RESULT_CHANGED'):update(s,a,b,r,cache,T+71*M)
    def test_git_exact_committed_bytes(self):
        z,_,_=cases()
        with tempfile.TemporaryDirectory() as d:
            def g(*x):return subprocess.check_output(['git','-C',d,*x],stderr=subprocess.DEVNULL).decode().strip()
            g('init');g('config','user.name','Test');g('config','user.email','test@example.invalid');p=Path(d)/STATE_PATH;p.parent.mkdir(parents=True);p.write_text(json.dumps(z));g('add',STATE_PATH);g('commit','-m','test');c=g('rev-parse','HEAD');p.write_text('uncommitted alteration');raw,m=read_committed_state(d,c);self.assertEqual(json.loads(raw),z);self.assertEqual(m['blob'],git_blob(raw))
if __name__=='__main__':unittest.main()
