"""Recall observables — deterministic §5.5 behavior with a faked agent (no network)."""
import asyncio
import json

import pytest

from agent import AgentResult
import recall as recall_mod


@pytest.fixture()
def repo(tmp_path):
    r = tmp_path / "kb"
    for sub in ("raw", "curated", "_superseded", "contradictions"):
        (r / sub).mkdir(parents=True)
    return r


@pytest.fixture(autouse=True)
def _isolated_state(monkeypatch, tmp_path):
    monkeypatch.setattr(recall_mod.config, "STATE_DIR", tmp_path / "know-state")


def _patch_collect(monkeypatch, result: AgentResult):
    async def fake_collect(*_a, **_kw):
        return result
    monkeypatch.setattr(recall_mod, "collect", fake_collect)


def test_empty_brain_is_honest_not_a_failed_lookup(repo, monkeypatch):
    _patch_collect(monkeypatch, AgentResult())
    out = asyncio.run(recall_mod.recall("anything", repo=repo))
    assert "empty brain" in out.lower()
    assert "not a failed lookup" in out.lower()


def test_auth_failure_raises_loud_message(repo, monkeypatch):
    (repo / "curated" / "fact.md").write_text("---\ntype: Fact\ntitle: X\n---\nbody\n")
    err = AgentResult(is_error=True, error="401 Unauthorized: invalid x-api-key")
    _patch_collect(monkeypatch, err)
    with pytest.raises(RuntimeError, match="brain auth invalid"):
        asyncio.run(recall_mod.recall("x", repo=repo))


def test_generic_agent_failure_is_distinct_from_auth(repo, monkeypatch):
    (repo / "curated" / "fact.md").write_text("---\ntype: Fact\ntitle: X\n---\nbody\n")
    err = AgentResult(is_error=True, error="something else went wrong")
    _patch_collect(monkeypatch, err)
    with pytest.raises(RuntimeError, match="recall agent failed"):
        asyncio.run(recall_mod.recall("x", repo=repo))


def test_secretary_behind_signal_appended(repo, monkeypatch):
    (repo / "curated" / "one.md").write_text("---\ntype: Fact\ntitle: One\n---\n1\n")
    for i in range(8):
        (repo / "raw" / f"r{i}.md").write_text(f"---\ntype: Fact\ntitle: R{i}\n---\nraw\n")
    _patch_collect(monkeypatch, AgentResult(text="found one fact"))
    out = asyncio.run(recall_mod.recall("kong", repo=repo))
    assert "recall signal" in out
    assert "secretary may be behind" in out


def test_no_signal_when_backlog_is_small(repo, monkeypatch):
    (repo / "curated" / "a.md").write_text("---\ntype: Fact\ntitle: A\n---\na\n")
    (repo / "curated" / "b.md").write_text("---\ntype: Fact\ntitle: B\n---\nb\n")
    (repo / "raw" / "r.md").write_text("---\ntype: Fact\ntitle: R\n---\nr\n")
    _patch_collect(monkeypatch, AgentResult(text="found facts"))
    out = asyncio.run(recall_mod.recall("a", repo=repo))
    assert "recall signal" not in out


def test_agent_empty_text_gets_plain_no_facts_fallback(repo, monkeypatch):
    (repo / "curated" / "fact.md").write_text("---\ntype: Fact\ntitle: X\n---\nbody\n")
    _patch_collect(monkeypatch, AgentResult(text=""))
    out = asyncio.run(recall_mod.recall("missing", repo=repo))
    assert "No relevant facts found" in out


def _fact(repo, name, title, body):
    (repo / "curated" / name).write_text(
        f"---\ntype: Fact\ntitle: {title}\ndescription: {title}\n"
        f"timestamp: '2026-06-01T00:00:00Z'\n---\n{body}\n")


def test_strong_fast_path_skips_the_agent(repo, monkeypatch):
    _fact(repo, "database.md", "Primary database is PostgreSQL 16",
          "The team standardized on PostgreSQL 16.")
    async def explode(*_a, **_kw):
        raise AssertionError("agent must not run on a strong fast-path hit")
    monkeypatch.setattr(recall_mod, "collect", explode)
    out = asyncio.run(recall_mod.recall("what database do we use", repo=repo))
    assert "PostgreSQL 16" in out


def test_weak_hits_ride_along_as_agent_hints(repo, monkeypatch):
    _fact(repo, "deploy.md", "Deploy pipeline", "Rollbacks use the bluegreen switcher.")
    seen = {}
    async def fake_collect(prompt, **kw):
        seen["prompt"] = prompt
        return AgentResult(text="agent answer")
    monkeypatch.setattr(recall_mod, "collect", fake_collect)
    out = asyncio.run(recall_mod.recall("bluegreen rollbacks", repo=repo))
    assert out.startswith("agent answer")
    assert "pre-scan candidates" in seen["prompt"]


def test_recall_writes_telemetry(repo, monkeypatch):
    _fact(repo, "database.md", "Primary database is PostgreSQL 16", "PostgreSQL 16.")
    async def explode(*_a, **_kw):
        raise AssertionError("no agent")
    monkeypatch.setattr(recall_mod, "collect", explode)
    asyncio.run(recall_mod.recall("primary database postgresql", repo=repo))
    state = recall_mod.config.STATE_DIR
    log = (state / "recall-log.jsonl").read_text().strip().splitlines()
    row = json.loads(log[-1])
    assert row["path"] == "fast" and row["strength"] == "strong"


def test_agent_recall_daily_cap(repo, monkeypatch):
    monkeypatch.setenv("KNOW_RECALL_DAILY_CAP", "1")
    (repo / "curated" / "fact.md").write_text("---\ntype: Fact\ntitle: X\n---\nbody\n")
    _patch_collect(monkeypatch, AgentResult(text="answer"))
    asyncio.run(recall_mod.recall("zzz unmatched query", repo=repo))       # 1st: ok
    with pytest.raises(RuntimeError, match="budget exhausted"):
        asyncio.run(recall_mod.recall("zzz unmatched query", repo=repo))   # 2nd: capped


def test_daily_cap_zero_disables_the_cap(repo, monkeypatch):
    monkeypatch.setenv("KNOW_RECALL_DAILY_CAP", "0")
    (repo / "curated" / "fact.md").write_text("---\ntype: Fact\ntitle: X\n---\nbody\n")
    _patch_collect(monkeypatch, AgentResult(text="answer"))
    for _ in range(5):  # would trip a cap of 1 several times over; must all succeed
        out = asyncio.run(recall_mod.recall("zzz unmatched query", repo=repo))
        assert out == "answer"


def test_stale_spend_date_resets_count_instead_of_carrying_over(repo, monkeypatch):
    """The spend file's date is yesterday (or any non-today date) with a count already
    at/over today's cap — `_agent_recalls_today` must treat that as 0 for today, not
    carry the stale count forward and wrongly trip the cap."""
    monkeypatch.setenv("KNOW_RECALL_DAILY_CAP", "1")
    (repo / "curated" / "fact.md").write_text("---\ntype: Fact\ntitle: X\n---\nbody\n")
    _patch_collect(monkeypatch, AgentResult(text="answer"))
    state = recall_mod.config.STATE_DIR
    state.mkdir(parents=True, exist_ok=True)
    (state / "recall-spend.json").write_text('{"date": "2020-01-01", "count": 999}')
    out = asyncio.run(recall_mod.recall("zzz unmatched query", repo=repo))
    assert out == "answer"
