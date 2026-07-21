"""Store tests — save/list/supersede round-trip through a real temp git repo, with
scrub-on-write and bot-identity attribution. No claude, no network."""
import subprocess

import pytest

import config
import fts
import layout
from store import GitStore, parse_md, render_md, _git


@pytest.fixture()
def store(tmp_path):
    s = GitStore(tmp_path / "kb")
    s.ensure_layout()
    return s


def _log_authors(repo):
    out = subprocess.run(["git", "-C", str(repo), "log", "--format=%ae"],
                         capture_output=True, text=True).stdout.split()
    return out


def test_save_writes_raw_file_committed_as_capture(store):
    r = store.save("Our gateway is Kong", "We front all traffic with Kong.",
                   type="Architecture", attribution="alice")
    assert r["status"] == "saved"
    f = store.repo / r["path"]
    assert f.exists() and f.parent.name == layout.INBOX
    meta, body = parse_md(f.read_text())
    assert meta["title"] == "Our gateway is Kong"
    assert meta["type"] == "Architecture"     # OKF required field
    assert meta["author"] == "alice"
    assert meta["timestamp"] and meta["id"] == r["id"]
    assert "Kong" in body
    # committed under the reserved capture identity (the classifier keys on this)
    assert _log_authors(store.repo)[0] == config.CAPTURE_IDENTITY[1]


def test_save_defaults_type_to_fact(store):
    r = store.save("plain", "a plain fact", attribution="x")
    meta, _ = parse_md((store.repo / r["path"]).read_text())
    assert meta["type"] == "Fact"


def test_save_scrubs_secrets(store):
    r = store.save("API key note",
                   "The key is sk-ant-api03-AAAABBBBCCCCDDDDEEEE and ghp_ABCDEFGHIJKLMNOPQRST1234",
                   attribution="bob")
    body = (store.repo / r["path"]).read_text()
    assert "sk-ant-api03" not in body
    assert "ghp_ABCDEFG" not in body
    assert "[REDACTED]" in body


def test_save_empty_body_raises(store):
    with pytest.raises(ValueError):
        store.save("title", "   ", attribution="x")


def test_list_returns_saved_facts(store):
    store.save("Alpha fact", "body a", tags=["a1"], attribution="alice")
    store.save("Beta fact", "body b", attribution="bob")
    r = store.list()
    assert r["count"] == 2
    titles = {f["title"] for f in r["facts"]}
    assert titles == {"Alpha fact", "Beta fact"}
    assert all(f["status"] == "raw" for f in r["facts"])


def test_list_filter_matches_title_and_tags(store):
    store.save("Gateway config", "x", tags=["kong"], attribution="a")
    store.save("Database choice", "y", attribution="a")
    assert {f["title"] for f in store.list("gateway")["facts"]} == {"Gateway config"}
    assert {f["title"] for f in store.list("kong")["facts"]} == {"Gateway config"}  # tag hit
    assert {f["title"] for f in store.list("database")["facts"]} == {"Database choice"}


def test_supersede_moves_to_superseded_never_deletes(store):
    saved = store.save("Old fact", "this is outdated", attribution="alice")
    fid = saved["id"]
    r = store.supersede(fid, by="some new fact", attribution="bob")
    assert r["status"] == "superseded"
    # gone from raw/, present in _superseded/
    assert not (store.repo / saved["path"]).exists()
    moved = list((store.repo / "_superseded").glob("*.md"))
    assert len(moved) == 1
    assert "outdated" in moved[0].read_text()
    # no longer listed
    assert store.list()["count"] == 0


def test_supersede_unknown_id_raises(store):
    with pytest.raises(ValueError):
        store.supersede("notreal")


def test_render_parse_roundtrip():
    meta = {"type": "Decision", "title": "T", "description": "one-liner",
            "tags": ["one", "two"], "timestamp": "2026-06-17T00:00:00Z",
            "author": "x", "surface": "mcp", "source": "doc", "id": "ab12"}
    text = render_md(meta, "the body\n\nmore")
    m2, body = parse_md(text)
    assert m2["type"] == "Decision" and m2["title"] == "T"
    assert m2["tags"] == ["one", "two"]
    assert m2["timestamp"] == "2026-06-17T00:00:00Z" and m2["id"] == "ab12"
    assert body.strip() == "the body\n\nmore"


