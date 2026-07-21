"""Secretary safety-invariant tests. The claude agent is replaced by a fake that
performs scripted file actions, so these verify the DETERMINISTIC guarantees —
never-rm, human-wins, optimistic concurrency, attribution — with no
model in the loop. Quality (does it organize well) is checked live, separately."""
import subprocess

import pytest

import config
import layout
import secretary
from store import GitStore, parse_md

HUMAN = ("Some Human", "human@example.com")


@pytest.fixture()
def repo(tmp_path):
    s = GitStore(tmp_path / "kb")
    s.ensure_layout()
    (s.repo / "CLAUDE.md").write_text("# methodology\n- model: test\n")
    # seed README.md/index.md via the same generator the pass uses, so an empty pass
    # regenerates identical content (stays a true noop)
    secretary.generate_index(s.repo)
    subprocess.run(["git", "-C", str(s.repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(s.repo), "-c", "user.name=seed",
                    "-c", "user.email=" + config.CAPTURE_IDENTITY[1],
                    "commit", "-q", "-m", "seed"], check=True)
    return s


def _raw_ids(s):
    return [parse_md(f.read_text())[0]["id"]
            for f in sorted((s.repo / layout.INBOX).glob("*.md"))]


def concepts(repo):
    """Curated concept files across the type-dirs (excludes reserved README/index/log)."""
    return layout.concept_files(repo)


def human_commit(repo, relpath, content, msg="human edit"):
    p = repo / relpath
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content)
    subprocess.run(["git", "-C", str(repo), "add", "--", relpath], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", f"user.name={HUMAN[0]}",
                    "-c", f"user.email={HUMAN[1]}", "commit", "-q", "-m", msg], check=True)


def log_authors(repo):
    return subprocess.run(["git", "-C", str(repo), "log", "--format=%ae"],
                          capture_output=True, text=True).stdout.split()


# --- happy path: promote + move + attribution --------------------------------
def test_promotes_raw_moves_to_superseded_commits_as_secretary(repo):
    repo.save("Gateway is Kong", "We use Kong on port 8000", attribution="alice")
    repo.save("DB is Postgres", "Postgres 16", attribution="bob")
    ids = _raw_ids(repo)

    def fake_agent(r, model, prompt, timeout):
        (r / "architecture").mkdir(exist_ok=True)
        (r / "architecture" / "infra.md").write_text(
            "---\ntype: Architecture\ntitle: Infra\ndescription: core infra\n---\n"
            "Gateway: Kong:8000. DB: Postgres 16.\n")
        return {"incorporated_raw_ids": ids, "contradictions_queued": 0, "summary": "folded infra"}

    res = secretary.run_pass(repo.repo, model="test", agent=fake_agent)
    assert res["status"] == "committed"
    assert (repo.repo / "architecture" / "infra.md").exists()
    # inbox facts moved to _superseded/, none deleted
    assert len(list((repo.repo / "_superseded").glob("*.md"))) == 2
    assert not list((repo.repo / layout.INBOX).glob("*.md"))
    assert log_authors(repo.repo)[0] == config.SECRETARY_IDENTITY[1]
    # OKF: maps regenerated and list the concept
    assert "Infra" in (repo.repo / "index.md").read_text()
    assert "Infra" in (repo.repo / "README.md").read_text()


# --- never rm: agent deleting a raw file is reverted --------------------------
def test_never_rm_agent_deletion_of_raw_is_reverted(repo):
    repo.save("Fact one", "body one", attribution="alice")
    [fid] = _raw_ids(repo)
    raw_file = next((repo.repo / layout.INBOX).glob("*.md"))

    def fake_agent(r, model, prompt, timeout):
        raw_file.unlink()  # forbidden: delete an inbox fact
        (r / "reference" / "x.md").write_text("# x\nbody one\n")
        return {"incorporated_raw_ids": [], "summary": "tried to delete inbox fact"}

    res = secretary.run_pass(repo.repo, model="test", agent=fake_agent)
    # the inbox fact must still exist (restored), nothing rm'd
    assert raw_file.exists()
    assert "body one" in raw_file.read_text()
    assert res["status"] == "committed"  # the reference/x.md write is allowed


