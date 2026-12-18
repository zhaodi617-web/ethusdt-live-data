import copy, json, unittest
from wr60 import *
T=1_800_000_000_000
def vrow(t,anchor='EARLY_DOWN',signal='UNCERTAIN',state='WITHDRAW_CANDIDATE',valid=True,quote=None,px=100,version='1.0_restored_2026_11_24'):
    return dict(observed_at_ms=t,timestamps_valid=valid,ticker_time_ms=t if quote is None else quote,rule_version=version,
        anchor_signal=anchor,candidate_signal=signal,observation_state=state,candidate=dict(reference_price=px))
def crow(t,spot=.1,fut=.1,cy=None,adv=None,mt=None,px=100,usable=True,version='1.2'):
    return dict(observed_at_ms=t,model_inputs_usable=usable,rule_version=version,candidate=dict(rule_version=version,
        reference_market_time_ms=t if mt is None else mt,reference_price=px,
        advanced_features=dict(cvd_period_start_ms=t//(30*M)*(30*M) if cy is None else cy,source_collected_at_ms=t if adv is None else adv,
            spot_imbalance=spot,futures_imbalance=fut)))
def raw(rs):return b''.join(json.dumps(x).encode()+b'\n' for x in rs)
def meta(b,k,now,scope='FULL',line=1):return dict(kind=k,commit='a'*40,blob=git_blob(b),sha256=sha(b),scope=scope,first_line=line,read_ms=now)
def ss(rs,k,now):
    b=raw(rs);return snapshot(b,meta(b,k,now),k,now)
def alert(t,watermark=None,activation=None,events=None):
    return json.dumps(dict(last_observed=t if watermark is None else watermark,activated_at_ms=t-5*H if activation is None else activation,
        events=events or [])).encode()
def ae(t,d=1,id='x'):return dict(id=id,observed_at_ms=t,direction=d)
def bar(t,p):return {str(boundary(t)-M):[p,p,p]}
def warm():return [vrow(T-1)], [crow(T-30*M,spot=-.1),crow(T-1,spot=-.1)]
def run_fixture(v,c,now,mode='initialize',prev=None,a=None,base=None,fast=None):
    rv,rc=raw(v),raw(c)
    return run(rv,meta(rv,'v1',now),rc,meta(rc,'cg2',now),a,meta(a,'alert',now) if a is not None else None,
        base or {},fast,now,mode,prev)
def init():
    v,c=warm();s=run_fixture(v,c,T);return v,c,s
def observe_one():
    v,c,s=init();v.append(vrow(T+M));c.append(crow(T+M+100));now=T+2*M
    return v,c,run_fixture(v,c,now,'observe',s,alert(now))
