import json, socket, threading, time, os
from pathlib import Path
import know_cli

def _fake_daemon(sock_path, responder):
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(sock_path)); srv.listen(4)
    def loop():
        while True:
            conn, _ = srv.accept()
            buf = b""
            while not buf.endswith(b"\n"):
                buf += conn.recv(4096)
            req = json.loads(buf)
            conn.sendall((json.dumps(responder(req)) + "\n").encode()); conn.close()
    threading.Thread(target=loop, daemon=True).start()
    return srv

def test_search_renders_hits(tmp_path, capsys, monkeypatch):
    sock = tmp_path / "s.sock"
    _fake_daemon(sock, lambda req: {"ok": True, "result": {
        "query": req.get("query"), "empty": False, "secretary_behind": False, "note": "",
        "curated": 1, "raw": 0,
        "hits": [{"path":"runbooks/x.md","title":"X","type":"Runbook","score":-1.0,
                  "snippet":"…", "disputed": True}]}})
    monkeypatch.setenv("KNOW_SOCKET", str(sock))
    rc = know_cli.main(["search", "payments", "retry"])
    out = capsys.readouterr().out
    assert rc == 0 and "runbooks/x.md" in out and "disputed" in out.lower()

def test_save_sends_user(tmp_path, monkeypatch):
    sock = tmp_path / "s.sock"; seen = {}
    def responder(req):
        seen.update(req); return {"ok": True, "result": {"status":"saved","id":"ab","title":"T","path":"_inbox/t-ab.md"}}
    _fake_daemon(sock, responder)
    monkeypatch.setenv("KNOW_SOCKET", str(sock)); monkeypatch.setenv("KNOW_USER", "joe@acme")
    rc = know_cli.main(["save", "T", "--body", "some body", "--type", "Fact"])
    time.sleep(0.05)
    assert rc == 0 and seen["user"] == "joe@acme" and seen["op"] == "save"