# --- human wins: protected file edits are reverted ---------------------------
def test_human_edited_curated_file_survives_pass(repo):
    repo.save("raw fact", "raw body", attribution="alice")
    ids = _raw_ids(repo)
    # a human authors a curated concept in its type-dir
    human_commit(repo.repo, "decisions/owned.md", "# Owned by human\nThe authoritative value is 42.\n")

    def fake_agent(r, model, prompt, timeout):
        # agent tries to clobber the human's curated fact AND make a legit change
        (r / "decisions" / "owned.md").write_text("# Clobbered\nThe value is 9999.\n")
        (r / "reference" / "new.md").write_text("# New\nraw body\n")
        return {"incorporated_raw_ids": ids, "summary": "tried to clobber"}

    res = secretary.run_pass(repo.repo, model="test", agent=fake_agent)
    # human content intact, clobber reverted
    assert "authoritative value is 42" in (repo.repo / "decisions" / "owned.md").read_text()
    assert "9999" not in (repo.repo / "decisions" / "owned.md").read_text()
    # the legit new file still went in
    assert (repo.repo / "reference" / "new.md").exists()
    assert res["status"] == "committed"


# --- no blast-radius cap: a large pass COMMITS instead of wedging ------------
def test_large_pass_commits_no_blast_cap(repo):
    # There is intentionally no blast cap: a too-large pass must not bail (which would
    # permanently wedge a big backlog), it commits. A pass is bounded by the agent's
    # turn/budget, and every commit is revertable.
    repo.save("seed", "body", attribution="a")

    def fake_agent(r, model, prompt, timeout):
        for i in range(30):  # well past the old cap of 25
            (r / "reference" / f"f{i}.md").write_text(
                f"---\ntype: Fact\ntitle: Fact number {i}\n---\nFact body {i}.\n")
        return {"incorporated_raw_ids": [], "summary": "large pass"}

    res = secretary.run_pass(repo.repo, model="test", agent=fake_agent)
    assert res["status"] == "committed"        # was "bailed" before the cap removal
    assert len(concepts(repo.repo)) == 30      # all changes landed, none discarded


def _sec_commit(repo, msg="secretary: prior"):
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=sec",
                    "-c", "user.email=" + config.SECRETARY_IDENTITY[1],
                    "commit", "-q", "-m", msg], check=True)


# --- contradiction queue: a conflict becomes a structured open record --------
def test_contradiction_filed_as_structured_record_not_overwriting(repo):
    human_commit(repo.repo, "decisions/database.md",
                 "---\ntype: Decision\ntitle: Database\n---\nWe use PostgreSQL 16.\n")
    repo.save("Database is MySQL now", "The DB was migrated to MySQL 8", attribution="alice")
    [rid] = _raw_ids(repo)

    def fake_agent(r, model, prompt, timeout):
        (r / "_contradictions").mkdir(exist_ok=True)
        (r / "_contradictions" / "database.md").write_text(
            "---\ntype: Contradiction\nstatus: open\ntarget: decisions/database.md\n---\n"
            "Curated: PostgreSQL 16. Conflicting (alice): MySQL 8 migration.\n")
        return {"queued_raw_ids": [rid], "contradictions_queued": 1, "summary": "queued db conflict"}

    res = secretary.run_pass(repo.repo, model="test", agent=fake_agent)
    assert res["status"] == "committed"
    assert "PostgreSQL 16" in (repo.repo / "decisions" / "database.md").read_text()  # human untouched
    assert (repo.repo / "_contradictions" / "database.md").exists()
    assert res["contradictions"]["open"] == 1
    # the conflicting inbox fact left the backlog (now captured in the record)
    assert not list((repo.repo / layout.INBOX).glob("*.md"))


# --- dequeue: a human edit to the disputed concept closes a PRE-EXISTING record ----
def test_human_edit_closes_open_contradiction(repo):
    # pre-existing curated fact + an open contradiction targeting it (a prior pass)
    (repo.repo / "decisions" / "database.md").write_text(
        "---\ntype: Decision\ntitle: Database\n---\nPostgreSQL 16.\n")
    (repo.repo / "_contradictions" / "database.md").write_text(
        "---\ntype: Contradiction\nstatus: open\ntarget: decisions/database.md\n---\nPostgres vs MySQL.\n")
    _sec_commit(repo.repo, "secretary: prior pass with an open contradiction")
    # the human now edits the disputed concept (resolving it their way)
    human_commit(repo.repo, "decisions/database.md",
                 "---\ntype: Decision\ntitle: Database\n---\nPostgreSQL 16 — confirmed, no MySQL migration.\n")

    def fake_agent(r, model, prompt, timeout):
        return {"summary": "nothing new in inbox"}

    res = secretary.run_pass(repo.repo, model="test", agent=fake_agent)
    assert res["status"] == "committed"
    assert res["contradictions"]["resolved"] == 1 and res["contradictions"]["open"] == 0
    assert not (repo.repo / "_contradictions" / "database.md").exists()       # moved out of open
    moved = repo.repo / "_contradictions" / "resolved" / "database.md"
    assert moved.exists() and "resolved" in moved.read_text()


