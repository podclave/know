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
        "curated": 1, "raw": 0, "root": "/root/know-kb",
        "hits": [{"path":"runbooks/x.md","title":"X","type":"Runbook","score":-1.0,
                  "snippet":"…", "disputed": True}]}})
    monkeypatch.setenv("KNOW_SOCKET", str(sock))
    rc = know_cli.main(["search", "payments", "retry"])
    out = capsys.readouterr().out
    # absolute path (root + rel) so the agent opens the right KB, not a guessed one
    assert rc == 0 and "/root/know-kb/runbooks/x.md" in out and "disputed" in out.lower()

def test_save_sends_user(tmp_path, monkeypatch):
    sock = tmp_path / "s.sock"; seen = {}
    def responder(req):
        seen.update(req); return {"ok": True, "result": {"status":"saved","id":"ab","title":"T","path":"_inbox/t-ab.md"}}
    _fake_daemon(sock, responder)
    monkeypatch.setenv("KNOW_SOCKET", str(sock)); monkeypatch.setenv("KNOW_USER", "joe@acme")
    rc = know_cli.main(["save", "T", "--body", "some body", "--type", "Fact"])
    time.sleep(0.05)
    assert rc == 0 and seen["user"] == "joe@acme" and seen["op"] == "save"

def test_resolve_user_reads_box_config(tmp_path, monkeypatch):
    home = tmp_path / "home"; (home / ".podclave").mkdir(parents=True)
    (home / ".podclave" / "user-email").write_text("joe@acme\n")
    cfg = tmp_path / "config"
    cfg.write_text("KNOW_KB_REPO=/root/know-kb\nKNOW_USER_FILE=$HOME/.podclave/user-email\n")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("KNOW_CONFIG", str(cfg))
    monkeypatch.delenv("KNOW_USER", raising=False)
    monkeypatch.delenv("KNOW_USER_FILE", raising=False)
    assert know_cli._resolve_user(None) == "joe@acme"   # expands $HOME per-session

def test_resolve_user_flag_and_env_beat_config(tmp_path, monkeypatch):
    cfg = tmp_path / "config"; cfg.write_text("KNOW_USER_FILE=/nonexistent\n")
    monkeypatch.setenv("KNOW_CONFIG", str(cfg))
    monkeypatch.setenv("KNOW_USER", "envwins")
    assert know_cli._resolve_user(None) == "envwins"
    assert know_cli._resolve_user("flagwins") == "flagwins"

def test_file_sends_payload(tmp_path, monkeypatch):
    sock = tmp_path / "s.sock"; seen = {}
    def responder(req):
        seen.update(req)
        return {"ok": True, "result": {"status": "filed", "path": "_sources/meeting-notes-abc123.md"}}
    _fake_daemon(sock, responder)
    monkeypatch.setenv("KNOW_SOCKET", str(sock)); monkeypatch.setenv("KNOW_USER", "alice")
    rc = know_cli.main(["file", "--title", "Q3 sync", "--body", "some transcript",
                        "--kind", "meeting", "--source", "notes", "--id", "abc123",
                        "--date", "2026-07-20"])
    time.sleep(0.05)
    assert rc == 0
    assert seen["op"] == "file" and seen["title"] == "Q3 sync" and seen["body"] == "some transcript"
    assert seen["kind"] == "meeting" and seen["source"] == "notes"
    assert seen["id"] == "abc123" and seen["date"] == "2026-07-20" and seen["user"] == "alice"

def test_search_renders_source_appendix(tmp_path, capsys, monkeypatch):
    sock = tmp_path / "s.sock"
    _fake_daemon(sock, lambda req: {"ok": True, "result": {
        "query": req.get("query"), "empty": False, "secretary_behind": False, "note": "",
        "curated": 1, "raw": 0, "root": "/root/know-kb",
        "hits": [{"path": "decisions/x.md", "title": "X", "type": "Decision",
                  "score": -1.0, "snippet": "…", "disputed": False}],
        "source_hits": [{"path": "_sources/meeting-notes-abc123.md", "title": "Q3 billing sync",
                         "kind": "meeting", "source": "notes", "date": "2026-07-20",
                         "score": -1.0, "snippet": "…billing…"}]}})
    monkeypatch.setenv("KNOW_SOCKET", str(sock))
    rc = know_cli.main(["search", "billing"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "raw sources" in out
    assert "/root/know-kb/_sources/meeting-notes-abc123.md" in out
    assert "meeting · notes · 2026-07-20" in out

def test_search_omits_appendix_when_no_sources(tmp_path, capsys, monkeypatch):
    sock = tmp_path / "s.sock"
    _fake_daemon(sock, lambda req: {"ok": True, "result": {
        "query": req.get("query"), "empty": False, "secretary_behind": False, "note": "",
        "curated": 1, "raw": 0, "root": "/root/know-kb",
        "hits": [{"path": "decisions/x.md", "title": "X", "type": "Decision",
                  "score": -1.0, "snippet": "…", "disputed": False}],
        "source_hits": []}})
    monkeypatch.setenv("KNOW_SOCKET", str(sock))
    know_cli.main(["search", "billing"])
    assert "raw sources" not in capsys.readouterr().out

def test_search_archive_only_brain_renders_sources_without_concepts(tmp_path, capsys, monkeypatch):
    sock = tmp_path / "s.sock"
    _fake_daemon(sock, lambda req: {"ok": True, "result": {
        "query": req.get("query"), "empty": False, "secretary_behind": False, "note": "",
        "curated": 0, "raw": 0, "root": "/root/know-kb",
        "hits": [],
        "source_hits": [{"path": "_sources/meeting-notes-abc123.md", "title": "Q3 billing sync",
                         "kind": "meeting", "source": "notes", "date": "2026-07-20",
                         "score": -1.0, "snippet": "…billing…"}]}})
    monkeypatch.setenv("KNOW_SOCKET", str(sock))
    rc = know_cli.main(["search", "billing"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "No curated matches." in out
    assert "raw sources" in out
    assert "/root/know-kb/_sources/meeting-notes-abc123.md" in out
