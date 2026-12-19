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

    def test_reservation_failure_prevents_telegram(self):
        now=1800000000000
        event={"id":"1799999950000","status":"ACCEPT","outcome":"PENDING",
               "source_time":now-50000,"decision_ms":now-20000,"source_reference":1500}
        self.state.write_text(json.dumps({"version":VERSION,"telegram_enabled":False,"events":[event]}))
        with patch.dict("os.environ",{"PB60_PRIMARY_TELEGRAM_ENABLE":"YES",
                                    "TELEGRAM_BOT_TOKEN":"test-only","TELEGRAM_CHAT_ID":"test-only"}):
            with patch("pb60_delivery_orchestrator.reserve",side_effect=RuntimeError("remote push failed")):
                with patch("pb60_delivery_orchestrator.urllib.request.urlopen") as network:
                    with self.assertRaisesRegex(RuntimeError,"remote push failed"):
                        run(self.state,self.root,send=True,now_ms=now)
                    network.assert_not_called()
    def test_already_reserved_never_sends(self):
        now=1800000000000
        event={"id":"1799999950000","status":"ACCEPT","outcome":"PENDING",
               "source_time":now-50000,"decision_ms":now-20000,"source_reference":1500}
        self.state.write_text(json.dumps({"version":VERSION,"telegram_enabled":False,"events":[event]}))
        with patch.dict("os.environ",{"PB60_PRIMARY_TELEGRAM_ENABLE":"YES",
                                    "TELEGRAM_BOT_TOKEN":"test-only","TELEGRAM_CHAT_ID":"test-only"}):
            with patch("pb60_delivery_orchestrator.reserve",return_value=False):
                with patch("pb60_delivery_orchestrator.urllib.request.urlopen") as network:
                    self.assertEqual(run(self.state,self.root,send=True,now_ms=now),1)
                    network.assert_not_called()

    def test_successful_reservation_sends_once(self):
        now=1800000000000
        event={"id":"1799999950000","status":"ACCEPT","outcome":"PENDING",
               "source_time":now-50000,"decision_ms":now-20000,"source_reference":1500}
        self.state.write_text(json.dumps({"version":VERSION,"telegram_enabled":False,"events":[event]}))
        from unittest.mock import MagicMock
        response=MagicMock()
        response.__enter__.return_value=response
        response.read.return_value=b'{"ok":true,"result":{"message_id":123}}'
        with patch.dict("os.environ",{"PB60_PRIMARY_TELEGRAM_ENABLE":"YES",
                                    "TELEGRAM_BOT_TOKEN":"test-only","TELEGRAM_CHAT_ID":"test-only"}):
            with patch("pb60_delivery_orchestrator.reserve",return_value=True) as reservation:
                with patch("pb60_delivery_orchestrator.urllib.request.urlopen",return_value=response) as network:
                    self.assertEqual(run(self.state,self.root,send=True,now_ms=now),1)
                    reservation.assert_called_once()
                    network.assert_called_once()
    def test_telegram_failure_does_not_reserve_again(self):
        now=1800000000000
        event={"id":"1799999950000","status":"ACCEPT","outcome":"PENDING",
               "source_time":now-50000,"decision_ms":now-20000,"source_reference":1500}
        self.state.write_text(json.dumps({"version":VERSION,"telegram_enabled":False,"events":[event]}))
        from unittest.mock import MagicMock
        response=MagicMock()
        response.__enter__.return_value=response
        response.read.return_value=b'{"ok":false}'
        with patch.dict("os.environ",{"PB60_PRIMARY_TELEGRAM_ENABLE":"YES",
                                    "TELEGRAM_BOT_TOKEN":"test-only","TELEGRAM_CHAT_ID":"test-only"}):
            with patch("pb60_delivery_orchestrator.reserve",return_value=True) as reservation:
                with patch("pb60_delivery_orchestrator.urllib.request.urlopen",return_value=response):
                    with self.assertRaisesRegex(RuntimeError,"did not confirm"):
                        run(self.state,self.root,send=True,now_ms=now)
                    reservation.assert_called_once()

if __name__=="__main__":
    unittest.main()