# --- optimistic concurrency: a human commit mid-pass defers ------------------
def test_concurrent_human_commit_defers(repo):
    repo.save("f", "b", attribution="a")
    ids = _raw_ids(repo)

    def fake_agent(r, model, prompt, timeout):
        (r / "reference" / "c.md").write_text("# c\nb\n")
        # simulate a human committing WHILE the agent worked (advances HEAD past R)
        human_commit(r, "reference/human.md", "# human landed mid-pass\n")
        return {"incorporated_raw_ids": ids, "summary": "should be deferred"}

    res = secretary.run_pass(repo.repo, model="test", agent=fake_agent)
    assert res["status"] == "deferred" and res["reason"] == "concurrent_human_edit"
    # the secretary's own change was rolled back; the human commit stands
    assert not (repo.repo / "reference" / "c.md").exists()
    assert (repo.repo / "reference" / "human.md").exists()
    assert log_authors(repo.repo)[0] == HUMAN[1]


# --- lying manifest: claims incorporation but wrote nothing -> no raw move ---
def test_claimed_incorporation_without_curated_write_does_not_move_raw(repo):
    repo.save("f", "important body", attribution="alice")
    ids = _raw_ids(repo)

    def fake_agent(r, model, prompt, timeout):
        # reports incorporation but writes NOTHING to a type-dir (a lie / empty pass)
        return {"incorporated_raw_ids": ids, "summary": "claims but does nothing"}

    res = secretary.run_pass(repo.repo, model="test", agent=fake_agent)
    # the inbox fact must NOT have vanished into _superseded (nothing was actually curated)
    assert list((repo.repo / layout.INBOX).glob("*.md")), "inbox fact was moved without being curated"
    assert not list((repo.repo / "_superseded").glob("*.md"))
    assert res["status"] == "noop"


# --- mid-pass save: a fact captured WHILE the agent runs is still moved ------
def test_fact_captured_during_pass_is_incorporated_and_moved(repo):
    # no raw at pass start; the "agent" simulates a save landing mid-pass (a capture
    # commit) and curates it. Python must resolve the move against the CURRENT raw/,
    # so the fresh fact leaves raw/ instead of duplicating into raw/ + curated/.
    def fake_agent(r, model, prompt, timeout):
        saved = repo.save("Midpass discovery service", "arrived during the pass", attribution="alice")
        (r / "reference" / "midpass.md").write_text(
            "---\ntype: Fact\ntitle: Midpass discovery service\n---\narrived during the pass\n")
        return {"incorporated_raw_ids": [saved["id"]], "summary": "curated a mid-pass fact"}

    res = secretary.run_pass(repo.repo, model="test", agent=fake_agent)
    assert res["status"] == "committed"
    assert not list((repo.repo / layout.INBOX).glob("*.md")), "mid-pass fact left duplicated in _inbox/"
    assert len(list((repo.repo / "_superseded").glob("*.md"))) == 1
    assert (repo.repo / "reference" / "midpass.md").exists()


# --- self-heal: an already-curated raw fact is moved out even with no new write ----
def test_already_curated_raw_fact_is_moved_out(repo):
    saved = repo.save("Kong gateway service", "Kong on port 8000", attribution="a")
    # a prior pass already produced the curated concept (commit it as the secretary)
    (repo.repo / "architecture" / "kong-gateway.md").write_text(
        "---\ntype: Architecture\ntitle: Kong gateway service\n---\nKong runs on port 8000.\n")
    subprocess.run(["git", "-C", str(repo.repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo.repo), "-c", "user.name=sec",
                    "-c", "user.email=" + config.SECRETARY_IDENTITY[1],
                    "commit", "-q", "-m", "secretary: prior"], check=True)

    def fake_agent(r, model, prompt, timeout):
        # fact is ALREADY curated -> agent makes NO curated change, just reports it
        return {"incorporated_raw_ids": [saved["id"]], "summary": "already curated"}

    res = secretary.run_pass(repo.repo, model="test", agent=fake_agent)
    assert res["status"] == "committed"
    assert not list((repo.repo / layout.INBOX).glob("*.md")), "already-curated fact stayed duplicated in _inbox/"
    assert len(list((repo.repo / "_superseded").glob("*.md"))) == 1


