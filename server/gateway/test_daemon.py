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


def test_search_empty_brain_is_honest(tmp_path):
    h = _h(tmp_path)
    res = h.search("anything")
    assert res["empty"] is True
    assert "nothing" in res["note"].lower() or "empty" in res["note"].lower()
