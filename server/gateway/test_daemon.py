# server/gateway/test_daemon.py  (Handlers portion)
import os
from pathlib import Path

import handlers
import store


def _h(tmp_path):
    os.environ["KNOW_NO_SYSTEMD"] = "1"
    h = handlers.Handlers(tmp_path)
    h.store.ensure_layout()
    return h


def test_save_then_search(tmp_path):
    h = _h(tmp_path)
    h.save("Payments retry backoff", "Exponential backoff on the payments service.",
           type="Runbook", tags=None, source=None, user="joe@acme")
    res = h.search("payments retry")
    assert res["hits"][0]["title"] == "Payments retry backoff"
    assert res["empty"] is False
    assert res["root"] == str(tmp_path)   # self-locating: callers open THIS brain's files


def test_search_empty_brain_is_honest(tmp_path):
    h = _h(tmp_path)
    res = h.search("anything")
    assert res["empty"] is True
    assert "nothing" in res["note"].lower() or "empty" in res["note"].lower()


# --- daemon tests (Task 8) ---
import json, socket, threading, time
import daemon, handlers


def test_dispatch_pure(tmp_path):
    import os; os.environ["KNOW_NO_SYSTEMD"] = "1"
    h = handlers.Handlers(tmp_path); h.store.ensure_layout()
    assert daemon.dispatch(h, {"op": "ping"})["ok"] is True
    r = daemon.dispatch(h, {"op": "save", "title": "T", "body": "some body",
                            "type": "Fact", "user": "joe@acme"})
    assert r["ok"] and r["result"]["status"] == "saved"
    s = daemon.dispatch(h, {"op": "search", "query": "some body"})
    assert s["ok"] and s["result"]["hits"][0]["title"] == "T"


def test_dispatch_unknown_op(tmp_path):
    import os; os.environ["KNOW_NO_SYSTEMD"] = "1"
    h = handlers.Handlers(tmp_path); h.store.ensure_layout()
    r = daemon.dispatch(h, {"op": "nope"})
    assert r["ok"] is False and "unknown" in r["error"].lower()


def test_socket_roundtrip(tmp_path):
    import os; os.environ["KNOW_NO_SYSTEMD"] = "1"
    sock = tmp_path / "know.sock"
    t = threading.Thread(target=daemon.serve, args=(sock, tmp_path), daemon=True)
    t.start()
    for _ in range(50):
        if sock.exists(): break
        time.sleep(0.02)
    c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); c.connect(str(sock))
    c.sendall((json.dumps({"op": "ping"}) + "\n").encode())
    buf = b""
    while not buf.endswith(b"\n"):
        buf += c.recv(4096)
    assert json.loads(buf)["ok"] is True
    c.close()


def test_dispatch_non_dict_request_returns_error(tmp_path):
    import os; os.environ["KNOW_NO_SYSTEMD"] = "1"
    h = handlers.Handlers(tmp_path); h.store.ensure_layout()
    for bad in (None, [1, 2], "ping", 5):
        r = daemon.dispatch(h, bad)
        assert r["ok"] is False and "malformed" in r["error"].lower()


def test_concurrent_saves_are_serialized(tmp_path):
    import os, threading
    os.environ["KNOW_NO_SYSTEMD"] = "1"
    h = handlers.Handlers(tmp_path); h.store.ensure_layout()
    def saver(n):
        h.save(f"Concurrent fact {n}", f"body number {n} here", type="Fact", user="joe@acme")
    threads = [threading.Thread(target=saver, args=(i,)) for i in range(5)]
    for t in threads: t.start()
    for t in threads: t.join()
    listed = h.list()
    assert listed["count"] == 5          # all 5 saves committed, no git index race lost a write


def test_file_op_archives_source(tmp_path):
    h = _h(tmp_path)
    res = h.file("Q3 billing sync", "we discussed the billing retry cadence",
                 kind="meeting", source="notes", id="abc123", date="2026-07-20", user="alice")
    assert res["status"] == "filed"
    assert (tmp_path / "_sources" / "meeting-notes-abc123.md").exists()


def test_search_includes_source_hits(tmp_path):
    h = _h(tmp_path)
    h.file("Q3 billing sync", "we discussed the billing retry cadence",
           kind="meeting", source="notes", id="abc123", date="2026-07-20", user="alice")
    res = h.search("billing retry")
    assert res["source_hits"]
    assert res["source_hits"][0]["path"] == "_sources/meeting-notes-abc123.md"


def test_search_source_hits_empty_when_no_source_match(tmp_path):
    h = _h(tmp_path)
    h.save("Payments retry", "backoff", type="Runbook", tags=None, source=None, user="joe")
    res = h.search("payments")
    assert res["source_hits"] == []


def test_file_op_via_dispatch(tmp_path):
    import os; os.environ["KNOW_NO_SYSTEMD"] = "1"
    h = handlers.Handlers(tmp_path); h.store.ensure_layout()
    resp = daemon.dispatch(h, {"op": "file", "title": "Q3 sync", "body": "billing notes",
                               "kind": "meeting", "source": "notes", "id": "abc123",
                               "date": "2026-07-20", "user": "alice"})
    assert resp["ok"] and resp["result"]["status"] == "filed"


def test_file_does_not_trigger_curation(tmp_path, monkeypatch):
    h = _h(tmp_path)
    calls = []
    monkeypatch.setattr(h, "_trigger_curation", lambda: calls.append(1))
    h.file("Q3 sync", "billing notes", kind="meeting", source="notes", id="abc123", user="alice")
    assert calls == []                      # filing a source never curates
    h.save("A fact", "some body", type="Runbook", tags=None, source=None, user="alice")
    assert calls == [1]                     # but saving a fact does (sanity)


def test_file_empty_body_is_clean_error(tmp_path):
    import os; os.environ["KNOW_NO_SYSTEMD"] = "1"
    h = handlers.Handlers(tmp_path); h.store.ensure_layout()
    resp = daemon.dispatch(h, {"op": "file", "title": "T", "body": "   ", "kind": "doc", "user": "alice"})
    assert resp["ok"] is False
    assert "empty" in resp["error"].lower()