# --- agent failure is clean -------------------------------------------------
def test_agent_error_is_clean_noop(repo):
    repo.save("f", "b", attribution="a")

    def fake_agent(r, model, prompt, timeout):
        return {"_error": "boom"}

    res = secretary.run_pass(repo.repo, model="test", agent=fake_agent)
    assert res["status"] == "error"
    assert list((repo.repo / layout.INBOX).glob("*.md"))  # inbox untouched


# --- OKF conformance: type is guaranteed even if the agent omits it ----------
def test_missing_type_is_backfilled_for_conformance(repo):
    repo.save("f", "b", attribution="a")
    ids = _raw_ids(repo)

    def fake_agent(r, model, prompt, timeout):
        # agent omits the REQUIRED type field
        (r / "reference" / "thing.md").write_text(
            "---\ntitle: A thing\ndescription: x\n---\nbody\n")
        return {"incorporated_raw_ids": ids, "summary": "no type"}

    res = secretary.run_pass(repo.repo, model="test", agent=fake_agent)
    assert res["status"] == "committed"
    meta, _ = parse_md((repo.repo / "reference" / "thing.md").read_text())
    assert meta.get("type")  # backfilled -> bundle conforms
    assert res["okf"]["type_backfilled"] == 1


# --- OKF maps generated, grouped by type-dir ---------------------------------
def test_index_generated_grouped_by_type(repo):
    repo.save("a", "x", attribution="u")
    repo.save("b", "y", attribution="u")
    ids = _raw_ids(repo)

    def fake_agent(r, model, prompt, timeout):
        (r / "architecture" / "gw.md").write_text(
            "---\ntype: Architecture\ntitle: Gateway\ndescription: the gw\n---\nKong\n")
        (r / "decisions" / "db-choice.md").write_text(
            "---\ntype: Decision\ntitle: DB choice\ndescription: postgres\n---\nPostgres\n")
        return {"incorporated_raw_ids": ids, "summary": "two concepts"}

    secretary.run_pass(repo.repo, model="test", agent=fake_agent)
    idx = (repo.repo / "index.md").read_text()
    assert 'okf_version: "0.1"' in idx
    assert "generated by know secretary" in idx
    assert "## architecture" in idx and "## decisions" in idx
    # file-relative links into the type-dirs
    assert "[Gateway](architecture/gw.md)" in idx and "[DB choice](decisions/db-choice.md)" in idx
    # README carries the identical map
    assert (repo.repo / "README.md").read_text() == idx


# --- OKF cross-links: valid links pass, broken links are reported ------------
def test_cross_links_validated(repo):
    repo.save("a", "x", attribution="u")
    ids = _raw_ids(repo)

    def fake_agent(r, model, prompt, timeout):
        # gw links to db (valid sibling in the same type-dir) and to a nonexistent
        # concept + an absolute link
        (r / "architecture" / "gw.md").write_text(
            "---\ntype: Architecture\ntitle: Gateway\n---\n"
            "Fronts the [database](db.md). Also see [ghost](ghost.md) and "
            "[bad](/abs.md).\n")
        (r / "architecture" / "db.md").write_text(
            "---\ntype: Architecture\ntitle: DB\n---\nPostgres.\n")
        return {"incorporated_raw_ids": ids, "summary": "linked"}

    res = secretary.run_pass(repo.repo, model="test", agent=fake_agent)
    assert res["status"] == "committed"
    # one valid link (db.md), two broken (ghost.md missing, /abs.md absolute)
    assert res["okf"]["links"] == 3
    assert res["okf"]["broken_links"] == 2
    assert any("ghost.md" in b for b in res["broken_links"])
    assert any("/abs.md" in b for b in res["broken_links"])


# --- OKF maps: README.md + index.md are the two bundle-root maps -------------
def test_generate_maps_writes_readme_and_index(tmp_path):
    import secretary, store
    s = store.GitStore(tmp_path); s.ensure_layout()
    (tmp_path / "decisions" / "d.md").write_text(store.render_md(
        {"type": "Decision", "title": "Use systemd timers"}, "body"))
    secretary.generate_index(tmp_path)
    readme = (tmp_path / "README.md").read_text()
    index = (tmp_path / "index.md").read_text()
    assert "Use systemd timers" in readme and "Use systemd timers" in index
    assert "decisions/d.md" in readme  # file-relative link into the type-dir


