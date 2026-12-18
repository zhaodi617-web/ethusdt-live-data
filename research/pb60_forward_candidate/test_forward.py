from test_pb60 import T,row,doc,ev,market
from pb60 import *
from forward import cycle
import unittest
class TestForward(unittest.TestCase):
    def init(self):
        d=doc([row(T)]);return cycle(None,d,{},market(T),T+1000,ev(T+1000),"initialize","manual")[0]
    def test_initialize_zero(self):
        s=self.init();self.assertEqual(summary(s)["fixed_opportunities"],0)
    def test_block_stale(self):
        s,j=cycle(None,doc([row(T)]),{},market(T),T+MAX_LAG+1,ev(T+MAX_LAG+1),"initialize","manual")
        self.assertIsNone(s);self.assertEqual(j["status"],"INITIALIZATION_BLOCKED")
    def test_failed_parent_no_scoring(self):
        s=self.init();new,j=cycle(s,None,None,None,0,None,"observe","cancelled")
        self.assertEqual(new,s);self.assertEqual(j["status"],"UPSTREAM_CANCELLED");self.assertFalse(j["scoring"])
    def test_no_init_no_score(self):
        s,j=cycle(None,doc([row(T)]),{},market(T),T+1000,ev(T+1000),"observe","success")
        self.assertIsNone(s);self.assertEqual(j["status"],"NOT_INITIALIZED")
    def test_initialize_twice(self):
        with self.assertRaises(ValueError):cycle(self.init(),doc([row(T)]),{},market(T),T+2000,ev(T+2000),"initialize","manual")
    def test_gap_status(self):
        s=self.init();r=row(T+10*M);r.pop("directions")
        n,j=cycle(s,doc([row(T),r]),{},market(T+10*M),T+10*M+1000,ev(T+10*M+1000),"observe","success")
        self.assertEqual(j["status"],"WARMUP_OR_GAP");self.assertEqual(n["gap_slots"],1)
    def test_late_new_d_locks_no_prediction(self):
        s=self.init();t=T+5*M
        n,j=cycle(s,doc([row(T),row(t)]),{},market(t),t+MAX_LAG+1000,ev(t+MAX_LAG+1000),"observe","success")
        self.assertEqual(j["status"],"STALE_SOURCE");self.assertEqual(n["events"][0]["status"],"LATE")
    def test_forecast_pending(self):
        s=self.init();t=T+5*M
        n,j=cycle(s,doc([row(T),row(t)]),{},market(t),t+1000,ev(t+1000),"observe","success")
        self.assertEqual(n["events"][0]["outcome"],"PENDING");self.assertEqual(summary(n)["valid_directions"],0)
if __name__=="__main__":unittest.main()
