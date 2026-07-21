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
    _concept(repo, "decisions", "enc.md", "Decision", "Field encryption at rest",
             "The billing service encrypts one field at rest with a deterministic scheme.")
    _concept(repo, "reference", "colors.md", "Reference", "Brand colors", "the palette lives here")
    idx = fts.FtsIndex(repo / "index.db"); idx.rebuild(repo)
    # "customer" is absent from the doc, but "field"/"encryption" match — OR still finds it
    hits = idx.search("customer field encryption")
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


def _source(repo, name, title, body, kind="meeting", source="notes", date="2026-07-20"):
    (repo / "_sources").mkdir(parents=True, exist_ok=True)
    meta = {"type": "Source", "title": title, "kind": kind, "source": source, "date": date}
    (repo / "_sources" / name).write_text(store.render_md(meta, body))

def test_search_sources_finds_filed_source(tmp_path):
    repo = tmp_path
    _source(repo, "meeting-notes-q3.md", "Q3 billing sync",
            "We discussed reworking the billing retry schedule at length.")
    idx = fts.FtsIndex(repo / "index.db"); idx.rebuild(repo)
    hits = idx.search_sources("billing retry")
    assert hits and hits[0]["path"] == "_sources/meeting-notes-q3.md"
    assert hits[0]["kind"] == "meeting"
    assert hits[0]["source"] == "notes"
    assert hits[0]["date"] == "2026-07-20"
    assert hits[0]["snippet"]

def test_sources_never_appear_in_concept_search(tmp_path):
    repo = tmp_path
    _source(repo, "meeting-notes-q3.md", "Q3 billing sync",
            "billing billing billing retry retry retry payments payments payments")
    _concept(repo, "runbooks", "r.md", "Runbook", "Payments retry", "payments retry backoff")
    idx = fts.FtsIndex(repo / "index.db"); idx.rebuild(repo)
    hits = idx.search("billing retry payments")
    assert hits, "concept should still match"
    assert all(not h["path"].startswith("_sources/") for h in hits)  # concept scope only

def test_search_sources_capped_at_limit(tmp_path):
    repo = tmp_path
    for i in range(5):
        _source(repo, f"meeting-notes-{i}.md", f"Sync {i}", "billing retry cadence review")
    idx = fts.FtsIndex(repo / "index.db"); idx.rebuild(repo)
    assert len(idx.search_sources("billing", limit=3)) == 3

def test_upsert_source_overwrites_in_place(tmp_path):
    repo = tmp_path
    idx = fts.FtsIndex(repo / "index.db"); idx.rebuild(repo)
    _source(repo, "meeting-notes-q3.md", "Q3 sync", "original body about billing")
    idx.upsert_source(repo, "_sources/meeting-notes-q3.md")
    assert idx.search_sources("billing")[0]["title"] == "Q3 sync"
    _source(repo, "meeting-notes-q3.md", "Q3 sync", "revised body about invoicing")
    idx.upsert_source(repo, "_sources/meeting-notes-q3.md")
    assert idx.search_sources("invoicing")[0]["path"] == "_sources/meeting-notes-q3.md"
    assert idx.search_sources("billing") == []   # old content gone

def test_rebuild_returns_concept_count_only(tmp_path):
    repo = tmp_path
    _concept(repo, "runbooks", "r.md", "Runbook", "Curated", "curated body")
    _source(repo, "meeting-notes-q3.md", "Q3 sync", "source body")
    idx = fts.FtsIndex(repo / "index.db")
    assert idx.rebuild(repo) == 1   # 1 concept; the source is not counted
    assert idx.search_sources("source body")   # but it IS indexed + searchable