class Rule(unittest.TestCase):
    def scan(self,v,c,a=None):
        now=max([x['observed_at_ms'] for x in v+c])+M
        return scan(ss(v,'v1',now),ss(c,'cg2',now),a,T,now)
    def test_positive(self):
        v,c=warm();v+=[vrow(T+M)];c+=[crow(T+M+1)]
        self.assertEqual(self.scan(v,c)[0]['decision'],'ACCEPT')
    def test_activation_strict(self):
        v,c=warm();v+=[vrow(T)];c+=[crow(T)]
        self.assertEqual(self.scan(v,c),[])
    def test_previous_must_adjacent(self):
        v=[vrow(T+M)];c=[crow(T-60*M,spot=-.1),crow(T+M)]
        self.assertEqual(self.scan(v,c)[0]['reason'],'NO_ADJACENT_CYCLE')
    def test_cg_features(self):
        cases=[({'spot':0},'NO_SPOT_CROSS_OR_FUTURES'),({'fut':0},'NO_SPOT_CROSS_OR_FUTURES'),
            ({'usable':False},'CG2_UNUSABLE'),({'spot':None},'CG2_BAD_FEATURE'),({'px':0},'CG2_BAD_FEATURE'),
            ({'adv':T+2*M},'CG2_FUTURE_INPUT'),({'mt':T+2*M},'CG2_FUTURE_INPUT'),({'cy':T+2*M},'CG2_FUTURE_INPUT'),
            ({'mt':T-5*M},'CG2_STALE_QUOTE'),({'adv':T-10*M},'CG2_STALE_ADVANCED'),({'version':'changed'},'CG2_RULE_VERSION')]
        for kw,why in cases:
            with self.subTest(kw=kw):
                v,c=warm();v+=[vrow(T+M)];c+=[crow(T+M,**kw)];self.assertEqual(self.scan(v,c)[0]['reason'],why)
    def test_v1_features(self):
        cases=[({'anchor':'EARLY_UP'},'V1_NOT_DOWN_WITHDRAWAL'),({'signal':'EARLY_UP'},'V1_NOT_DOWN_WITHDRAWAL'),
            ({'state':'UNCHANGED'},'V1_NOT_DOWN_WITHDRAWAL'),({'valid':False},'V1_BAD_INPUT'),
            ({'quote':T+2*M},'V1_BAD_INPUT'),({'px':0},'V1_BAD_INPUT'),({'version':'wrong'},'V1_RULE_VERSION')]
        for kw,why in cases:
            with self.subTest(kw=kw):
                v,c=warm();v+=[vrow(T+M,**kw)];c+=[crow(T+M)];self.assertEqual(self.scan(v,c)[0]['reason'],why)
    def test_v1_future_no_use(self):
        v=[vrow(T+2*M)];c=[crow(T-30*M,spot=-.1),crow(T+M)]
        self.assertEqual(self.scan(v,c)[0]['reason'],'NO_V1_ASOF')
    def test_stale_v1(self):
        v,c=warm();c+=[crow(T+6*M)];self.assertEqual(self.scan(v,c)[0]['reason'],'STALE_V1_ASOF')
    def test_latest_v1_not_backfill(self):
        v,c=warm();v+=[vrow(T+M),vrow(T+2*M,signal='EARLY_UP')];c+=[crow(T+3*M)]
        self.assertEqual(self.scan(v,c)[0]['reason'],'V1_NOT_DOWN_WITHDRAWAL')
    def test_prior_zero(self):
        v,c=warm();c[-1]=crow(T-1,spot=0);v+=[vrow(T+M)];c+=[crow(T+M)]
        self.assertEqual(self.scan(v,c)[0]['decision'],'ACCEPT')
    def test_prior_positive(self):
        v,c=warm();c[-1]=crow(T-1,spot=.01);v+=[vrow(T+M)];c+=[crow(T+M)]
        self.assertEqual(self.scan(v,c)[0]['reason'],'NO_SPOT_CROSS_OR_FUTURES')
    def test_first_cycle(self):
        v,c=warm();v+=[vrow(T+M),vrow(T+2*M)];c+=[crow(T+M),crow(T+2*M)]
        self.assertEqual(self.scan(v,c)[1]['reason'],'CYCLE_ALREADY_QUALIFIED')
    def test_cooldown_and_new_cycle(self):
        v,c=warm();v+=[vrow(T+M),vrow(T+31*M),vrow(T+61*M),vrow(T+62*M)]
        c+=[crow(T+M),crow(T+29*M,spot=-.1),crow(T+31*M),crow(T+59*M,spot=-.1),crow(T+61*M),crow(T+62*M)]
        z=self.scan(v,c);self.assertEqual([x['decision'] for x in z if x['decision']!='REJECT'],['ACCEPT','COOLDOWN_SKIP','ACCEPT'])
    def test_late_cg2_invalid_preserved(self):
        v,c=warm();v+=[vrow(T+M)];c+=[crow(T+M,px=None)]
        self.assertEqual(len(self.scan(v,c)),1)
