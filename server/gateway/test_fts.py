from pathlib import Path
import fts, store, layout

def _concept(repo, d, name, type_, title, body, tags=""):
    (repo / d).mkdir(parents=True, exist_ok=True)
    meta = {"type": type_, "title": title, "tags": tags}
    (repo / d / name).write_text(store.render_md(meta, body))

def test_rebuild_and_rank(tmp_path):
    repo = tmp_path
    _concept(repo, "runbooks", "retry.md", "Runbook", "Payments retry backoff",
             "The payments service retries with exponential backoff.")
    _concept(repo, "reference", "colors.md", "Reference", "Brand colors",
             "The brand palette is defined here.")
    idx = fts.FtsIndex(repo / "index.db")
    assert idx.rebuild(repo) == 2
    hits = idx.search("payments retry")
    assert hits[0]["path"] == "runbooks/retry.md"
    assert hits[0]["title"] == "Payments retry backoff"
    assert hits[0]["disputed"] is False

def test_disputed_flag(tmp_path):
    repo = tmp_path
    _concept(repo, "runbooks", "mysql.md", "Runbook", "MySQL restart", "Use systemctl.")
    idx = fts.FtsIndex(repo / "index.db"); idx.rebuild(repo)
    hits = idx.search("mysql", disputed={"runbooks/mysql.md"})
    assert hits[0]["disputed"] is True

def test_upsert_and_delete(tmp_path):
    repo = tmp_path
    idx = fts.FtsIndex(repo / "index.db"); idx.rebuild(repo)
    _concept(repo, "gotchas", "g.md", "Gotcha", "Home is not stable", "HOME forks per session.")
    idx.upsert(repo, "gotchas/g.md")
    assert idx.search("HOME forks")[0]["path"] == "gotchas/g.md"
    idx.delete("gotchas/g.md")
    assert idx.search("HOME forks") == []

def test_search_with_embedded_quote_does_not_crash(tmp_path):
    repo = tmp_path
    _concept(repo, "runbooks", "retry.md", "Runbook", "Payments retry",
             "Exponential backoff on payments.")
    idx = fts.FtsIndex(repo / "index.db"); idx.rebuild(repo)
    hits = idx.search('payments"')      # stray quote must not blank a valid word
    assert hits and hits[0]["path"] == "runbooks/retry.md"

def test_search_or_semantics_tolerates_a_missing_term(tmp_path):
    repo = tmp_path
    _concept(repo, "decisions", "enc.md", "Decision", "Itin planner API encryption at rest",
             "The itin-planner-api encrypts email at rest with a deterministic scheme.")
    _concept(repo, "reference", "colors.md", "Reference", "Brand colors", "the palette lives here")
    idx = fts.FtsIndex(repo / "index.db"); idx.rebuild(repo)
    # "itinerary" is NOT in the doc (it says "itin"), but planner+encryption are — OR still finds it
    hits = idx.search("itinerary planner encryption")
    assert hits and hits[0]["path"] == "decisions/enc.md"


def test_search_empty_query_returns_empty(tmp_path):
    idx = fts.FtsIndex(tmp_path / "index.db"); idx.rebuild(tmp_path)
    assert idx.search("") == []
    assert idx.search("   ") == []

def test_rebuild_includes_inbox_facts(tmp_path):
    repo = tmp_path
    (repo / "_inbox").mkdir()
    (repo / "_inbox" / "raw-ab.md").write_text(
        store.render_md({"type": "Fact", "title": "Fresh capture"}, "A just-saved uncurated fact."))
    (repo / "runbooks").mkdir()
    (repo / "runbooks" / "r.md").write_text(
        store.render_md({"type": "Runbook", "title": "Curated runbook"}, "curated body"))
    idx = fts.FtsIndex(repo / "index.db")
    assert idx.rebuild(repo) == 2                     # both inbox + curated indexed
    assert idx.search("just-saved uncurated")[0]["path"] == "_inbox/raw-ab.md"
