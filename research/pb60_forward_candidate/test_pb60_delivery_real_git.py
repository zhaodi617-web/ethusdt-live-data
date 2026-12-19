"""Real local-git integration tests for durable PB60 delivery reservations.

Uses an isolated bare remote and two independent clones; no production access.
"""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from pb60_delivery_reservation import LEDGER, reserve

BRANCH = "pb60-telegram-delivery-v1"
EVENT = "1797633655917"
NOW = 1797633719311

def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True,
                          text=True, capture_output=True).stdout.strip()

class RealGitReservationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.remote = self.base / "remote.git"
        subprocess.run(["git", "init", "--bare", str(self.remote)], check=True,
                       capture_output=True)
        self.a = self.base / "a"
        self.b = self.base / "b"
        subprocess.run(["git", "clone", str(self.remote), str(self.a)], check=True,
                       capture_output=True)
        git(self.a, "config", "user.email", "pb60-test@example.invalid")
        git(self.a, "config", "user.name", "PB60 CI")
        git(self.a, "checkout", "-b", BRANCH)
        p = self.a / LEDGER
        p.parent.mkdir(parents=True)
        p.write_text(json.dumps({"version":"pb60_delivery_1","delivered":{}}))
        git(self.a, "add", LEDGER)
        git(self.a, "commit", "-m", "initialize")
        git(self.a, "push", "origin", "HEAD:refs/heads/" + BRANCH)
        subprocess.run(["git", "clone", "--branch", BRANCH, str(self.remote),
                        str(self.b)], check=True, capture_output=True)
        git(self.b, "config", "user.email", "pb60-test@example.invalid")
        git(self.b, "config", "user.name", "PB60 CI")
    def test_real_push_persists_reservation_and_deduplicates(self):
        self.assertTrue(reserve(self.a, BRANCH, EVENT, NOW))
        git(self.b, "pull", "--ff-only")
        self.assertFalse(reserve(self.b, BRANCH, EVENT, NOW))
        ledger = json.loads((self.b / LEDGER).read_text())
        self.assertEqual(ledger["delivered"][EVENT]["status"], "ATTEMPTED")
    def test_stale_clone_fails_closed_without_remote_write(self):
        self.assertTrue(reserve(self.a, BRANCH, EVENT, NOW))
        with self.assertRaisesRegex(ValueError, "remote advanced"):
            reserve(self.b, BRANCH, "1797633655918", NOW)
        git(self.b, "pull", "--ff-only")
        ledger = json.loads((self.b / LEDGER).read_text())
        self.assertNotIn("1797633655918", ledger["delivered"])
    def test_detached_head_can_reserve_safely(self):
        git(self.a, "checkout", "--detach")
        self.assertTrue(reserve(self.a, BRANCH, EVENT, NOW))
        git(self.b, "pull", "--ff-only")
        self.assertIn(EVENT, json.loads((self.b / LEDGER).read_text())["delivered"])

if __name__ == "__main__":
    unittest.main()
