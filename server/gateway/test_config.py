import importlib, os
from pathlib import Path
import pytest

@pytest.fixture(autouse=True)
def _restore_config():
    yield
    for k in ("KNOW_KB_REPO", "KNOW_SOCKET", "KNOW_INDEX_DB", "KNOW_USER", "KNOW_USER_FILE"):
        os.environ.pop(k, None)
    import config
    importlib.reload(config)

def _fresh(monkeypatch, **env):
    for k in ("KNOW_KB_REPO","KNOW_SOCKET","KNOW_USER","KNOW_USER_FILE","USER"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    import config
    return importlib.reload(config)

def test_paths_default_and_override(monkeypatch):
    c = _fresh(monkeypatch)
    assert c.KB_REPO == Path("/root/know-kb")
    assert c.SOCKET_PATH == Path("/run/know/know.sock")
    assert c.INDEX_DB == Path("/root/know-kb/.git/know/index.db")
    c = _fresh(monkeypatch, KNOW_KB_REPO="/root/acme-kb")
    assert c.KB_REPO == Path("/root/acme-kb")
    assert c.INDEX_DB == Path("/root/acme-kb/.git/know/index.db")

def test_resolve_user_precedence(monkeypatch, tmp_path):
    c = _fresh(monkeypatch, USER="fallback")
    assert c.resolve_user() == "fallback"
    assert c.resolve_user("flaguser") == "flaguser"
    c = _fresh(monkeypatch, KNOW_USER="envuser", USER="fallback")
    assert c.resolve_user() == "envuser"
    f = tmp_path / "email"; f.write_text("joe@acme\n")
    c = _fresh(monkeypatch, KNOW_USER_FILE=str(f), USER="fallback")
    assert c.resolve_user() == "joe@acme"

def test_no_secret_surface(monkeypatch):
    c = _fresh(monkeypatch)
    assert not hasattr(c, "SECRET")
    assert not hasattr(c, "PUBLIC_URL")