class Provenance(unittest.TestCase):
    def test_bad_blob(self):
        b=raw([vrow(T)]);m=meta(b,'v1',T);m['blob']='b'*40
        with self.assertRaisesRegex(ValueError,'GIT_BLOB_MISMATCH'):snapshot(b,m,'v1',T)
    def test_hash_bad(self):
        b=raw([vrow(T)]);m=meta(b,'v1',T);m['sha256']='bad'
        with self.assertRaisesRegex(ValueError,'CONTENT_HASH_MISMATCH'):snapshot(b,m,'v1',T)
    def test_future_capture(self):
        b=raw([vrow(T)]);m=meta(b,'v1',T+1)
        with self.assertRaisesRegex(ValueError,'BAD_CAPTURE_CLOCK_OR_SCOPE'):snapshot(b,m,'v1',T)
    def test_future_source(self):
        b=raw([vrow(T+1)])
        with self.assertRaisesRegex(ValueError,'SOURCE_TIME_INVALID'):snapshot(b,meta(b,'v1',T),'v1',T)
    def test_duplicate(self):
        with self.assertRaisesRegex(ValueError,'SOURCE_NOT_STRICTLY_ORDERED'):ss([vrow(T),vrow(T)],'v1',T)
    def test_unordered(self):
        with self.assertRaisesRegex(ValueError,'SOURCE_NOT_STRICTLY_ORDERED'):ss([vrow(T),vrow(T-1)],'v1',T)
    def test_blank_line(self):
        b=raw([vrow(T)])+b'\n'
        with self.assertRaisesRegex(ValueError,'BLANK_SOURCE_LINE'):snapshot(b,meta(b,'v1',T),'v1',T)
    def test_tail_refused(self):
        b=raw([vrow(T)])
        with self.assertRaisesRegex(ValueError,'FULL_SOURCE_REQUIRED'):snapshot(b,meta(b,'v1',T,'TAIL_READ_ONLY',5),'v1',T)
    def test_tail_only_no_events(self):
        v,c=warm();rv,rc=raw(v),raw(c)
        result=tail_smoke(rv,meta(rv,'v1',T,'TAIL_READ_ONLY',5),rc,meta(rc,'cg2',T,'TAIL_READ_ONLY',3),T)
        self.assertEqual(result['forward_events'],0);self.assertFalse(result['full_blob_validation'])
    def test_novelty_prior_and_same(self):
        for t in (T-H,T):
            b=alert(T,events=[ae(t)]);s=snapshot(b,meta(b,'alert',T),'alert',T)
            self.assertEqual(novelty(s,T)['status'],'PRIOR_UP_RECORDED')
    def test_novelty_no_prior(self):
        b=alert(T,events=[ae(T-1,-1)]);s=snapshot(b,meta(b,'alert',T),'alert',T)
        self.assertEqual(novelty(s,T)['status'],'NO_RECORDED_UP_COVERED')
    def test_future_alert_not_prior(self):
        b=alert(T+M,events=[ae(T+1)]);s=snapshot(b,meta(b,'alert',T+M),'alert',T+M)
        self.assertEqual(novelty(s,T)['status'],'NO_RECORDED_UP_COVERED')
    def test_novelty_unknown(self):
        b=alert(T,watermark=T-1);s=snapshot(b,meta(b,'alert',T),'alert',T)
        self.assertEqual(novelty(s,T)['status'],'UNKNOWN');self.assertEqual(novelty(None,T)['status'],'UNKNOWN')
    def test_novelty_activation_incomplete(self):
        b=alert(T,activation=T-1);s=snapshot(b,meta(b,'alert',T),'alert',T)
        self.assertEqual(novelty(s,T)['status'],'UNKNOWN')
    def test_alert_duplicate(self):
        b=alert(T,events=[ae(T),ae(T)])
        with self.assertRaisesRegex(ValueError,'BAD_ALERT_EVENT'):snapshot(b,meta(b,'alert',T),'alert',T)
