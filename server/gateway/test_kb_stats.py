"""KB inventory helpers."""
from datetime import datetime, timedelta, timezone

from kb_stats import fact_counts, kb_snapshot, secretary_behind, fact_age_days, stale_days, stale_facts


def _iso(days_ago):
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_fact_counts_excludes_index(tmp_path):
    cur = tmp_path / "curated"
    raw = tmp_path / "raw"
    cur.mkdir()
    raw.mkdir()
    (cur / "index.md").write_text("index\n")
    (cur / "fact.md").write_text("fact\n")
    (raw / "r.md").write_text("raw\n")
    assert fact_counts(tmp_path) == (1, 1)


def test_secretary_behind_heuristic():
    assert secretary_behind(1, 0) is False
    assert secretary_behind(1, 8) is True
    assert secretary_behind(0, 3) is True


def test_kb_snapshot_open_contradictions(tmp_path):
    contra = tmp_path / "contradictions"
    contra.mkdir()
    (contra / "dispute.md").write_text("open\n")
    resolved = contra / "resolved"
    resolved.mkdir()
    (resolved / "old.md").write_text("closed\n")
    snap = kb_snapshot(tmp_path)
    assert snap["open_contradictions"] == 1


def test_fact_age_days():
    assert fact_age_days({"timestamp": _iso(10)}) in (9, 10)
    assert fact_age_days({"timestamp": "not-a-date"}) is None
    assert fact_age_days({}) is None


def test_stale_facts_lists_only_old_curated(tmp_path):
    d = tmp_path / "curated"; d.mkdir(parents=True)
    (d / "old.md").write_text(f"---\ntype: Fact\ntitle: Old thing\ntimestamp: '{_iso(500)}'\n---\nbody\n")
    (d / "new.md").write_text(f"---\ntype: Fact\ntitle: New thing\ntimestamp: '{_iso(5)}'\n---\nbody\n")
    (d / "index.md").write_text("# index\n")
    out = stale_facts(tmp_path)
    assert [(n, t) for n, t, _a in out] == [("old.md", "Old thing")]
    assert kb_snapshot(tmp_path)["stale_facts"] == 1


def test_stale_days_env_override(monkeypatch):
    monkeypatch.setenv("KNOW_STALE_DAYS", "30")
    assert stale_days() == 30
    monkeypatch.setenv("KNOW_STALE_DAYS", "junk")
    assert stale_days() == 365


from kb_stats import topics_summary


def test_topics_summary_groups_by_type(tmp_path):
    d = tmp_path / "curated"; d.mkdir(parents=True)
    (d / "db.md").write_text("---\ntype: Decision\ntitle: Primary database is PostgreSQL 16\n"
                             "tags: [database]\ntimestamp: '2026-06-01T00:00:00Z'\n---\nx\n")
    (d / "kong.md").write_text("---\ntype: Architecture\ntitle: API gateway is Kong\n"
                               "tags: [infra]\ntimestamp: '2026-06-01T00:00:00Z'\n---\nx\n")
    out = topics_summary(tmp_path, name="acme")
    assert "acme" in out and "Decision (1)" in out and "Architecture (1)" in out
    assert "PostgreSQL 16" in out and "Kong" in out


def test_topics_summary_empty_brain(tmp_path):
    assert "empty" in topics_summary(tmp_path).lower()
