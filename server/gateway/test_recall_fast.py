"""Deterministic fast-path recall — pure functions over a fixture bundle, no agent."""
from recall_fast import _tokens, fast_recall


def _fact(repo, name, title, body, typ="Fact", tags="[]", ts="2026-06-01T00:00:00Z"):
    d = repo / "curated"; d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(
        f"---\ntype: {typ}\ntitle: {title}\ndescription: {title}\n"
        f"tags: {tags}\ntimestamp: '{ts}'\n---\n{body}\n")


def test_tokens_drop_stopwords_and_shorts():
    assert _tokens("what database do we use for the api?") == ["database", "api"]


def test_strong_hit_returns_doc_verbatim(tmp_path):
    _fact(tmp_path, "database.md", "Primary database is PostgreSQL 16",
          "The team standardized on PostgreSQL 16 for all services.")
    text, strength = fast_recall(tmp_path, "what database do we use")
    assert strength == "strong"
    assert "PostgreSQL 16" in text and "standardized" in text


def test_unrelated_query_is_none(tmp_path):
    _fact(tmp_path, "database.md", "Primary database is PostgreSQL 16", "PostgreSQL 16.")
    text, strength = fast_recall(tmp_path, "kafka partition rebalancing strategy")
    assert strength == "none" and text is None


def test_body_only_match_is_weak(tmp_path):
    _fact(tmp_path, "deploy.md", "Deploy pipeline", "Rollbacks use the bluegreen switcher.")
    text, strength = fast_recall(tmp_path, "bluegreen rollbacks")
    assert strength == "weak"
    assert "Deploy pipeline" in text


def test_disputed_fact_is_flagged(tmp_path):
    _fact(tmp_path, "database.md", "Primary database is PostgreSQL 16", "PostgreSQL 16.")
    c = tmp_path / "contradictions"; c.mkdir()
    (c / "database.md").write_text(
        "---\ntype: Contradiction\nstatus: open\ntarget: database.md\n---\nMySQL claim\n")
    text, strength = fast_recall(tmp_path, "primary database postgresql")
    assert strength == "strong"
    assert "DISPUTED" in text


def test_old_fact_flagged_stale(tmp_path):
    _fact(tmp_path, "database.md", "Primary database is PostgreSQL 16",
          "PostgreSQL 16.", ts="2020-01-01T00:00:00Z")
    text, _ = fast_recall(tmp_path, "primary database postgresql")
    assert "may be stale" in text


def test_substring_of_word_does_not_match(tmp_path):
    _fact(tmp_path, "deploy.md", "Rapid deployment pipeline setup",
          "We deploy with rapid iteration cycles.")
    text, strength = fast_recall(tmp_path, "api")
    assert strength == "none" and text is None


def test_whole_word_still_matches(tmp_path):
    _fact(tmp_path, "gateway.md", "API gateway routing",
          "Kong handles the api gateway.")
    text, strength = fast_recall(tmp_path, "api gateway")
    assert strength == "strong"
