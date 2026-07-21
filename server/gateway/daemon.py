"""Keyless Unix-socket JSON-line server. The on-box front door for the CLI."""
import json
import os
import socket
import threading
from pathlib import Path

import config
from handlers import Handlers

_VERBS = {"search", "save", "list", "supersede", "contradictions", "resolve", "file"}


def dispatch(h: Handlers, req: dict) -> dict:
    if not isinstance(req, dict):
        return {"ok": False, "error": "malformed request: expected a JSON object"}
    op = req.get("op")
    try:
        if op == "ping":
            return {"ok": True, "result": {"pong": True}}
        if op not in _VERBS:
            return {"ok": False, "error": f"unknown op: {op!r}"}
        args = {k: v for k, v in req.items() if k != "op"}
        result = getattr(h, op)(**args)
        return {"ok": True, "result": result}
    except TypeError as e:
        return {"ok": False, "error": f"bad args for {op}: {e}"}
    except Exception as e:  # surfaced to the CLI as a visible error
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


def _handle(conn: socket.socket, h: Handlers) -> None:
    try:
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = conn.recv(4096)
            if not chunk:
                break
            buf += chunk
        if not buf.strip():
            return
        req = json.loads(buf)
        resp = dispatch(h, req)
        conn.sendall((json.dumps(resp) + "\n").encode())
    except Exception as e:
        try:
            conn.sendall((json.dumps({"ok": False, "error": str(e)}) + "\n").encode())
        except Exception:
            pass
    finally:
        conn.close()


def serve(socket_path: Path, repo: Path) -> None:
    socket_path = Path(socket_path)
    socket_path.parent.mkdir(parents=True, exist_ok=True)
    if socket_path.exists():
        socket_path.unlink()
    h = Handlers(repo)
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(socket_path))
    os.chmod(socket_path, 0o600)
    # listen() AFTER chmod: a client cannot connect until listen(), so the
    # 0o600 mode is guaranteed in place before any connection is possible.
    srv.listen(16)
    while True:
        conn, _ = srv.accept()
        threading.Thread(target=_handle, args=(conn, h), daemon=True).start()


def main(argv=None) -> int:
    serve(config.SOCKET_PATH, config.KB_REPO)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
