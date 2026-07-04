"""SessionStart hook — URL resolution, caching, and silence-on-failure. Stdlib only."""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import session_start  # noqa: E402


def test_url_prefers_explicit_env(monkeypatch):
    monkeypatch.setenv("KNOW_MCP_URL", "https://h/mcp/s/alice/")
    assert session_start._url() == "https://h/mcp/s/alice/"


def test_url_rejects_unexpanded_placeholder(monkeypatch):
    monkeypatch.setenv("KNOW_MCP_URL", "${user_config.mcp_url}")
    monkeypatch.delenv("KNOW_HOST", raising=False)
    monkeypatch.delenv("KNOW_SECRET", raising=False)
    assert session_start._url() == ""


def test_url_managed_overlay_fallback(monkeypatch):
    monkeypatch.delenv("KNOW_MCP_URL", raising=False)
    monkeypatch.setenv("KNOW_HOST", "brain.example")
    monkeypatch.setenv("KNOW_SECRET", "sek")
    monkeypatch.setenv("KNOW_USER", "bob")
    assert session_start._url() == "https://brain.example/mcp/sek/bob/"


def test_main_prints_cached_summary(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("KNOW_MCP_URL", "https://h/mcp/s/alice/")
    monkeypatch.setattr(session_start, "_cache_path",
                        lambda url: str(tmp_path / "cache.json"))
    (tmp_path / "cache.json").write_text(json.dumps({"ts": time.time(), "text": "42 facts"}))
    session_start.main()
    out = capsys.readouterr().out
    assert "<know-brain-summary>" in out and "42 facts" in out


def test_main_silent_when_fetch_fails(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("KNOW_MCP_URL", "https://h/mcp/s/alice/")
    monkeypatch.setattr(session_start, "_cache_path",
                        lambda url: str(tmp_path / "cache.json"))
    monkeypatch.setattr(session_start, "_fetch", lambda url: (_ for _ in ()).throw(OSError("down")))
    session_start.main()
    assert capsys.readouterr().out == ""
