import unittest
from pb60_primary_telegram import eligible, message, VERSION

NOW = 1_800_000_000_000

def state(events):
    return {"version": VERSION, "telegram_enabled": False, "events": events}

def event(**kwargs):
    e = {"id": "event-1", "status": "ACCEPT", "outcome": "PENDING",
         "source_time": NOW - 50_000, "decision_ms": NOW - 20_000,
         "source_reference": 1500.0}
    e.update(kwargs)
    return e

class SenderTests(unittest.TestCase):
    def test_fresh_accept(self):
        self.assertEqual(len(eligible(state([event()]), NOW, {})), 1)
    def test_reject(self):
        self.assertEqual(eligible(state([event(status="REJECT_POSITION")]), NOW, {}), [])
    def test_old(self):
        self.assertEqual(eligible(state([event(decision_ms=NOW-180_001)]), NOW, {}), [])
    def test_future(self):
        self.assertEqual(eligible(state([event(decision_ms=NOW+1)]), NOW, {}), [])
    def test_lag(self):
        self.assertEqual(eligible(state([event(source_time=NOW-200_001)]), NOW, {}), [])
    def test_duplicate(self):
        self.assertEqual(eligible(state([event()]), NOW, {"event-1": {"status": "ATTEMPTED"}}), [])
    def test_already_verified(self):
        self.assertEqual(eligible(state([event(outcome="HIT")]), NOW, {}), [])
    def test_bad_version(self):
        with self.assertRaises(ValueError):
            eligible({"version": "wrong", "telegram_enabled": False, "events": []}, NOW, {})
    def test_unexpected_source_flag(self):
        with self.assertRaises(ValueError):
            eligible({"version": VERSION, "telegram_enabled": True, "events": []}, NOW, {})
    def test_duplicate_source_ids_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "duplicate event id"):
            eligible(state([event(), event()]), NOW, {})
    def test_malformed_timestamp_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "timestamps"):
            eligible(state([event(decision_ms="not-a-time")]), NOW, {})
    def test_invalid_source_reference_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "source reference"):
            eligible(state([event(source_reference=-1)]), NOW, {})
    def test_missing_events_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "events ledger"):
            eligible({"version": VERSION, "telegram_enabled": False}, NOW, {})
    def test_message(self):
        self.assertIn("上涨专项", message(event()))
        self.assertIn("不是实盘买卖指令", message(event()))

if __name__ == "__main__":
    unittest.main()
