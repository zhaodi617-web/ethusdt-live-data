# PB60 first-Telegram integration candidate

Status: PROPOSAL ONLY — NOT ENABLED. No Telegram sends, no production writes.

## Source of truth
- Private isolated forward ledger: observer-ladder-private-data, branch pb60-forward-ledger-v1, research/pb60_forward_v1/state.json.
- PB60 model: research/pb60_forward_candidate/pb60.py (frozen version V1-D-PB60-shadow-1.0).
- Primary Telegram secret names: TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID (never expose values).

## Release gates
1. Confirm isolated ledger is current and the shadow workflow is healthy. No retrospective sends.
2. Only ACCEPT events with outcome PENDING may become research alerts. Require source_time within 3 minutes of delivery decision, and a completed, immutable event snapshot. Never use an old event to send a new alert.
3. Keep production V1 scripts, CG1/CG2 routes, scoring, and shadow model untouched.
4. A separate sender workflow, isolated delivery ledger, and idempotency key (PB60 version + event id + recipient) must be introduced and tested before enablement.
5. Record Telegram response message_id and attempts. A timeout is delivery-unknown, not automatically safe to resend. Do not claim delivered without acknowledgement.
6. Chinese format: 🚀 PB60｜上涨专项｜60分钟｜研究信号, with event time, actual observation/decision time, source price, expected expiry, and explicit research-only disclaimer.
7. No trade execution. No automatic changes to the model's historical outcomes or frozen thresholds.
8. Tests: accepted fresh event; rejected event; stale event; duplicate; missing credential; Telegram 4xx/5xx; ambiguous timeout; source lag; source rewrite; upstream failure; two-bot isolation.
9. Separate explicit activation review after tests and recent prospective evidence; rollback by disabling only the new sender.

## Current evidence
Initial isolated ledger inspection: 1 opportunity, 0 ACCEPT, 0 verified directions. No established PB60 hit rate. Do not portray this as a validated winning model.
