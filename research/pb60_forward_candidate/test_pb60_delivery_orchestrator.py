import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from pb60_delivery_orchestrator import run
from pb60_delivery_reservation import LEDGER
from pb60_primary_telegram import VERSION

class OrchestratorTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.state=self.root/"state.json"
        p=self.root/LEDGER
        p.parent.mkdir(parents=True)
        p.write_text(json.dumps({"version":"pb60_delivery_1","delivered":{}}))
        self.state.write_text(json.dumps({"version":VERSION,"telegram_enabled":False,"events":[]}))
    def test_dry_run_empty(self):
        self.assertEqual(run(self.state,self.root),0)
    def test_live_requires_feature_flag(self):
        with patch.dict("os.environ",{"PB60_PRIMARY_TELEGRAM_ENABLE":"NO"}):
            with self.assertRaisesRegex(RuntimeError,"feature flag"):
                run(self.state,self.root,send=True)
    def test_no_send_on_fresh_event(self):
        now=1800000000000
        event={"id":"1799999950000","status":"ACCEPT","outcome":"PENDING",
               "source_time":now-50000,"decision_ms":now-20000,"source_reference":1500}
        self.state.write_text(json.dumps({"version":VERSION,"telegram_enabled":False,"events":[event]}))
        with patch("pb60_delivery_orchestrator.reserve") as reservation:
            self.assertEqual(run(self.state,self.root,now_ms=now),1)
            reservation.assert_not_called()

if __name__=="__main__":
    unittest.main()
