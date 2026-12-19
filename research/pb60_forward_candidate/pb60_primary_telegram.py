"""PB60 research-only primary Telegram notifier. Dry-run by default.

Reads a frozen snapshot of the *isolated* PB60 forward ledger. This program does
not fetch private data, modify model scores, or run automatically.
"""
import argparse
import json
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path

MAX_AGE_MS = 3 * 60_000
VERSION = "V1-D-PB60-shadow-1.0"


def eligible(state, now_ms, delivered):
    if state.get("version") != VERSION:
        raise ValueError("PB60 version mismatch")
    if state.get("telegram_enabled") is not False:
        raise ValueError("unexpected source Telegram flag")
    if not isinstance(state.get("events"), list):
        raise ValueError("invalid events ledger")
    accepted = []
    seen = set()
    for event in state["events"]:
        if not isinstance(event, dict) or not isinstance(event.get("id"), str):
            raise ValueError("invalid event record")
        if event["id"] in seen:
            raise ValueError("duplicate event id in forward ledger")
        seen.add(event["id"])
        if event.get("status") != "ACCEPT" or event.get("outcome", "PENDING") != "PENDING":
            continue
        eid = str(event["id"])
        decision = event.get("decision_ms")
        source = event.get("source_time")
        if type(decision) is not int or type(source) is not int:
            raise ValueError("invalid event timestamps")
        if eid in delivered or not (0 <= now_ms - decision <= MAX_AGE_MS):
            continue
        if not (0 <= decision - source <= MAX_AGE_MS):
            continue
        if type(event.get("source_reference")) not in (int, float) or not (0 < event["source_reference"] < 1e9):
            raise ValueError("invalid source reference")
        accepted.append(event)
    return accepted


def message(event):
    return ("🚀【PB60｜上涨专项｜60分钟｜研究信号】\n\n"
            "🟢 方向：UP ↑\n"
            f"事件编号：{event['id']}\n"
            f"信号时间（UTC毫秒）：{event['source_time']}\n"
            f"决策时间（UTC毫秒）：{event['decision_ms']}\n"
            f"来源参考价格：{event['source_reference']} USDT\n"
            "状态：前瞻研究候选，尚未验证稳定胜率。\n"
            "不是实盘买卖指令。")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--state", required=True, type=Path)
    p.add_argument("--delivery", required=True, type=Path)
    p.add_argument("--send", action="store_true", help="Explicitly enable network delivery")
    args = p.parse_args()
    state = json.loads(args.state.read_text(encoding="utf-8"))
    ledger = json.loads(args.delivery.read_text(encoding="utf-8")) if args.delivery.exists() else {}
    if ledger.get("version", "pb60_delivery_1") != "pb60_delivery_1":
        raise ValueError("delivery ledger version mismatch")
    delivered = ledger.get("delivered", {})
    if not isinstance(delivered, dict):
        raise ValueError("invalid delivery ledger")
    now = int(time.time() * 1000)
    candidates = eligible(state, now, delivered)
    if args.send and candidates:
        raise RuntimeError("LIVE DELIVERY BLOCKED: no durable cross-run reservation/CAS; do not send")
    print(f"PB60 eligible fresh events: {len(candidates)}; send_enabled={args.send}")
    if not args.send:
        return
    if not args.delivery.exists():
        raise RuntimeError("Initialize durable delivery ledger before sending")
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        raise RuntimeError("Primary Telegram credentials missing")
    # A failed/ambiguous request is NOT automatically retried.
    for event in candidates:
        eid = str(event["id"])
        # Persist attempt before network call to prevent duplicate delivery on timeouts.
        delivered[eid] = {"status": "ATTEMPTED", "at_ms": now}
        args.delivery.write_text(json.dumps({"version": "pb60_delivery_1", "delivered": delivered},
                                            ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        data = urllib.parse.urlencode({"chat_id": chat, "text": message(event)}).encode()
        request = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage",
                                         data=data, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                result = json.load(response)
            if not result.get("ok") or not result.get("result", {}).get("message_id"):
                raise RuntimeError("Telegram did not confirm delivery")
            delivered[eid] = {"status": "SENT", "at_ms": now,
                              "message_id": result["result"]["message_id"]}
        finally:
            args.delivery.write_text(json.dumps({"version": "pb60_delivery_1", "delivered": delivered},
                                                ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
