import json,tempfile,unittest
from pathlib import Path
from pc60_shadow import M,compact,read_rows,select,report,outcome,close,VERSION,RULE_SHA
T=1000*M

def row(t,px=99,cy=900*M,spot=.1,fut=.05,oi=.4,r1=0,r15=.01,ok=True):return dict(t=t,mt=t-1000,px=px,cy=cy,spot=spot,fut=fut,oi=oi,r1=r1,r15=r15,ok=ok)
def fixture():return [row(T-720*M,px=100,cy=200*M,spot=-.1,oi=0),row(T-30*M,cy=870*M,spot=.05,oi=0),row(T),row(T+5*M),row(T+60*M,cy=960*M,spot=.2,oi=0)]
class PC60(unittest.TestCase):
 def test_base_trigger(self):self.assertEqual([e['t'] for e in select(fixture())],[T])
 def test_exact_boundaries(self):
  a=fixture();a[2]['spot']=.05;self.assertEqual(len(select(a[:3])),1)
  for key,value in [('fut',.04999),('oi',.3999),('spot',0),('r15',0),('r1',.00001),('px',100),('ok',False)]:
   b=fixture()[:3];b[2][key]=value;self.assertEqual(select(b),[],key)
 def test_spot_decays_even_when_price_recovers(self):
  a=fixture();a[1]['spot']=.2;self.assertEqual(select(a[:4]),[])
 def test_failed_price_then_first_trigger(self):
  a=fixture();a[2]['r15']=-1;self.assertEqual([e['t'] for e in select(a[:4])],[T+5*M])
 def test_adjacent_period_only(self):
  a=fixture();a[1]['cy']-=30*M;self.assertEqual(select(a[:4]),[])
 def test_no_warmup(self):self.assertEqual(select(fixture()[1:]),[])
 def test_no_backfill(self):self.assertEqual(select(fixture(),T+5*M),[])
 def test_strict_activation_excludes_equal(self):self.assertEqual([e['t'] for e in select(fixture(),T)],[T+5*M])
 def test_no_signal_when_later_price_known_only(self):
  a=fixture()[:3];a[0]['t']+=1;self.assertEqual(select(a),[])
 def test_state_replay_idempotent(self):
  a=fixture()[:3];s=report(a,{},T+M,T-1);p=report(a,{},T+3*M,T-1,s);self.assertEqual(p['events'][0]['first_seen_ms'],T+M);self.assertEqual(p['events'][0]['verification']['minute_status'],'PENDING')
 def test_late_event_preserved(self):
  s=report(fixture(),{},T+70*M,T-1);e=s['events'][0];self.assertTrue(e['late_discovery']);self.assertTrue(e['expired_when_seen']);self.assertIsNone(e['verification']['visible_fixed'])
 def test_changed_event_fails_closed(self):
  a=fixture()[:3];s=report(a,{},T+M,T-1);a[2]['px']=98
  with self.assertRaises(ValueError):report(a,{},T+2*M,T-1,s)
 def test_missing_bars_not_scored(self):
  s=report(fixture(),{},T+70*M,T-1);self.assertEqual(s['events'][0]['verification']['minute_status'],'MISSING')
 def test_confirmed_bar_no_future(self):
  c={str(T):[101,99,100]};self.assertIsNone(close(c,T+1,T+1));self.assertEqual(close(c,T+1,T+M),100)
 def test_direction_separate_cost(self):
  x=outcome(100,100.06);self.assertEqual(x['result'],'HIT');self.assertLess(x['net_pct'],0)
 def test_raw_parse(self):
  x=compact({'observed_at_ms':T,'model_inputs_usable':True,'candidate':{'reference_market_time_ms':T-1,'reference_price':99,'features':{'all_oi_change_1h_pct':.4,'price_return_1h_pct':0,'price_return_15m_pct':.01},'advanced_features':{'spot_imbalance':.1,'futures_imbalance':.05,'cvd_period_start_ms':900*M}}});self.assertEqual(x['t'],T);self.assertEqual(x['oi'],.4)
 def test_duplicate_and_future_fail_closed(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'input.jsonl';p.write_text(json.dumps(row(T))+'\n'+json.dumps(row(T)))
   with self.assertRaises(ValueError):read_rows(p,T)
   p.write_text(json.dumps(row(T)))
   with self.assertRaises(ValueError):read_rows(p,T-1)
 def test_protocol_reject_state_mismatch(self):
  with self.assertRaises(ValueError):report(fixture(),{},T+70*M,T-1,{'version':VERSION,'activation_ms':T-1,'rule_sha256':'wrong'})
if __name__=='__main__':unittest.main()