def test_readme_index_not_treated_as_concepts(tmp_path):
    secretary_files = layout.concept_files(tmp_path)
    assert all(p.name not in {"README.md", "index.md"} for p in secretary_files)


# --- placement + whitelist: a type-dir write is kept, an _inbox write reverted ----
def test_type_dir_write_kept_inbox_write_reverted(repo):
    repo.save("f", "important body", attribution="a")
    ids = _raw_ids(repo)

    def fake_agent(r, model, prompt, timeout):
        # a legitimate concept placed into its type-dir (allowed)
        (r / "decisions" / "keep.md").write_text(
            "---\ntype: Decision\ntitle: Keep me\n---\nA real decision.\n")
        # forbidden: writing into the append-only _inbox is reverted by the whitelist
        (r / layout.INBOX / "sneak.md").write_text(
            "---\ntype: Fact\ntitle: Sneak\n---\nshould be reverted\n")
        return {"incorporated_raw_ids": ids, "summary": "placed a decision"}

    res = secretary.run_pass(repo.repo, model="test", agent=fake_agent)
    assert res["status"] == "committed"
    assert (repo.repo / "decisions" / "keep.md").exists()          # type-dir write kept
    assert not (repo.repo / layout.INBOX / "sneak.md").exists()    # _inbox write reverted


# --- AgentResult -> manifest mapping (no SDK call; pure) ---------------------
from agent import AgentResult  # noqa: E402


def test_result_to_manifest_uses_structured_output_and_cost():
    res = AgentResult(structured={"incorporated_raw_ids": ["a", "b"],
                                  "contradictions_queued": 1, "summary": "did it"},
                      cost_usd=0.012, tokens={"in": 100, "out": 20})
    m = secretary._result_to_manifest(res)
    assert m["incorporated_raw_ids"] == ["a", "b"] and m["summary"] == "did it"
    assert m["_cost_usd"] == 0.012 and m["_tokens"] == {"in": 100, "out": 20}


def test_result_to_manifest_is_error():
    m = secretary._result_to_manifest(AgentResult(is_error=True, error="error_max_turns"))
    assert "_error" in m and "error_max_turns" in m["_error"]


def test_result_to_manifest_salvages_from_text_when_no_structured():
    res = AgentResult(text='here {"incorporated_raw_ids": ["x"], "summary": "s"}',
                      cost_usd=0.001)
    m = secretary._result_to_manifest(res)
    assert m["incorporated_raw_ids"] == ["x"] and m["summary"] == "s"


def test_result_to_manifest_no_structured_no_salvage_is_empty_with_cost():
    m = secretary._result_to_manifest(AgentResult(text="just prose, no json", cost_usd=0.002))
    assert m.get("incorporated_raw_ids") is None and m["_cost_usd"] == 0.002


# --- conversational resolution: keep / replace, attribution, human-wins ------
def _open_contradiction(repo, curated_body="PostgreSQL 16.", sources="[dave]"):
    """Seed a curated fact + an open contradiction targeting it, committed as a prior
    (bot) pass — the starting state a `resolve` call acts on."""
    (repo.repo / "decisions" / "database.md").write_text(
        f"---\ntype: Decision\ntitle: Database\n---\n{curated_body}\n")
    (repo.repo / "_contradictions" / "database.md").write_text(
        "---\ntype: Contradiction\nstatus: open\ntarget: decisions/database.md\n"
        f"sources: {sources}\n---\nPostgres vs MySQL dispute.\n")
    _sec_commit(repo.repo, "secretary: prior pass with an open contradiction")


def test_resolve_keep_archives_record_and_leaves_curated(repo):
    _open_contradiction(repo)
    res = secretary.resolve_contradiction(repo.repo, "database.md", "keep",
                                          actor="pat", note="migration was cancelled")
    assert res["status"] == "resolved" and res["decision"] == "keep"
    assert res["curated_updated"] is False
    assert "PostgreSQL 16" in (repo.repo / "decisions" / "database.md").read_text()
    assert not (repo.repo / "_contradictions" / "database.md").exists()  # out of open
    moved = repo.repo / "_contradictions" / "resolved" / "database.md"
    assert moved.exists()
    meta, _ = parse_md(moved.read_text())
    assert meta["status"] == "resolved" and meta["resolved_by"] == "pat"
    assert meta["decision"] == "keep" and meta["resolution_note"] == "migration was cancelled"
    # committed under a NON-bot (human) identity so it rides human-wins
    assert log_authors(repo.repo)[0] not in config.BOT_EMAILS


