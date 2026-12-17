import json,tempfile,unittest
from pathlib import Path
from pc60_forward import compute,read_cache,read_verified_cache
from pc60_shadow import M
from test_pc60_shadow import T,row,fixture
COMMIT="1"*40
def raw(rows):return b"".join((json.dumps(r,sort_keys=True)+"\n").encode() for r in rows)
def meta(c):
    ks=[int(k) for k in c]
    return dict(sha256="x",first_ms=min(ks) if ks else None,last_close_ms=max(ks)+M if ks else None,count=len(ks))
def run(rows,now,prev=None,c=None):
    c=c or {}
    return compute(rows,c,meta(c),raw(rows),COMMIT,now,"initialize" if prev is None else "observe",prev)
def init():
    rows=fixture()[:2]+[row(T-5*M,cy=870*M,spot=.05,oi=0)]
    return rows,run(rows,T-4*M)[0]
def discover(lag=1):
    rows,prev=init();rows.append(row(T))
    if lag>10:rows.append(row(T+(lag-1)*M,oi=0))
    s,j=run(rows,T+lag*M,prev)
    return rows,s,j
class Forward(unittest.TestCase):
    def test_initialize_excludes_historical(self):
        s,j=run(fixture(),T+61*M)
        self.assertEqual(s["summary"]["signal_count"],0)
        self.assertEqual(j["new_signals"],0)
    def test_new_timely_signal(self):
        rows,s,j=discover()
        self.assertEqual(s["summary"]["timely_count"],1)
        self.assertEqual(j["new_signals"],1)
        self.assertEqual(s["core"]["events"][0]["verification"]["minute_status"],"PENDING")
    def test_first_seen_immutable_and_no_duplicates(self):
        rows,s,j=discover()
        p,q=run(rows,T+2*M,s)
        self.assertEqual(q["new_signals"],0)
        self.assertEqual(p["core"]["events"][0]["first_seen_ms"],T+M)
    def test_source_prefix_mutation(self):
        rows,s,j=discover();rows[0]["px"]=101
        with self.assertRaisesRegex(ValueError,"SOURCE_PREFIX_CHANGED"):run(rows,T+2*M,s)
    def test_stale_source(self):
        rows,s,j=discover()
        with self.assertRaisesRegex(ValueError,"STALE_SOURCE"):run(rows,T+11*M,s)
    def test_late_not_counted_as_timely(self):
        rows,s,j=discover(12)
        self.assertEqual(s["summary"]["late_count"],1)
        self.assertEqual(s["summary"]["visible_fixed_timely"]["opportunities"],0)
    def test_expired_event_has_no_fixed(self):
        rows,s,j=discover(65)
        self.assertEqual(s["core"]["events"][0]["verification"]["visible_fixed_status"],"EXPIRED_AT_DISCOVERY")
    def test_gap_record(self):
        rows,s,j=discover(12)
        self.assertEqual(j["source_gaps"],[[T,T+11*M]])
    def test_new_run_pending_cache_and_missing_endpoint(self):
        rows,s,j=discover();rows.append(row(T+60*M,cy=960*M,oi=0))
        p,_=run(rows,T+61*M,s)
        self.assertEqual(p["core"]["events"][0]["verification"]["minute_status"],"WAITING_CACHE")
        p,_=run(rows,T+61*M,s,{str(T+59*M):[101,99,100]})
        self.assertEqual(p["core"]["events"][0]["verification"]["minute_status"],"MISSING_ENDPOINT")
    def test_verified_score_locked_when_cache_shrinks(self):
        rows,s,j=discover();rows.append(row(T+60*M,cy=960*M,oi=0,px=101))
        c={str(T-M):[100,98,99],str(T):[100,98,99],str(T+59*M):[102,100,101],str(T+60*M):[102,100,101]}
        p,_=run(rows,T+61*M,s,c)
        q,_=run(rows,T+62*M,p,{})
        self.assertEqual(q["summary"]["visible_fixed_timely"]["hit"],1)
        self.assertEqual(q["summary"]["source_minute"]["hit"],1)
        c[str(T+59*M)]=[102,100,100]
        with self.assertRaisesRegex(ValueError,"VERIFIED_RESULT_CHANGED"):run(rows,T+62*M,p,c)
    def test_state_version_and_clock(self):
        rows,s,j=discover()
        with self.assertRaisesRegex(ValueError,"CLOCK_MOVED_BACKWARD"):run(rows,T,s)
        s["rule_sha256"]="wrong"
        with self.assertRaisesRegex(ValueError,"STATE_VERSION_MISMATCH"):run(rows,T+2*M,s)
    def test_cache_rejects_future_and_malformed(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"cache.json"
            p.write_text(json.dumps({str(T):[101,99,100]}))
            with self.assertRaisesRegex(ValueError,"FUTURE_OR_UNALIGNED_BAR"):read_cache(p,T)
            self.assertEqual(read_cache(p,T+M)[1]["count"],1)
            p.write_text(json.dumps({str(T):[99,98,100]}))
            with self.assertRaisesRegex(ValueError,"INVALID_BAR"):read_cache(p,T+M)
    def test_fast_cache_merge_and_missing_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            b=Path(d)/"base.json"; f=Path(d)/"fast.json"
            b.write_text(json.dumps({str(T):[101,99,100]}))
            c,m=read_verified_cache(b,f,T+3*M)
            self.assertEqual(m["fast_cache_status"],"MISSING")
            f.write_text(json.dumps({str(T):[101,99,100],str(T+M):[102,100,101]}))
            c,m=read_verified_cache(b,f,T+3*M)
            self.assertEqual(len(c),2)
            self.assertEqual(m["overlap_count"],1)
            self.assertEqual(m["fast_added_count"],1)
            self.assertEqual(m["last_close_ms"],T+2*M)
    def test_fast_conflict_fails_closed(self):
        with tempfile.TemporaryDirectory() as d:
            b=Path(d)/"base.json"; f=Path(d)/"fast.json"
            b.write_text(json.dumps({str(T):[101,99,100]}))
            f.write_text(json.dumps({str(T):[101,99,99]}))
            with self.assertRaisesRegex(ValueError,"CACHE_OVERLAP_CONFLICT"):
                read_verified_cache(b,f,T+3*M)
    def test_fast_no_overlap_rejects_unverified_merge(self):
        with tempfile.TemporaryDirectory() as d:
            b=Path(d)/"base.json"; f=Path(d)/"fast.json"
            b.write_text(json.dumps({str(T):[101,99,100]}))
            f.write_text(json.dumps({str(T+M):[102,100,101]}))
            c,m=read_verified_cache(b,f,T+3*M)
            self.assertEqual(len(c),1)
            self.assertEqual(m["fast_cache_status"],"NO_OVERLAP")
    def test_fast_rejects_future_bars(self):
        with tempfile.TemporaryDirectory() as d:
            b=Path(d)/"base.json"; f=Path(d)/"fast.json"
            b.write_text(json.dumps({str(T):[101,99,100]}))
            f.write_text(json.dumps({str(T+M):[102,100,101]}))
            with self.assertRaisesRegex(ValueError,"FUTURE_OR_UNALIGNED_BAR"):
                read_verified_cache(b,f,T+M)
    def test_bad_commit(self):
        with self.assertRaisesRegex(ValueError,"INVALID_SOURCE_COMMIT"):
            compute(fixture(),{},meta({}),raw(fixture()),"bad",T+61*M,"initialize")
    def test_no_second_activation(self):
        rows,s,j=discover()
        with self.assertRaisesRegex(ValueError,"ALREADY_INITIALIZED"):
            compute(rows,{},meta({}),raw(rows),COMMIT,T+2*M,"initialize",s)
if __name__=="__main__":unittest.main()