class Ledger(unittest.TestCase):
    def test_init_zero(self):
        _,_,s=init();self.assertEqual(s['events'],[]);self.assertFalse(s['telegram_enabled'])
    def test_no_init_observe(self):
        v,c=warm()
        with self.assertRaisesRegex(ValueError,'NOT_INITIALIZED'):run_fixture(v,c,T,'observe')
    def test_reinit_refused(self):
        v,c,s=init()
        with self.assertRaisesRegex(ValueError,'ALREADY_INITIALIZED'):run_fixture(v,c,T,'initialize',s)
    def test_no_backfill_v1(self):
        v,c,s=init();c+=[crow(T+M)];z=run_fixture(v,c,T+M,'observe',s)
        # Existing old V1 record was eligible; later newly visible contradictory V1 cannot change it.
        v+=[vrow(T+M-1,signal='EARLY_UP')];c+=[crow(T+2*M)]
        zz=run_fixture(v,c,T+2*M,'observe',z)
        self.assertEqual(zz['opportunities'][0],z['opportunities'][0])
    def test_rejected_not_reconsidered(self):
        v,c,s=init();c+=[crow(T+6*M)];v+=[vrow(T+1,signal='EARLY_UP')]
        z=run_fixture(v,c,T+6*M,'observe',s)
        self.assertEqual(z['events'],[])
        v+=[vrow(T+6*M-1)];c+=[crow(T+7*M)]
        zz=run_fixture(v,c,T+7*M,'observe',z)
        self.assertEqual(zz['opportunities'][0],z['opportunities'][0])
    def test_novelty_frozen_unknown(self):
        v,c,s=init();v+=[vrow(T+M)];c+=[crow(T+M)]
        z=run_fixture(v,c,T+2*M,'observe',s)
        self.assertEqual(z['events'][0]['novelty_status'],'UNKNOWN')
        v+=[vrow(T+3*M)];c+=[crow(T+3*M)]
        zz=run_fixture(v,c,T+3*M,'observe',z,alert(T+3*M))
        self.assertEqual(zz['events'][0]['novelty_status'],'UNKNOWN')
    def test_mutable_alert_id_regression_unknown(self):
        v,c=warm();a0=alert(T,events=[ae(T-1)])
        s=run_fixture(v,c,T,a=a0)
        v+=[vrow(T+M)];c+=[crow(T+M)]
        # Preserve original activation but remove an old ID.
        a1=alert(T+2*M,activation=T-5*H,events=[])
        z=run_fixture(v,c,T+2*M,'observe',s,a1)
        self.assertEqual(z['alert_integrity'],'CONTINUITY_UNVERIFIED')
        self.assertEqual(z['events'][0]['novelty_status'],'UNKNOWN')
    def test_alert_gap_recovers_only_unchanged_id(self):
        v,c=warm();a0=alert(T,events=[ae(T-1)])
        s=run_fixture(v,c,T,a=a0)
        v+=[vrow(T+M)];c+=[crow(T+M)]
        a1=alert(T+2*M,activation=T-5*H,events=[ae(T-1),ae(T+M,-1,'later')])
        z=run_fixture(v,c,T+2*M,'observe',s,a1)
        self.assertEqual(z['alert_integrity'],'CONTINUOUS')
        self.assertEqual(z['events'][0]['novelty_status'],'PRIOR_UP_RECORDED')
    def test_accepted_independent_prior_up(self):
        v,c,s=init();v+=[vrow(T+M)];c+=[crow(T+M)];now=T+2*M
        z=run_fixture(v,c,now,'observe',s,alert(now,events=[ae(T)]))
        self.assertEqual(z['summary']['accepted'],1);self.assertEqual(z['summary']['novel_timely'],0)
    def test_timely_novel(self):
        _,_,s=observe_one();self.assertEqual(s['summary']['novel_timely'],1)
    def test_late(self):
        v,c,s=init();v+=[vrow(T+M),vrow(T+12*M)];c+=[crow(T+M),crow(T+12*M)]
        z=run_fixture(v,c,T+12*M,'observe',s)
        self.assertFalse(z['events'][0]['timely']);self.assertEqual(z['summary']['visible_fixed']['opportunities'],0)
    def test_prefix(self):
        v,c,s=init();v[0]['candidate']['reference_price']=999
        with self.assertRaisesRegex(ValueError,'SOURCE_PREFIX_CHANGED'):run_fixture(v,c,T,'observe',s)
    def test_stale_source(self):
        v,c,s=init()
        with self.assertRaisesRegex(ValueError,'STALE_LIVE_SOURCE'):run_fixture(v,c,T+11*M,'observe',s)
    def test_clock_back(self):
        v,c,s=init();s['last_run_ms']=T+1
        with self.assertRaisesRegex(ValueError,'CLOCK_BACKWARD'):run_fixture(v,c,T,'observe',s)
    def test_state_rule(self):
        v,c,s=init();s['rule_sha256']='x'
        with self.assertRaisesRegex(ValueError,'RULE_STATE_MISMATCH'):run_fixture(v,c,T,'observe',s)
    def test_verified_locked(self):
        v,c,s=observe_one();t=s['events'][0]['t'];seen=s['events'][0]['decision_ms'];now=seen+H+M
        v+=[vrow(now)];c+=[crow(now,spot=-.1)]
        b={**bar(t,100),**bar(seen,100),**bar(t+H,101),**bar(seen+H,102)}
        z=run_fixture(v,c,now,'observe',s,alert(now),b)
        self.assertEqual(z['summary']['visible_fixed']['hit'],1)
        zz=run_fixture(v,c,now,'observe',z,alert(now),{})
        self.assertEqual(zz['events'][0]['verification'],z['events'][0]['verification'])
        b.update(bar(t+H,103))
        with self.assertRaisesRegex(ValueError,'LOCKED_RESULT_CHANGED'):run_fixture(v,c,now,'observe',z,alert(now),b)
class Price(unittest.TestCase):
    def test_boundary(self):self.assertEqual(px(bar(T,100),T,T),100)
    def test_no_unclosed(self):self.assertIsNone(px(bar(T+1,100),T+1,T+1))
    def test_missing(self):self.assertEqual(check(bar(T+M,100),T,T+M,T+M)['status'],'MISSING_ENDPOINT')
    def test_waiting(self):self.assertEqual(check({},T,T+M,T+M)['status'],'WAITING_CACHE')
    def test_expired(self):self.assertEqual(check({},T,T,T)['status'],'EXPIRED')
    def test_flat(self):
        z=check({**bar(T,100),**bar(T+M,100.05)},T,T+M,T+M)
        self.assertEqual(z['value']['result'],'FLAT');self.assertAlmostEqual(z['value']['net_pct'],-.05)
    def test_cache_conflict(self):
        with self.assertRaisesRegex(ValueError,'CACHE_OVERLAP_CONFLICT'):merge_cache(bar(T,100),bar(T,101),T)
    def test_cache_no_overlap(self):self.assertEqual(merge_cache(bar(T,100),bar(T+M,101),T+M)[1],'NO_OVERLAP')
    def test_cache_match(self):self.assertEqual(merge_cache(bar(T,100),{**bar(T,100),**bar(T+M,101)},T+M)[1],'MATCHED')
    def test_cache_future(self):
        with self.assertRaisesRegex(ValueError,'BAD_CACHE_TIME'):cache_valid(bar(T+M,100),T)
if __name__=='__main__':unittest.main(verbosity=2)
