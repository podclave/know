"""Eval harness — deterministic scoring of the fast path on a fixture repo."""
from eval_recall import evaluate


def _fact(repo, name, title, body):
    d = repo / "curated"; d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(f"---\ntype: Fact\ntitle: {title}\ndescription: {title}\n"
                          f"timestamp: '2026-06-01T00:00:00Z'\n---\n{body}\n")


def test_evaluate_hits_and_honest_misses(tmp_path):
    _fact(tmp_path, "database.md", "Primary database is PostgreSQL 16",
          "The team standardized on PostgreSQL 16.")
    cases = [
        {"query": "what database do we use", "expect": ["PostgreSQL 16"]},
        {"query": "kafka partition rebalancing", "expect": []},
    ]
    r = evaluate(tmp_path, cases)
    assert r["total"] == 2 and r["ok"] == 2
    assert all(row["ok"] for row in r["rows"])


def test_evaluate_counts_a_miss(tmp_path):
    _fact(tmp_path, "database.md", "Primary database is PostgreSQL 16", "PostgreSQL 16.")
    r = evaluate(tmp_path, [{"query": "deploy rollback steps", "expect": ["bluegreen"]}])
    assert r["ok"] == 0 and r["rows"][0]["ok"] is False
