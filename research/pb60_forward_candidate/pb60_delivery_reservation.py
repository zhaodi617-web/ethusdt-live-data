"""Reserve PB60 notification ids in a private git branch BEFORE any network send.

Requires a checkout of the dedicated private delivery branch with push credentials.
Never operates on production/main or the PB60 forward research ledger branch.
A successful push is the durable authorization to attempt delivery. No retry after
ambiguous delivery, preserving at-most-once attempts rather than guaranteed arrival.
"""
import argparse
import json
import subprocess
from pathlib import Path

VERSION = "pb60_delivery_1"
LEDGER = "research/pb60_telegram_delivery_v1/delivery.json"

def git(root, *args, timeout=40):
    return subprocess.run(["git", "-C", str(root), *args], check=True,
                          capture_output=True, text=True, timeout=timeout).stdout.strip()

def reserve(root, branch, event_id, now_ms):
    if branch != "pb60-telegram-delivery-v1":
        raise ValueError("refusing non-delivery branch")
    if not event_id.isdigit() or len(event_id) > 20:
        raise ValueError("invalid PB60 event id")
    if not (0 < now_ms < 10**14):
        raise ValueError("invalid time")
    root = Path(root)
    # actions/checkout may leave a detached HEAD; validate the checked-out commit
    # against the dedicated remote ref instead of requiring a local branch name.
    if git(root, "status", "--porcelain"):
        raise ValueError("dirty delivery checkout")
    remote = git(root, "ls-remote", "origin", "refs/heads/" + branch).split()
    if len(remote) != 2 or remote[1] != "refs/heads/" + branch:
        raise ValueError("dedicated delivery remote ref missing")
    if git(root, "rev-parse", "HEAD") != remote[0]:
        raise ValueError("remote advanced; abort and re-evaluate")
    path = root / LEDGER
    if not path.exists():
        raise ValueError("delivery ledger must be initialized and reviewed")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("version") != VERSION or not isinstance(data.get("delivered"), dict):
        raise ValueError("invalid delivery ledger")
    if event_id in data["delivered"]:
        return False
    data["delivered"][event_id] = {"status": "ATTEMPTED", "at_ms": now_ms}
    path.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    git(root, "add", "--", LEDGER)
    git(root, "commit", "-m", "Reserve PB60 Telegram event " + event_id)
    # Fast-forward push is compare-and-swap: concurrent winners cannot both reserve.
    git(root, "push", "origin", "HEAD:refs/heads/" + branch, timeout=65)
    # Read back the remote tip. A successful push must be visible before delivery.
    remote_after = git(root, "ls-remote", "origin", "refs/heads/" + branch).split()
    if len(remote_after) != 2 or remote_after[0] != git(root, "rev-parse", "HEAD"):
        raise RuntimeError("reservation push not confirmed by remote; no Telegram send")
    return True

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--repo", type=Path, required=True)
    p.add_argument("--branch", default="pb60-telegram-delivery-v1")
    p.add_argument("--event-id", required=True)
    p.add_argument("--now-ms", type=int, required=True)
    a = p.parse_args()
    print("RESERVED" if reserve(a.repo, a.branch, a.event_id, a.now_ms) else "ALREADY_RESERVED")

if __name__ == "__main__":
    main()
