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


def test_curate_self_retrigger_with_multiple_moved_facts_does_not_raise(monkeypatch):
    """moved_to_superseded is a list of raw fact ids, not a count. A pass that moves
    several facts and still has backlog remaining must not raise (list > int) and
    must schedule the drain-backlog retrigger (_drain_curate)."""
    monkeypatch.setattr(know_app, "CURATE", {"writes": 0, "last_run": 0.0, "scheduled": False})
    monkeypatch.setattr(know_app, "CURATE_DRAIN_SECS", 0)

    calls = []

    def fake_run_pass(repo):
        calls.append(repo)
        if len(calls) == 1:
            return {"status": "committed", "raw_remaining": 3,
                     "moved_to_superseded": ["f1", "f2", "f3"]}
        return {"status": "committed", "raw_remaining": 0, "moved_to_superseded": []}

    monkeypatch.setattr(know_app, "run_pass", fake_run_pass)

    async def run():
        result = await know_app._curate("test")
        scheduled_after_first_pass = know_app.CURATE["scheduled"]
        # drain the fire-and-forget retrigger task so any exception surfaces here
        pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        await asyncio.gather(*pending)
        return result, scheduled_after_first_pass

    result, scheduled_after_first_pass = asyncio.run(run())
    assert result["status"] == "committed"
    assert scheduled_after_first_pass is True
    assert len(calls) == 2  # the drain-backlog retrigger actually fired


