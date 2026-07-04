"""Best-effort out-of-band alerting (Slack-style webhook). One place, three callers:
wake reconcile failures, mirror-lag detection, and event-driven secretary errors.
No webhook configured -> silent no-op; alert delivery must never fail a caller."""
import os

import httpx

import config


def alert(text: str) -> None:
    hook = (os.environ.get("KNOW_ALERT_WEBHOOK") or "").strip()
    if not hook:
        return
    try:
        httpx.post(hook, json={"text": f"[know:{config.NAME}] {text}"}, timeout=10)
    except Exception:  # noqa: BLE001 — alerting is best-effort by definition
        pass
