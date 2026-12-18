import copy, unittest
from pb60 import *
T=1800000000000
def row(t,**kw):
    return dict(time=t,quote_time=t-1000,price=100.,target=t+H,
                directions={"A_original":0,"D_adaptive":1},
                adaptive_reason="FRESH_ACCELERATION",**kw)
def doc(rows):
    return dict(version=SOURCE_VERSION,parameters=dict(SOURCE_PARAMS),simulation_only=True,telegram_enabled=False,
                live_order_allowed=False,rows=rows)
def ev(now):
    return dict(source_read_ms=now-100,minutes_read_ms=now-50,source_sha="a"*40,
                minutes_sha="b"*40,fast_sha="c"*40)
def market(t,c=99.):
    end=(t-M)//M*M-M
    return {str(end-(59-i)*M):[100.,90.,c] for i in range(60)}
class Tests(unittest.TestCase):
    def init(self): return initialize(doc([]),T-1000,ev(T-1000))
    def run_one(self,rows,caches,now,state=None):
        return evaluate(self.init() if state is None else state,doc(rows),caches,now,ev(now))
    def test_accept(self): self.assertEqual(self.run_one([row(T)],[market(T)],T+1000)["events"][0]["status"],"ACCEPT")
    def test_position(self): self.assertEqual(self.run_one([row(T)],[market(T,93)],T+1000)["events"][0]["status"],"REJECT_POSITION")
    def test_breakout(self):
        m=market(T); k=max(m,key=int); m[k]=[102.,90.,101.]
        self.assertEqual(self.run_one([row(T)],[m],T+1000)["events"][0]["status"],"REJECT_PRIOR_HIGH")
    def test_original_up(self):
        r=row(T);r["directions"]["A_original"]=1
        self.assertEqual(self.run_one([r],[market(T)],T+1000)["events"][0]["status"],"REJECT_ORIGINAL_UP")
    def test_missing(self):
        m=market(T);m.pop(next(iter(m)))
        self.assertEqual(self.run_one([row(T)],[m],T+1000)["events"][0]["status"],"MISSING_INPUT")
    def test_missing_cannot_repair(self):
        s=self.run_one([row(T)],[{}],T+1000);s=self.run_one([row(T)],[market(T)],T+2000,s)
        self.assertEqual(len(s["events"]),1);self.assertEqual(s["events"][0]["status"],"MISSING_INPUT")
    def test_late(self): self.assertEqual(self.run_one([row(T)],[market(T)],T+MAX_LAG+1)["events"][0]["status"],"LATE")
    def test_late_locks(self):
        n=T+5*M;s=self.run_one([row(T),row(n)],[market(n)],n+1000)
        self.assertEqual(len(s["events"]),1);self.assertEqual(s["locked_rows"],1)
    def test_reject_locks(self):
        r=row(T); r["directions"]["A_original"]=1;s=self.run_one([r],[market(T)],T+1000)
        s=self.run_one([r,row(T+5*M)],[market(T+5*M)],T+5*M+1000,s)
        self.assertEqual(len(s["events"]),1)
    def test_exact_horizon_unlock(self):
        s=self.run_one([row(T)],[market(T)],T+1000)
        s=self.run_one([row(T),row(T+H)],[market(T+H)],T+H+1000,s)
        self.assertEqual(len(s["events"]),2)
    def test_old_ignored(self):
        s=initialize(doc([row(T)]),T+1000,ev(T+1000));s=self.run_one([row(T)],[market(T)],T+2000,s)
        self.assertEqual(len(s["events"]),0)
    def test_duplicate_read(self):
        s=self.run_one([row(T)],[market(T)],T+1000)
        s=self.run_one([row(T)],[market(T)],T+2000,s)
        self.assertEqual(len(s["events"]),1)
    def test_future_source(self):
        with self.assertRaises(ValueError): self.run_one([row(T+10000)],[market(T)],T+1000)
    def test_rewritten_source(self):
        s=self.run_one([row(T)],[market(T)],T+1000);r=row(T);r["price"]=111
        with self.assertRaises(ValueError): self.run_one([r],[market(T)],T+2000,s)
    def test_verification_fields_can_append(self):
        s=self.run_one([row(T)],[market(T)],T+1000);r=row(T);r["return"]=0.3
        self.assertEqual(len(self.run_one([r],[market(T)],T+2000,s)["events"]),1)
    def test_rollback(self):
        s=self.run_one([row(T)],[market(T)],T+1000)
        with self.assertRaises(ValueError): self.run_one([],[{}],T+2000,s)
    def test_conflicting_bar(self):
        m=market(T);k=next(iter(m))
        with self.assertRaises(ValueError): self.run_one([row(T)],[m,{k:[100,90,98]}],T+1000)
    def test_future_bar_unused(self):
        m=market(T);m[str(T+20*M)]=[1000,900,999]
        self.assertEqual(self.run_one([row(T)],[m],T+1000)["events"][0]["status"],"ACCEPT")
    def test_future_evidence(self):
        evidence=ev(T);evidence["source_read_ms"]=T+1
        with self.assertRaises(ValueError): initialize(doc([]),T,evidence)
    def test_stale_evidence(self):
        evidence=ev(T);evidence["minutes_read_ms"]=T-H
        with self.assertRaises(ValueError): initialize(doc([]),T,evidence)
    def test_no_false_score(self):
        s=self.run_one([row(T)],[market(T)],T+1000)
        self.assertEqual(summary(s)["valid_directions"],0)
        self.assertIsNone(summary(s)["direction_rate"])
    def test_entry_after_decision(self):
        s=self.run_one([row(T)],[market(T)],T+2*M+1000)
        self.assertEqual(s["events"][0]["entry_bar_start"],T+3*M)
    def test_fixed_exit(self):
        s=self.run_one([row(T)],[market(T)],T+2*M+1000)
        self.assertEqual(s["events"][0]["exit_bar_start"],T+H)
    def test_verification(self):
        s=self.run_one([row(T)],[market(T)],T+1000);e=s["events"][0]
        b={str(e["entry_bar_start"]):[99,80,98],str(e["exit_bar_start"]):[106,104,105]}
        s=self.run_one([row(T)],[b],T+H+M+1000,s);e=s["events"][0]
        self.assertEqual(e["outcome"],"HIT");self.assertIsNone(e["adverse_proxy"])
        self.assertAlmostEqual(e["net_proxy"],105/98-1-.001)
    def test_no_early_verify(self):
        s=self.run_one([row(T)],[market(T)],T+1000);e=s["events"][0]
        b={str(e["entry_bar_start"]):[99,80,98],str(e["exit_bar_start"]):[106,104,105]}
        s=self.run_one([row(T)],[b],T+H,s);self.assertEqual(s["events"][0]["outcome"],"PENDING")
    def test_missing_outcome_final(self):
        s=self.run_one([row(T)],[market(T)],T+1000)
        s=self.run_one([row(T)],[{}],T+H+M+OUTCOME_TTL,s)
        self.assertEqual(s["events"][0]["outcome"],"MISSING_OUTCOME")
    def test_gap_accounted(self):
        s=self.run_one([row(T)],[market(T)],T+1000)
        s=self.run_one([row(T),row(T+15*M)],[market(T+15*M)],T+15*M+1000,s)
        self.assertEqual(s["gap_slots"],2)
    def test_no_mutation_on_failure(self):
        s=self.init();old=copy.deepcopy(s)
        with self.assertRaises(ValueError): self.run_one([row(T),row(T)],[market(T)],T+1000,s)
        self.assertEqual(s,old)
    def test_wrong_source_parameters(self):
        d=doc([]);d["parameters"]["fast5"]=.99
        with self.assertRaises(ValueError): initialize(d,T,ev(T))
    def test_no_telegram(self): self.assertIs(self.init()["telegram_enabled"],False)
    def test_market_boundaries(self):
        g=gate(row(T),bars_from(market(T)));self.assertLessEqual(g["input_end"],T-M)
    def test_bad_numeric(self):
        m=market(T);m[next(iter(m))]=[100,90,float("nan")]
        with self.assertRaises(ValueError): bars_from(m)
    def test_flat(self):
        s=self.run_one([row(T)],[market(T)],T+1000);e=s["events"][0]
        m={str(e["entry_bar_start"]):[101,99,100],str(e["exit_bar_start"]):[101,99,100]}
        s=self.run_one([row(T)],[m],T+H+M+1000,s)
        self.assertEqual(s["events"][0]["outcome"],"FLAT");self.assertEqual(summary(s)["valid_directions"],0)
if __name__=="__main__": unittest.main()
