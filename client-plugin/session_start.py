#!/usr/bin/env python3
"""know session-start hook — inject a one-shot brain summary as session context.

Ambient shared context: the model that knows what the brain covers reaches for
`recall` naturally. Best-effort and SILENT on any failure (an unconfigured or
sleeping brain must never break session start). The summary is cached per-URL
for an hour so resumed sessions don't re-dial the brain.

Env: KNOW_SESSION_CONTEXT=0 disables. URL comes from KNOW_MCP_URL (hooks.json
interpolation) or the managed overlay's KNOW_HOST/KNOW_SECRET/KNOW_USER."""
import hashlib
import json
import os
import time
import urllib.request

TTL = 3600
TAG = "know-brain-summary"


def _url() -> str:
    u = (os.environ.get("KNOW_MCP_URL") or "").strip()
    if u and "${" not in u:
        return u
    host = (os.environ.get("KNOW_HOST") or "").strip()
    secret = (os.environ.get("KNOW_SECRET") or "").strip()
    user = (os.environ.get("KNOW_USER") or "anonymous").strip() or "anonymous"
    if host and secret:
        return f"https://{host}/mcp/{secret}/{user}/"
    return ""


def _cache_path(url: str) -> str:
    h = hashlib.sha1(url.encode()).hexdigest()[:8]
    return os.path.expanduser(f"~/.claude/know-summary-{h}.json")


def _fetch(url: str) -> str:
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": "summary", "arguments": {}}}).encode()
    req = urllib.request.Request(url, data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        msg = json.load(r)
    result = msg.get("result") or {}
    if result.get("isError"):
        return ""
    parts = [c.get("text", "") for c in result.get("content", [])
             if isinstance(c, dict) and c.get("type") == "text"]
    return "\n".join(p for p in parts if p).strip()


def _emit(text: str) -> None:
    print(f"<{TAG}>\n{text}\n"
          f"(Shared team brain — before answering questions about this team/project "
          f"from assumptions, check it with the know `recall` tool.)\n</{TAG}>")


def main() -> None:
    if (os.environ.get("KNOW_SESSION_CONTEXT", "1") or "").strip().lower() in ("0", "false", "no"):
        return
    url = _url()
    if not url:
        return
    cache = _cache_path(url)
    try:
        c = json.load(open(cache))
        if time.time() - c.get("ts", 0) < TTL and c.get("text"):
            _emit(c["text"])
            return
    except Exception:
        pass
    try:
        text = _fetch(url)
    except Exception:
        return
    if not text:
        return
    try:
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        with open(cache, "w") as f:
            json.dump({"ts": time.time(), "text": text}, f)
    except Exception:
        pass
    _emit(text)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass  # a context hook must never fail the session