def test_render_emits_okf_field_order():
    """type/title/description/tags/timestamp lead; extensions follow (OKF order)."""
    text = render_md({"id": "z", "type": "Fact", "title": "T", "timestamp": "t"}, "b")
    keys = [ln.split(":")[0] for ln in text.splitlines() if ":" in ln and not ln.startswith("-")]
    assert keys.index("type") < keys.index("title") < keys.index("timestamp") < keys.index("id")


def test_save_lands_in_inbox_and_indexes(tmp_path):
    idx = fts.FtsIndex(tmp_path / "index.db")
    s = GitStore(tmp_path, index=idx); s.ensure_layout()
    res = s.save("HOME is not stable", "HOME forks per session on Podclave boxes.",
                 type="Gotcha", attribution="joe@acme")
    assert res["status"] == "saved"
    assert res["path"].startswith("_inbox/")
    assert (tmp_path / res["path"]).exists()
    assert idx.search("HOME forks")[0]["path"] == res["path"]


def test_ensure_layout_creates_type_dirs(tmp_path):
    s = GitStore(tmp_path); s.ensure_layout()
    for d in layout.all_type_dirs():
        assert (tmp_path / d).is_dir()
    for d in (layout.INBOX, layout.SUPERSEDED, layout.CONTRA):
        assert (tmp_path / d).is_dir()


def test_supersede_moves_and_deindexes(tmp_path):
    idx = fts.FtsIndex(tmp_path / "index.db")
    s = GitStore(tmp_path, index=idx); s.ensure_layout()
    res = s.save("Old fact", "body text here", type="Fact", attribution="joe@acme")
    s.supersede(res["id"], by=None, attribution="joe@acme")
    assert idx.search("body text") == []
    assert list((tmp_path / "_superseded").glob("*.md"))


def test_ensure_layout_creates_sources_dir(tmp_path):
    GitStore(tmp_path).ensure_layout()
    assert (tmp_path / "_sources").is_dir()


def test_file_source_writes_and_commits(tmp_path):
    st = GitStore(tmp_path); st.ensure_layout()
    res = st.file_source("Q3 billing sync", "We discussed the billing retry schedule.",
                         kind="meeting", source="notes", id="abc123", date="2026-07-20",
                         attribution="alice")
    assert res["status"] == "filed"
    assert res["path"] == "_sources/meeting-notes-abc123.md"
    p = tmp_path / res["path"]
    meta, body = parse_md(p.read_text())
    assert meta["type"] == "Source" and meta["kind"] == "meeting"
    assert meta["source"] == "notes" and meta["date"] == "2026-07-20"
    assert meta["author"] == "alice" and meta["id"] == "abc123"
    assert "billing retry" in body
    assert _git(tmp_path, "log", "-1", "--format=%ae").stdout.strip() == "capture@know.local"


def test_file_source_idempotent_overwrite(tmp_path):
    st = GitStore(tmp_path); st.ensure_layout()
    st.file_source("Q3 sync", "first body", kind="meeting", source="notes", id="abc123")
    n1 = int(_git(tmp_path, "rev-list", "--count", "HEAD").stdout)
    st.file_source("Q3 sync", "second body", kind="meeting", source="notes", id="abc123")
    n2 = int(_git(tmp_path, "rev-list", "--count", "HEAD").stdout)
    files = list((tmp_path / "_sources").glob("*.md"))
    assert len(files) == 1          # overwrote in place, no duplicate
    assert n2 == n1 + 1             # exactly one new commit
    assert parse_md(files[0].read_text())[1].strip() == "second body"


def test_file_source_derives_stable_id_for_pasted(tmp_path):
    st = GitStore(tmp_path); st.ensure_layout()
    r1 = st.file_source("Q3 billing sync", "body one", kind="doc", source="pasted",
                        id=None, date="2026-07-20")
    assert r1["path"] == "_sources/doc-pasted-2026-07-20-q3-billing-sync.md"
    r2 = st.file_source("Q3 billing sync", "body two", kind="doc", source="pasted",
                        id=None, date="2026-07-20")
    assert r2["path"] == r1["path"]     # same paste collides -> overwrite
    assert len(list((tmp_path / "_sources").glob("*.md"))) == 1


def test_file_source_empty_body_rejected(tmp_path):
    st = GitStore(tmp_path); st.ensure_layout()
    with pytest.raises(ValueError):
        st.file_source("Title", "   ", kind="doc")
