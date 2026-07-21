"""know — thin CLI client for the on-box brain daemon. Stdlib only; single-file zipapp."""
import argparse
import json
import os
import socket
import sys
from pathlib import Path

DEFAULT_SOCKET = "/run/know/know.sock"
KNOW_CONFIG = os.environ.get("KNOW_CONFIG", "/etc/know/config")


def _config_user():
    """Fallback identity source: read KNOW_USER_FILE from the box config
    (/etc/know/config), expanding env vars ($HOME) at call time so it resolves
    per-session. Returns the stripped file contents, or None."""
    # Re-read KNOW_CONFIG from the environment on every call (not just the module-level
    # default) so tests — and any per-session override — can point this at a scratch file.
    cfg_path = os.environ.get("KNOW_CONFIG", KNOW_CONFIG)
    try:
        with open(cfg_path) as f:
            for line in f:
                line = line.strip()
                if line.startswith("KNOW_USER_FILE="):
                    raw = line.split("=", 1)[1].strip().strip('"').strip("'")
                    return Path(os.path.expandvars(raw)).read_text().strip() or None
    except OSError:
        return None
    return None


def _resolve_user(cli_user):
    if cli_user:
        return cli_user.strip()
    for env in ("KNOW_USER",):
        v = os.environ.get(env, "").strip()
        if v:
            return v
    path = os.environ.get("KNOW_USER_FILE", "").strip()
    if path:
        try:
            v = Path(os.path.expandvars(path)).read_text().strip()
            if v:
                return v
        except OSError:
            pass
    v = _config_user()
    if v:
        return v
    return os.environ.get("USER", "").strip() or "anonymous"


def _request(payload, socket_path):
    c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        c.connect(socket_path)
    except OSError as e:
        return {"ok": False, "error": f"cannot reach know daemon at {socket_path}: {e}"}
    try:
        c.sendall((json.dumps(payload) + "\n").encode())
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = c.recv(4096)
            if not chunk:
                break
            buf += chunk
        return json.loads(buf) if buf.strip() else {"ok": False, "error": "empty response"}
    finally:
        c.close()


def _render_search(res):
    if res.get("empty"):
        print(res.get("note") or "The brain is empty.")
        return
    root = (res.get("root") or "").rstrip("/")
    hits = res.get("hits") or []
    if hits:
        for h in hits:
            flag = "  ⚠ disputed" if h.get("disputed") else ""
            # absolute path so the reader opens THIS brain's file, never guesses the KB root
            path = f"{root}/{h['path']}" if root else h["path"]
            print(f"- {h['title']}  [{h.get('type','')}]  {path}{flag}")
            if h.get("snippet"):
                print(f"    {h['snippet']}")
        if res.get("secretary_behind"):
            print("\n(note: the inbox is ahead of curation — some facts may not be organized yet)")
    else:
        print(f"No curated matches. ({res.get('curated',0)} curated / {res.get('raw',0)} in inbox)")
    srcs = res.get("source_hits") or []
    if srcs:
        print("\n— also found in raw sources (not curated facts) —")
        for s in srcs:
            label = " · ".join(x for x in (s.get("kind"), s.get("source"), s.get("date")) if x)
            path = f"{root}/{s['path']}" if root else s["path"]
            print(f"- {s['title']}  [{label}]  {path}")
            if s.get("snippet"):
                print(f"    {s['snippet']}")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    sock = os.environ.get("KNOW_SOCKET", DEFAULT_SOCKET)
    p = argparse.ArgumentParser(prog="know")
    p.add_argument("--user")
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("search"); sp.add_argument("query", nargs="+")
    ss = sub.add_parser("save"); ss.add_argument("title"); ss.add_argument("--body", default="-")
    ss.add_argument("--type"); ss.add_argument("--tags"); ss.add_argument("--source")
    sl = sub.add_parser("list"); sl.add_argument("filter", nargs="?")
    su = sub.add_parser("supersede"); su.add_argument("id"); su.add_argument("--by")
    sub.add_parser("contradictions")
    sr = sub.add_parser("resolve"); sr.add_argument("id"); sr.add_argument("decision", choices=["keep","replace"])
    sr.add_argument("--correction"); sr.add_argument("--note")
    sub.add_parser("setup")
    sfile = sub.add_parser("file")
    sfile.add_argument("--title", required=True)
    sfile.add_argument("--body", default="-")
    sfile.add_argument("--kind", default="doc")
    sfile.add_argument("--source", default="pasted")
    sfile.add_argument("--id")
    sfile.add_argument("--date")
    a = p.parse_args(argv)
    user = _resolve_user(a.user)

    if a.cmd == "setup":
        r = _request({"op": "ping"}, sock)
        print("know: connected" if r.get("ok") else f"know: NOT connected ({r.get('error')})")
        return 0 if r.get("ok") else 1
    if a.cmd == "search":
        r = _request({"op": "search", "query": " ".join(a.query)}, sock)
    elif a.cmd == "save":
        body = sys.stdin.read() if a.body == "-" and not sys.stdin.isatty() else (a.body if a.body != "-" else "")
        tags = [t.strip() for t in a.tags.split(",")] if a.tags else None
        r = _request({"op": "save", "title": a.title, "body": body, "type": a.type,
                      "tags": tags, "source": a.source, "user": user}, sock)
    elif a.cmd == "file":
        body = sys.stdin.read() if a.body == "-" and not sys.stdin.isatty() else (a.body if a.body != "-" else "")
        r = _request({"op": "file", "title": a.title, "body": body, "kind": a.kind,
                      "source": a.source, "id": a.id, "date": a.date, "user": user}, sock)
    elif a.cmd == "list":
        r = _request({"op": "list", "filt": a.filter}, sock)
    elif a.cmd == "supersede":
        r = _request({"op": "supersede", "fact_id": a.id, "by": a.by, "user": user}, sock)
    elif a.cmd == "contradictions":
        r = _request({"op": "contradictions"}, sock)
    elif a.cmd == "resolve":
        r = _request({"op": "resolve", "ident": a.id, "decision": a.decision,
                      "correction": a.correction, "note": a.note, "user": user}, sock)
    else:
        p.error("unknown command")

    if not r.get("ok"):
        print(f"know error: {r.get('error')}", file=sys.stderr)
        return 1
    if a.cmd == "search":
        _render_search(r["result"])
    else:
        print(json.dumps(r["result"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
