import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from pb60_delivery_reservation import reserve, LEDGER

class ReservationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        p = self.root / LEDGER
        p.parent.mkdir(parents=True)
        p.write_text(json.dumps({"version": "pb60_delivery_1", "delivered": {}}))
    def test_wrong_branch_rejected(self):
        with self.assertRaises(ValueError):
            reserve(self.root, "main", "1797633655917", 1797633719311)
    def test_bad_id_rejected(self):
        with self.assertRaises(ValueError):
            reserve(self.root, "pb60-telegram-delivery-v1", "bad", 1797633719311)
    @patch("pb60_delivery_reservation.git")
    def test_reserve_then_deduplicate(self, git):
        git.side_effect = lambda root, *args, **kwargs: (
            "pb60-telegram-delivery-v1" if args[0] == "branch" else
            "" if args[0] == "status" else
            "abc" if args[0] == "rev-parse" else
            "abc\trefs/heads/pb60-telegram-delivery-v1" if args[0] == "ls-remote" else "")
        self.assertTrue(reserve(self.root, "pb60-telegram-delivery-v1", "1797633655917", 1797633719311))
        self.assertFalse(reserve(self.root, "pb60-telegram-delivery-v1", "1797633655917", 1797633719311))
        self.assertEqual(json.loads((self.root/LEDGER).read_text())["delivered"]["1797633655917"]["status"], "ATTEMPTED")
    @patch("pb60_delivery_reservation.git")
    def test_remote_advanced_rejected(self, git):
        git.side_effect = lambda root, *args, **kwargs: (
            "pb60-telegram-delivery-v1" if args[0] == "branch" else
            "" if args[0] == "status" else
            "old" if args[0] == "rev-parse" else
            "new\trefs/heads/pb60-telegram-delivery-v1" if args[0] == "ls-remote" else "")
        with self.assertRaisesRegex(ValueError, "remote advanced"):
            reserve(self.root, "pb60-telegram-delivery-v1", "1797633655917", 1797633719311)

if __name__ == "__main__":
    unittest.main()
