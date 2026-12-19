"""PB60 delivery orchestrator: isolated private ledger, explicit opt-in only."""
import argparse
import json
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path
from pb60_primary_telegram import eligible, message
from pb60_delivery_reservation import reserve, LEDGER

def run(state_path, repo, send=False, now_ms=None):
    now = int(time.time()*1000) if now_ms is None else now_ms
    state = json.loads(Path(state_path).read_text(encoding="utf-8"))
    ledger = json.loads((Path(repo)/LEDGER).read_text(encoding="utf-8"))
    if ledger.get("version") != "pb60_delivery_1" or not isinstance(ledger.get("delivered"), dict):
        raise ValueError("invalid delivery ledger")
    events = eligible(state, now, ledger["delivered"])
    print("PB60 fresh eligible:", len(events), "delivery_enabled:", send)
    if not send:
        return len(events)
    if os.environ.get("PB60_PRIMARY_TELEGRAM_ENABLE") != "YES":
        raise RuntimeError("PB60 delivery feature flag is not enabled")
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        raise RuntimeError("primary Telegram credentials missing")
    # Fail closed on multiple simultaneous fresh signals; operator review required.
    if len(events) > 1:
        raise RuntimeError("multiple candidates: refuse ambiguous delivery")
    for event in events:
        # CAS reservation must succeed remotely BEFORE contacting Telegram.
        if not reserve(repo, "pb60-telegram-delivery-v1", event["id"], now):
            continue
        body = urllib.parse.urlencode({"chat_id":chat,"text":message(event)}).encode()
        req = urllib.request.Request("https://api.telegram.org/bot"+token+"/sendMessage",
                                     data=body, method="POST")
        with urllib.request.urlopen(req, timeout=15) as resp:
            result = json.load(resp)
        if not result.get("ok") or not result.get("result", {}).get("message_id"):
            raise RuntimeError("Telegram response did not confirm delivery")
        print("PB60 Telegram delivered; event:", event["id"])
    return len(events)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--state",type=Path,required=True)
    p.add_argument("--delivery-repo",type=Path,required=True)
    p.add_argument("--send",action="store_true")
    a=p.parse_args()
    run(a.state,a.delivery_repo,a.send)

if __name__=="__main__":
    main()
