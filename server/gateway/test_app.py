"""App endpoint tests — healthz inventory (no agent, no network)."""
import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import config
import app as know_app
from store import GitStore


@pytest.fixture()
def client(tmp_path, monkeypatch):
    kb = tmp_path / "kb"
    monkeypatch.setattr(config, "KB_REPO", kb)
    monkeypatch.setattr(know_app, "KB_REPO", kb)
    monkeypatch.setattr(know_app, "CURATE", {"writes": 0, "last_run": 0.0, "scheduled": False})
    GitStore(kb).ensure_layout()
    return TestClient(know_app.app)


def test_healthz_reports_kb_inventory(client, tmp_path):
    kb = config.KB_REPO
    (kb / "curated" / "a.md").write_text("---\ntype: Fact\ntitle: A\n---\na\n")
    (kb / "raw" / "b.md").write_text("---\ntype: Fact\ntitle: B\n---\nb\n")
    r = client.get("/healthz")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["curated_facts"] == 1
    assert body["raw_backlog"] == 1
    assert body["open_contradictions"] == 0
    assert body["curation_scheduled"] is False


def test_viewer_url_uses_configured_public_url(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PUBLIC_URL", "https://brain.example.com")
    monkeypatch.setattr(config, "SECRET", "sekret")
    out = asyncio.run(know_app.Handlers(tmp_path).viewer("https://ignored.host"))
    assert "https://brain.example.com/viewer/sekret/" in out


def test_viewer_url_falls_back_to_dialed_host(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PUBLIC_URL", "")
    monkeypatch.setattr(config, "SECRET", "sk2")
    out = asyncio.run(know_app.Handlers(tmp_path).viewer("https://dialed.host/"))
    assert "https://dialed.host/viewer/sk2/" in out


def test_viewer_url_unconfigured_is_honest(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PUBLIC_URL", "")
    monkeypatch.setattr(config, "SECRET", "sk3")
    out = asyncio.run(know_app.Handlers(tmp_path).viewer(""))
    assert "isn't configured" in out
    assert "sk3" not in out  # don't leak the secret in a URL we can't actually build


def test_curate_error_alerts(monkeypatch):
    import app as app_mod
    calls = []
    monkeypatch.setattr(app_mod.alerts, "alert", lambda t: calls.append(t))
    monkeypatch.setattr(app_mod, "run_pass", lambda repo: {"status": "error", "reason": "agent exploded"})
    asyncio.run(app_mod._curate("test"))
    assert calls and "agent exploded" in calls[0]


def test_curate_benign_statuses_do_not_alert(monkeypatch):
    import app as app_mod
    calls = []
    monkeypatch.setattr(app_mod.alerts, "alert", lambda t: calls.append(t))
    monkeypatch.setattr(app_mod, "run_pass", lambda repo: {"status": "noop", "reason": "nothing_new"})
    asyncio.run(app_mod._curate("test"))
    assert calls == []



def test_save_echo_includes_duplicate_warning(monkeypatch, tmp_path):
    import app as app_mod
    h = app_mod.Handlers(tmp_path / "kb")
    monkeypatch.setattr(h.store, "save", lambda *a, **kw: {
        "status": "saved", "id": "x1", "title": "T",
        "possible_duplicates": ["Existing fact"]})
    monkeypatch.setattr(app_mod, "note_write", lambda n=1: None, raising=False)
    out = asyncio.run(h.save("T", "b", None, [], None, "alice"))
    assert "Existing fact" in out and "duplicate" in out.lower()


def test_viewer_accepts_readonly_secret(monkeypatch):
    import app as app_mod
    monkeypatch.setattr(app_mod.config, "SECRET", "mainsecret")
    monkeypatch.setattr(app_mod.config, "VIEWER_SECRET", "viewonly")
    monkeypatch.setattr(app_mod, "_viewer_html", lambda: "<html>ok</html>")
    resp = asyncio.run(app_mod._viewer("viewonly"))
    assert resp.status_code == 200
    resp = asyncio.run(app_mod._viewer("wrong"))
    assert resp.status_code == 404


def test_viewer_tool_hands_out_readonly_url(monkeypatch):
    import app as app_mod
    monkeypatch.setattr(app_mod.config, "SECRET", "mainsecret")
    monkeypatch.setattr(app_mod.config, "VIEWER_SECRET", "viewonly")
    monkeypatch.setattr(app_mod.config, "PUBLIC_URL", "https://brain.example")
    h = app_mod.Handlers(Path("/nonexistent"))
    out = asyncio.run(h.viewer(""))
    assert "/viewer/viewonly/" in out and "mainsecret" not in out