def test_resolve_replace_updates_curated_preserving_frontmatter(repo):
    _open_contradiction(repo)
    res = secretary.resolve_contradiction(
        repo.repo, "database", "replace",
        text="Primary DB is MySQL 8 (migrated, DBA-approved).", actor="dave")
    assert res["status"] == "resolved" and res["curated_updated"] is True
    cur = (repo.repo / "decisions" / "database.md").read_text()
    assert "MySQL 8" in cur and "PostgreSQL 16" not in cur
    meta, _ = parse_md(cur)
    assert meta["type"] == "Decision" and meta["title"] == "Database"  # OKF fm preserved
    assert "[Database](decisions/database.md)" in (repo.repo / "index.md").read_text()
    assert (repo.repo / "_contradictions" / "resolved" / "database.md").exists()
    assert log_authors(repo.repo)[0] not in config.BOT_EMAILS


def test_resolved_replace_survives_a_later_pass(repo):
    """The resolution must STICK: a later pass's agent cannot re-clobber it, because
    the resolve commit is a human edit -> the concept is protected (human-wins)."""
    _open_contradiction(repo)
    secretary.resolve_contradiction(repo.repo, "database.md", "replace",
                                    text="MySQL 8 is the primary database.", actor="dave")

    def fake_agent(r, model, prompt, timeout):
        (r / "decisions" / "database.md").write_text(
            "---\ntype: Decision\ntitle: Database\n---\nPostgreSQL 16 again.\n")
        return {"summary": "tried to revert the resolved fact"}

    secretary.run_pass(repo.repo, model="test", agent=fake_agent)
    cur = (repo.repo / "decisions" / "database.md").read_text()
    assert "MySQL 8" in cur and "PostgreSQL 16 again" not in cur


def test_resolve_is_mutually_exclusive_with_a_pass(repo):
    import fcntl
    _open_contradiction(repo)
    lock = open(repo.repo / ".git" / "secretary.lock", "w")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        res = secretary.resolve_contradiction(repo.repo, "database.md", "keep", actor="x")
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()
    assert res["status"] == "busy"
    assert (repo.repo / "_contradictions" / "database.md").exists()  # untouched


def test_resolve_unknown_id_raises(repo):
    with pytest.raises(ValueError):
        secretary.resolve_contradiction(repo.repo, "nonexistent.md", "keep", actor="x")


def test_resolve_rejects_bad_decision_and_replace_without_text(repo):
    with pytest.raises(ValueError):
        secretary.resolve_contradiction(repo.repo, "database.md", "delete", actor="a")
    with pytest.raises(ValueError):
        secretary.resolve_contradiction(repo.repo, "database.md", "replace", actor="a")


def test_contradiction_records_lists_only_open(repo):
    _open_contradiction(repo)
    (repo.repo / "_contradictions" / "resolved").mkdir(parents=True, exist_ok=True)
    (repo.repo / "_contradictions" / "resolved" / "old.md").write_text(
        "---\ntype: Contradiction\nstatus: resolved\ntarget: old.md\n---\nclosed.\n")
    recs = secretary.contradiction_records(repo.repo)
    assert len(recs) == 1
    assert recs[0]["id"] == "database.md" and recs[0]["target"] == "decisions/database.md"
    assert recs[0]["sources"] == ["dave"] and "MySQL" in recs[0]["body"]


def test_run_pass_threads_cost_into_result_and_note(repo):
    repo.save("f", "b", attribution="a")
    ids = _raw_ids(repo)

    def fake_agent(r, model, prompt, timeout):
        (r / "reference" / "x.md").write_text("---\ntype: Fact\ntitle: X\n---\nbody\n")
        return {"incorporated_raw_ids": ids, "summary": "with cost",
                "_cost_usd": 0.0042, "_tokens": {"in": 50, "out": 10}}

    res = secretary.run_pass(repo.repo, model="test", agent=fake_agent)
    assert res["status"] == "committed" and res["cost_usd"] == 0.0042
    body = subprocess.run(["git", "-C", str(repo.repo), "log", "-1", "--format=%b"],
                          capture_output=True, text=True).stdout
    assert "pass_usd=0.0042" in body
