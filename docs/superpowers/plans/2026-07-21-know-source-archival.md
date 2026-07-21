# know: source-doc archival + meeting ingestion — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a team archive raw source documents (meeting transcripts, PRDs, ADRs) in the brain as first-class, provenance-linkable, searchable-as-fallback artifacts, so "file this meeting" reliably archives the transcript and captures the facts extracted from it.

**Architecture:** A new `_sources/` archive directory (an internal `_`-dir, invisible to concept discovery) holds source docs. A new `know file` verb goes through the daemon (the repo's serialized, identity-aware git writer) to do the mechanical archive+commit+index; the agent does the smart reading/extraction and links each extracted fact back with the existing `save --source`. A second FTS table (`sources`) is searched independently of concepts and rendered below-the-fold in `know search`.

**Tech Stack:** Python 3.12 stdlib + `pyyaml` (gateway); stdlib-only single-file zipapp (CLI); SQLite FTS5; bash (installer); pytest.

**Spec:** `docs/superpowers/specs/2026-07-21-know-source-archival-design.md`

**Working directory:** all paths below are relative to the repo root of the `know-source-archival` worktree. Tests run from `server/gateway/` (gateway) or `server/cli/` (CLI) — those dirs are the import roots, matching the existing suites.

## Global Constraints

- **Privacy.** Every shipped artifact (code, tests, `SKILL.md`, `kb-template/CLAUDE.md`, frontmatter/examples) uses only neutral invented names: people `alice`/`dana`, topic "Q3 billing sync", provider placeholder `notes`. No client/project/personal names, no real vendor names, no real meeting content. "Podclave" is allowed.
- **Delivery.** ONE PR, segmented by commits, no followups — anything found mid-flight folds in as a commit.
- **No new dependencies.** Gateway stays on `pyyaml`; CLI stays stdlib-only, single-file, socket-client-only (never writes files itself).
- **Back-compat.** `FtsIndex.search()` keeps its signature and return shape; `FtsIndex.rebuild()` keeps returning the concept-scope count; `handlers.search()` keeps `hits` for concepts (adds `source_hits`). Existing gateway/CLI/installer suites stay green.
- **Reuse, don't fork.** Source docs render via existing `store.render_md`, commit via existing `store.commit`/`push_mirror`, index via the existing `FtsIndex` — no parallel machinery.
- **Commit identity for test/plan commits:** use `git -c user.name="Joe Noon" -c user.email="joenoon@gmail.com"` (never a repo-local pinned identity — the KB repo must stay identity-clean; this is a source repo so it's fine, but stay consistent).

---

## File Structure

**Modified (gateway, `server/gateway/`):**
- `layout.py` — add `SOURCES` constant + `source_files()` helper.
- `store.py` — add `GitStore.file_source()`; add `layout.SOURCES` to `ensure_layout`'s dir list.
- `fts.py` — add `sources` FTS table, `_source_row()`, `upsert_source()`, `search_sources()`; extend `rebuild()` to populate sources.
- `handlers.py` — add `Handlers.file()`; add `source_hits` to `search()`.
- `daemon.py` — add `"file"` to `_VERBS`.

**Modified (CLI, `server/cli/`):**
- `know_cli.py` — add `file` subparser; rewrite `_render_search` to show the sources appendix.

**Modified (installer, `server/`):**
- `test-install-know.sh` — assert `_sources/` is seeded.
- `install-know.sh` — ensure `_sources/` is in the seeded layout (only if it enumerates dirs independently of `ensure_layout`).

**Modified (docs):**
- `server/skill/SKILL.md` — broaden the trigger; add "File a source" section + recall note.
- `server/kb-template/CLAUDE.md` — replace the "keep source docs out" convention (line ~145) with the archival pattern.

**Test files (all pre-exist; append to them):** `test_layout.py`, `test_store.py`, `test_fts.py`, `test_daemon.py` (gateway), `test_know_cli.py` (CLI).

---

## Task 1: `_sources/` layout — constant, discovery helper, seeding

**Files:**
- Modify: `server/gateway/layout.py`
- Modify: `server/gateway/store.py` (`ensure_layout` dir list)
- Test: `server/gateway/test_layout.py`, `server/gateway/test_store.py`

**Interfaces:**
- Produces: `layout.SOURCES == "_sources"`; `layout.source_files(repo: Path) -> list[Path]` (sorted `_sources/*.md`, `[]` if absent); `_sources/` created by `GitStore.ensure_layout()`.

- [ ] **Step 1: Write failing tests in `server/gateway/test_layout.py`** (append):

```python
def test_source_files_finds_sources(tmp_path):
    (tmp_path / "_sources").mkdir()
    (tmp_path / "_sources" / "meeting-notes-x.md").write_text("---\ntype: Source\n---\nbody")
    (tmp_path / "decisions").mkdir()
    (tmp_path / "decisions" / "d.md").write_text("---\ntype: Decision\n---\nbody")
    assert [p.name for p in layout.source_files(tmp_path)] == ["meeting-notes-x.md"]

def test_sources_are_not_concepts(tmp_path):
    p = tmp_path / "_sources" / "meeting-notes-x.md"
    p.parent.mkdir(); p.write_text("x")
    assert layout.is_concept(p, tmp_path) is False

def test_source_files_absent_dir_is_empty(tmp_path):
    assert layout.source_files(tmp_path) == []
```

- [ ] **Step 2: Write failing test in `server/gateway/test_store.py`** (append):

```python
def test_ensure_layout_creates_sources_dir(tmp_path):
    store.GitStore(tmp_path).ensure_layout()
    assert (tmp_path / "_sources").is_dir()
```

- [ ] **Step 3: Run tests, verify they fail**

Run: `cd server/gateway && python -m pytest test_layout.py -k "source" test_store.py -k "sources_dir" -v`
Expected: FAIL (`AttributeError: module 'layout' has no attribute 'source_files'` / missing dir).

- [ ] **Step 4: Implement in `server/gateway/layout.py`** — add the constant next to the other underscore-dir constants (after `CONTRA_RESOLVED`):

```python
SOURCES = "_sources"
```

and add the helper after `concept_files`:

```python
def source_files(repo: Path) -> list[Path]:
    """Archived raw source docs (meeting transcripts, PRDs). An internal `_`-dir, so
    these are NOT concepts — they never get curated, only indexed as a search fallback."""
    d = repo / SOURCES
    return sorted(d.glob("*.md")) if d.is_dir() else []
```

- [ ] **Step 5: Implement in `server/gateway/store.py`** — add `layout.SOURCES` to the `ensure_layout` dir list (currently `dirs = [layout.INBOX, layout.SUPERSEDED, layout.CONTRA, *layout.all_type_dirs()]`):

```python
        dirs = [layout.INBOX, layout.SUPERSEDED, layout.CONTRA, layout.SOURCES,
                *layout.all_type_dirs()]
```

- [ ] **Step 6: Run tests, verify they pass**

Run: `cd server/gateway && python -m pytest test_layout.py test_store.py -v`
Expected: PASS (all, including the pre-existing ones).

- [ ] **Step 7: Commit**

```bash
git add server/gateway/layout.py server/gateway/store.py server/gateway/test_layout.py server/gateway/test_store.py
git commit -m "feat(layout): declare _sources/ archive dir + source_files() discovery"
```

---

## Task 2: FTS `sources` scope — second table, independent ranking

**Files:**
- Modify: `server/gateway/fts.py`
- Test: `server/gateway/test_fts.py`

**Interfaces:**
- Consumes: `layout.SOURCES`, `layout.source_files()` (Task 1); `store.parse_md`, `store.render_md`.
- Produces: `FtsIndex.search_sources(query: str, limit: int = 3) -> list[dict]` where each dict is `{"path","title","kind","source","date","score","snippet"}`; `FtsIndex.upsert_source(repo: Path, rel_path: str) -> None`. `rebuild()` still returns the concept-scope count and additionally populates the `sources` table. `search()` unchanged.

- [ ] **Step 1: Add a `_source` helper + failing tests in `server/gateway/test_fts.py`** (append; `_concept` and imports already exist at the top of the file):

```python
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
```

- [ ] **Step 2: Run tests, verify they fail**

Run: `cd server/gateway && python -m pytest test_fts.py -k "source" -v`
Expected: FAIL (`AttributeError: 'FtsIndex' object has no attribute 'search_sources'`).

- [ ] **Step 3: Implement in `server/gateway/fts.py`** — add the sources schema next to `_SCHEMA`:

```python
_SOURCES_SCHEMA = (
    "CREATE VIRTUAL TABLE IF NOT EXISTS sources USING fts5("
    "path UNINDEXED, title, kind UNINDEXED, source UNINDEXED, date UNINDEXED, body);"
)
```

Update `_conn` to create both tables:

```python
    def _conn(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.db_path)
        con.execute(_SCHEMA)
        con.execute(_SOURCES_SCHEMA)
        return con
```

Add a source-row builder (distinct from `_row` because the column set differs) after `_row`:

```python
    def _source_row(self, repo: Path, path: Path):
        meta, body = store.parse_md(path.read_text())
        rel = str(path.relative_to(repo))
        kind = meta.get("kind") or meta.get("type") or ""
        return (rel, meta.get("title") or path.stem, str(kind),
                str(meta.get("source") or ""), str(meta.get("date") or ""), body)
```

Extend `rebuild` to also populate `sources` (add before `con.commit()`):

```python
            con.execute("DELETE FROM sources;")
            srows = [self._source_row(repo, p) for p in layout.source_files(repo)]
            con.executemany(
                "INSERT INTO sources(path,title,kind,source,date,body) VALUES (?,?,?,?,?,?);",
                srows)
```

Add `upsert_source` and `search_sources` after `search`:

```python
    def upsert_source(self, repo: Path, rel_path: str) -> None:
        con = self._conn()
        try:
            con.execute("DELETE FROM sources WHERE path = ?;", (rel_path,))
            p = repo / rel_path
            if p.exists():
                con.execute(
                    "INSERT INTO sources(path,title,kind,source,date,body) VALUES (?,?,?,?,?,?);",
                    self._source_row(repo, p))
            con.commit()
        finally:
            con.close()

    def search_sources(self, query: str, limit: int = 3) -> list[dict]:
        con = self._conn()
        try:
            tokens = [t.replace('"', '') for t in query.split()]
            match = " OR ".join(f'"{t}"' for t in tokens if t)
            if not match:
                return []
            # body is column index 5 in the sources table (see _SOURCES_SCHEMA)
            cur = con.execute(
                "SELECT path, title, kind, source, date, bm25(sources) AS score, "
                "snippet(sources, 5, '[', ']', '…', 12) AS snip "
                "FROM sources WHERE sources MATCH ? ORDER BY score LIMIT ?;",
                (match, limit),
            )
            out = []
            for path, title, kind, source, date, score, snip in cur.fetchall():
                out.append({"path": path, "title": title, "kind": kind,
                            "source": source, "date": date,
                            "score": float(score), "snippet": snip})
            return out
        except sqlite3.OperationalError:
            return []
        finally:
            con.close()
```

- [ ] **Step 4: Run tests, verify they pass**

Run: `cd server/gateway && python -m pytest test_fts.py -v`
Expected: PASS (all, including the pre-existing concept tests — the `search()`/`rebuild()` contracts are unchanged).

- [ ] **Step 5: Commit**

```bash
git add server/gateway/fts.py server/gateway/test_fts.py
git commit -m "feat(fts): second 'sources' scope, ranked independently of concepts"
```

---

## Task 3: `GitStore.file_source` — the mechanical archive+commit

**Files:**
- Modify: `server/gateway/store.py`
- Test: `server/gateway/test_store.py`

**Interfaces:**
- Consumes: `layout.SOURCES`; `_slug`, `_now_iso`, `render_md`, `commit`, `push_mirror`, `scrub`, `CAPTURE_IDENTITY` (all already in `store.py`); `FtsIndex.upsert_source` (Task 2) via `self.index`.
- Produces: `GitStore.file_source(self, title, body, kind="doc", source="pasted", id=None, date=None, attribution="unknown") -> dict` returning `{"status":"filed","path":<rel>,"id":<resolved id>,"title":<title>,"kind":<kind>}`. Writes `_sources/<slug(kind)>-<slug(source)>-<slug(id)>.md`.

- [ ] **Step 1: Write failing tests in `server/gateway/test_store.py`** (append):

```python
def test_file_source_writes_and_commits(tmp_path):
    st = store.GitStore(tmp_path); st.ensure_layout()
    res = st.file_source("Q3 billing sync", "We discussed the billing retry schedule.",
                         kind="meeting", source="notes", id="abc123", date="2026-07-20",
                         attribution="alice")
    assert res["status"] == "filed"
    assert res["path"] == "_sources/meeting-notes-abc123.md"
    p = tmp_path / res["path"]
    meta, body = store.parse_md(p.read_text())
    assert meta["type"] == "Source" and meta["kind"] == "meeting"
    assert meta["source"] == "notes" and meta["date"] == "2026-07-20"
    assert meta["author"] == "alice" and meta["id"] == "abc123"
    assert "billing retry" in body
    assert store._git(tmp_path, "log", "-1", "--format=%ae").stdout.strip() == "capture@know.local"

def test_file_source_idempotent_overwrite(tmp_path):
    st = store.GitStore(tmp_path); st.ensure_layout()
    st.file_source("Q3 sync", "first body", kind="meeting", source="notes", id="abc123")
    n1 = int(store._git(tmp_path, "rev-list", "--count", "HEAD").stdout)
    st.file_source("Q3 sync", "second body", kind="meeting", source="notes", id="abc123")
    n2 = int(store._git(tmp_path, "rev-list", "--count", "HEAD").stdout)
    files = list((tmp_path / "_sources").glob("*.md"))
    assert len(files) == 1          # overwrote in place, no duplicate
    assert n2 == n1 + 1             # exactly one new commit
    assert store.parse_md(files[0].read_text())[1] == "second body"

def test_file_source_derives_stable_id_for_pasted(tmp_path):
    st = store.GitStore(tmp_path); st.ensure_layout()
    r1 = st.file_source("Q3 billing sync", "body one", kind="doc", source="pasted",
                        id=None, date="2026-07-20")
    assert r1["path"] == "_sources/doc-pasted-2026-07-20-q3-billing-sync.md"
    r2 = st.file_source("Q3 billing sync", "body two", kind="doc", source="pasted",
                        id=None, date="2026-07-20")
    assert r2["path"] == r1["path"]     # same paste collides -> overwrite
    assert len(list((tmp_path / "_sources").glob("*.md"))) == 1

def test_file_source_empty_body_rejected(tmp_path):
    import pytest
    st = store.GitStore(tmp_path); st.ensure_layout()
    with pytest.raises(ValueError):
        st.file_source("Title", "   ", kind="doc")
```

- [ ] **Step 2: Run tests, verify they fail**

Run: `cd server/gateway && python -m pytest test_store.py -k "file_source" -v`
Expected: FAIL (`AttributeError: 'GitStore' object has no attribute 'file_source'`).

- [ ] **Step 3: Implement `file_source` in `server/gateway/store.py`** — add as a method on `GitStore`, right after `save` (before `list`):

```python
    def file_source(self, title, body, kind="doc", source="pasted", id=None,
                    date=None, attribution="unknown") -> dict:
        """Archive a raw source doc (meeting transcript, PRD) under _sources/. NOT a
        concept — the secretary never curates it; it exists for provenance + as a
        searchable fallback. Idempotent: the filename is a pure function of stable
        inputs, so re-filing the same source overwrites in place (one commit)."""
        self.ensure_layout()
        title = scrub(title.strip())
        body = scrub(body.strip())
        if not body:
            raise ValueError("empty source body")
        kind = (kind or "doc").strip() or "doc"
        source = scrub((source or "pasted").strip()) or "pasted"
        # A pulled meeting has an external id; a pasted doc doesn't — derive a
        # deterministic one from date+title so a re-paste collides and overwrites.
        if not id:
            id = f"{date}-{_slug(title)}" if date else _slug(title)
        rel = f"{layout.SOURCES}/{_slug(kind)}-{_slug(source)}-{_slug(str(id))}.md"
        meta = {"type": "Source", "title": title, "timestamp": _now_iso(),
                "author": attribution, "source": source, "id": id,
                "kind": kind, "date": date}
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render_md(meta, body))
        commit(self.repo, f"file: {title} [{attribution}]", CAPTURE_IDENTITY)
        push_mirror(self.repo)
        if self.index:
            self.index.upsert_source(self.repo, rel)
        return {"status": "filed", "path": rel, "id": id, "title": title, "kind": kind}
```

- [ ] **Step 4: Run tests, verify they pass**

Run: `cd server/gateway && python -m pytest test_store.py -v`
Expected: PASS (all).

- [ ] **Step 5: Commit**

```bash
git add server/gateway/store.py server/gateway/test_store.py
git commit -m "feat(store): file_source() — mechanical archive+commit for raw sources"
```

---

## Task 4: daemon `file` op + `source_hits` in search

**Files:**
- Modify: `server/gateway/handlers.py`
- Modify: `server/gateway/daemon.py`
- Test: `server/gateway/test_daemon.py`

**Interfaces:**
- Consumes: `GitStore.file_source` (Task 3), `FtsIndex.search_sources` (Task 2).
- Produces: `Handlers.file(self, title, body, kind="doc", source="pasted", id=None, date=None, user="anonymous") -> dict`; `Handlers.search()` return dict gains `"source_hits": list[dict]`; daemon dispatches `op == "file"`.

- [ ] **Step 1: Write failing tests in `server/gateway/test_daemon.py`** (append; `_h`, `handlers`, `daemon` already imported in the file):

```python
def test_file_op_archives_source(tmp_path):
    h = _h(tmp_path)
    res = h.file("Q3 billing sync", "we discussed the billing retry cadence",
                 kind="meeting", source="notes", id="abc123", date="2026-07-20", user="alice")
    assert res["status"] == "filed"
    assert (tmp_path / "_sources" / "meeting-notes-abc123.md").exists()

def test_search_includes_source_hits(tmp_path):
    h = _h(tmp_path)
    h.file("Q3 billing sync", "we discussed the billing retry cadence",
           kind="meeting", source="notes", id="abc123", date="2026-07-20", user="alice")
    res = h.search("billing retry")
    assert res["source_hits"]
    assert res["source_hits"][0]["path"] == "_sources/meeting-notes-abc123.md"

def test_search_source_hits_empty_when_no_source_match(tmp_path):
    h = _h(tmp_path)
    h.save("Payments retry", "backoff", type="Runbook", tags=None, source=None, user="joe")
    res = h.search("payments")
    assert res["source_hits"] == []

def test_file_op_via_dispatch(tmp_path):
    import os; os.environ["KNOW_NO_SYSTEMD"] = "1"
    h = handlers.Handlers(tmp_path); h.store.ensure_layout()
    resp = daemon.dispatch(h, {"op": "file", "title": "Q3 sync", "body": "billing notes",
                               "kind": "meeting", "source": "notes", "id": "abc123",
                               "date": "2026-07-20", "user": "alice"})
    assert resp["ok"] and resp["result"]["status"] == "filed"
```

- [ ] **Step 2: Run tests, verify they fail**

Run: `cd server/gateway && python -m pytest test_daemon.py -k "file_op or source_hits or source_match" -v`
Expected: FAIL (`AttributeError: 'Handlers' object has no attribute 'file'` / `KeyError: 'source_hits'` / `unknown op: 'file'`).

- [ ] **Step 3: Implement in `server/gateway/handlers.py`** — add `source_hits` to `search`'s return dict:

```python
    def search(self, query: str, limit: int = 8) -> dict:
        curated, raw = kb_stats.fact_counts(self.repo)
        empty = curated == 0 and raw == 0
        hits = [] if empty else self.index.search(query, limit=limit, disputed=self._disputed())
        source_hits = [] if empty else self.index.search_sources(query, limit=3)
        return {"query": query, "hits": hits, "source_hits": source_hits,
                "curated": curated, "raw": raw,
                "root": str(self.repo),  # so a caller can open the right file, not guess the KB root
                "empty": empty, "secretary_behind": kb_stats.secretary_behind(curated, raw),
                "note": EMPTY_NOTE if empty else ""}
```

and add the `file` handler after `save`:

```python
    def file(self, title, body, kind="doc", source="pasted", id=None,
             date=None, user="anonymous") -> dict:
        with self._write_lock:
            return self.store.file_source(title, body, kind=kind, source=source,
                                          id=id, date=date, attribution=user)
```

- [ ] **Step 4: Implement in `server/gateway/daemon.py`** — add `"file"` to `_VERBS`:

```python
_VERBS = {"search", "save", "list", "supersede", "contradictions", "resolve", "file"}
```

- [ ] **Step 5: Run tests, verify they pass**

Run: `cd server/gateway && python -m pytest test_daemon.py -v`
Expected: PASS (all).

- [ ] **Step 6: Commit**

```bash
git add server/gateway/handlers.py server/gateway/daemon.py server/gateway/test_daemon.py
git commit -m "feat(daemon): 'file' op + source_hits in search results"
```

---

## Task 5: `know file` CLI verb + sources appendix rendering

**Files:**
- Modify: `server/cli/know_cli.py`
- Test: `server/cli/test_know_cli.py`

**Interfaces:**
- Consumes: daemon `file` op + `source_hits` search key (Task 4).
- Produces: `know file --title … [--body -] [--kind meeting] [--source notes] [--id …] [--date …]` sends `{"op":"file", title, body, kind, source, id, date, user}`. `_render_search` prints a "raw sources" appendix from `res["source_hits"]` (below concept hits, or below "No matches"), omitted when empty.

- [ ] **Step 1: Write failing tests in `server/cli/test_know_cli.py`** (append; `_fake_daemon`, `know_cli`, `time` already imported):

```python
def test_file_sends_payload(tmp_path, monkeypatch):
    sock = tmp_path / "s.sock"; seen = {}
    def responder(req):
        seen.update(req)
        return {"ok": True, "result": {"status": "filed", "path": "_sources/meeting-notes-abc123.md"}}
    _fake_daemon(sock, responder)
    monkeypatch.setenv("KNOW_SOCKET", str(sock)); monkeypatch.setenv("KNOW_USER", "alice")
    rc = know_cli.main(["file", "--title", "Q3 sync", "--body", "some transcript",
                        "--kind", "meeting", "--source", "notes", "--id", "abc123",
                        "--date", "2026-07-20"])
    time.sleep(0.05)
    assert rc == 0
    assert seen["op"] == "file" and seen["title"] == "Q3 sync" and seen["body"] == "some transcript"
    assert seen["kind"] == "meeting" and seen["source"] == "notes"
    assert seen["id"] == "abc123" and seen["date"] == "2026-07-20" and seen["user"] == "alice"

def test_search_renders_source_appendix(tmp_path, capsys, monkeypatch):
    sock = tmp_path / "s.sock"
    _fake_daemon(sock, lambda req: {"ok": True, "result": {
        "query": req.get("query"), "empty": False, "secretary_behind": False, "note": "",
        "curated": 1, "raw": 0, "root": "/root/know-kb",
        "hits": [{"path": "decisions/x.md", "title": "X", "type": "Decision",
                  "score": -1.0, "snippet": "…", "disputed": False}],
        "source_hits": [{"path": "_sources/meeting-notes-abc123.md", "title": "Q3 billing sync",
                         "kind": "meeting", "source": "notes", "date": "2026-07-20",
                         "score": -1.0, "snippet": "…billing…"}]}})
    monkeypatch.setenv("KNOW_SOCKET", str(sock))
    rc = know_cli.main(["search", "billing"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "raw sources" in out
    assert "/root/know-kb/_sources/meeting-notes-abc123.md" in out
    assert "meeting · notes · 2026-07-20" in out

def test_search_omits_appendix_when_no_sources(tmp_path, capsys, monkeypatch):
    sock = tmp_path / "s.sock"
    _fake_daemon(sock, lambda req: {"ok": True, "result": {
        "query": req.get("query"), "empty": False, "secretary_behind": False, "note": "",
        "curated": 1, "raw": 0, "root": "/root/know-kb",
        "hits": [{"path": "decisions/x.md", "title": "X", "type": "Decision",
                  "score": -1.0, "snippet": "…", "disputed": False}],
        "source_hits": []}})
    monkeypatch.setenv("KNOW_SOCKET", str(sock))
    know_cli.main(["search", "billing"])
    assert "raw sources" not in capsys.readouterr().out
```

- [ ] **Step 2: Run tests, verify they fail**

Run: `cd server/cli && python -m pytest test_know_cli.py -k "file or appendix" -v`
Expected: FAIL (`invalid choice: 'file'` / `raw sources` not in output).

- [ ] **Step 3: Rewrite `_render_search` in `server/cli/know_cli.py`** — replace the whole function (so the appendix prints even when there are no concept hits, but never when the brain is empty):

```python
def _render_search(res):
    if res.get("empty"):
        print(res.get("note") or "The brain is empty.")
        return
    root = (res.get("root") or "").rstrip("/")
    hits = res.get("hits") or []
    if hits:
        for h in hits:
            flag = "  ⚠ disputed" if h.get("disputed") else ""
            # absolute path so the reader opens THIS brain's file, never guesses the KB root
            path = f"{root}/{h['path']}" if root else h["path"]
            print(f"- {h['title']}  [{h.get('type','')}]  {path}{flag}")
            if h.get("snippet"):
                print(f"    {h['snippet']}")
        if res.get("secretary_behind"):
            print("\n(note: the inbox is ahead of curation — some facts may not be organized yet)")
    else:
        print(f"No matches. ({res.get('curated',0)} curated / {res.get('raw',0)} in inbox)")
    srcs = res.get("source_hits") or []
    if srcs:
        print("\n— also found in raw sources (not curated facts) —")
        for s in srcs:
            label = " · ".join(x for x in (s.get("kind"), s.get("source"), s.get("date")) if x)
            path = f"{root}/{s['path']}" if root else s["path"]
            print(f"- {s['title']}  [{label}]  {path}")
            if s.get("snippet"):
                print(f"    {s['snippet']}")
```

- [ ] **Step 4: Add the `file` subparser + dispatch in `server/cli/know_cli.py`** — after the `setup` parser line (`sub.add_parser("setup")`), add:

```python
    sfile = sub.add_parser("file")
    sfile.add_argument("--title", required=True)
    sfile.add_argument("--body", default="-")
    sfile.add_argument("--kind", default="doc")
    sfile.add_argument("--source", default="pasted")
    sfile.add_argument("--id")
    sfile.add_argument("--date")
```

and add a dispatch branch alongside the others (after the `save` branch is a natural spot):

```python
    elif a.cmd == "file":
        body = sys.stdin.read() if a.body == "-" and not sys.stdin.isatty() else (a.body if a.body != "-" else "")
        r = _request({"op": "file", "title": a.title, "body": body, "kind": a.kind,
                      "source": a.source, "id": a.id, "date": a.date, "user": user}, sock)
```

(The existing tail prints `json.dumps(r["result"], indent=2)` for any non-`search` command, so `file` needs no extra output code.)

- [ ] **Step 5: Run tests, verify they pass**

Run: `cd server/cli && python -m pytest test_know_cli.py -v`
Expected: PASS (all).

- [ ] **Step 6: Commit**

```bash
git add server/cli/know_cli.py server/cli/test_know_cli.py
git commit -m "feat(cli): 'know file' verb + raw-sources appendix in search output"
```

---

## Task 6: installer seeds `_sources/`

**Files:**
- Modify: `server/test-install-know.sh`
- Modify: `server/install-know.sh` (only if it enumerates layout dirs independently of the gateway's `ensure_layout`)
- Test: `server/test-install-know.sh` (run it)

**Interfaces:**
- Consumes: `ensure_layout` now creating `_sources/` (Task 1).

- [ ] **Step 1: Add `_sources` to the seeded-dir assertions in `server/test-install-know.sh`.** There are three `for d in $TYPE_DIRS _inbox _superseded _contradictions; do` loops (paths A, B, C). In each, append `_sources`:

```bash
for d in $TYPE_DIRS _inbox _superseded _contradictions _sources; do
```

- [ ] **Step 2: Run the installer test, verify the new assertion fails if `_sources/` isn't seeded**

Run: `bash server/test-install-know.sh`
Expected: FAIL on `A: missing _sources/` (and B/C) IF the installer doesn't yet seed it — this tells you whether Step 3 is needed.

- [ ] **Step 3: Ensure `install-know.sh` seeds `_sources/`.** Open `server/install-know.sh` and find where the layout is created. If it delegates to the gateway (`GitStore.ensure_layout` / `_ensure_layout` calling the gateway), Task 1 already covers it — no change needed. If it has its own hardcoded dir list (e.g. a `mkdir -p` enumerating `_inbox _superseded _contradictions …`), add `_sources` to that list so a seeded KB includes it.

- [ ] **Step 4: Run the installer test, verify it passes**

Run: `bash server/test-install-know.sh`
Expected: `RESULT: N passed, 0 failed`.

- [ ] **Step 5: Commit**

```bash
git add server/test-install-know.sh server/install-know.sh
git commit -m "feat(installer): seed _sources/ in the KB layout"
```

---

## Task 7: methodology docs — SKILL trigger + archival convention

**Files:**
- Modify: `server/skill/SKILL.md`
- Modify: `server/kb-template/CLAUDE.md`
- Verification: read-through + grep (no automated test).

**Interfaces:** none (documentation). Uses the CLI surface from Task 5 and the frontmatter shape from Task 3 — keep the example command + frontmatter exactly consistent with those.

- [ ] **Step 1: Broaden the SKILL trigger in `server/skill/SKILL.md`.** Replace the `description:` frontmatter line:

Old:
```
description: Use when a question is about what THIS team/project has already decided, learned, or documented — recall from the shared team brain — or when a durable team fact was just established and should be saved. Not for general knowledge.
```
New:
```
description: Use when a question is about what THIS team/project has already decided, learned, or documented — recall from the shared team brain — when a durable team fact was just established and should be saved, or when a teammate wants to file/archive a meeting, transcript, or document into the brain. Not for general knowledge.
```

- [ ] **Step 2: Add a "File a source" section to `server/skill/SKILL.md`.** Insert after the "## Capture" section, before "## Other verbs":

````markdown
## File a source (meeting or doc)

When a teammate pastes a transcript or document and asks to "file this meeting" (or file a
PRD / notes / ADR):

1. Read it. Give it a real `--title` and, if you can tell, the `--date` it happened.
2. Archive the original:
   `know file --kind meeting --source notes --id <id> --title "Q3 billing sync" --date 2026-07-20 --body -`
   (pipe the document to stdin). Pass the meeting tool's own id as `--id` when you have
   one; for a pasted doc omit `--id` and the box derives a stable one from date+title, so
   re-filing the same doc overwrites rather than duplicating. `know file` returns the
   archived path under `_sources/`.
3. Extract the durable team facts from it and save each with a link back to the source:
   `know save "<the fact>" --type <Decision|…> --source <the returned _sources/… path>`
4. Tell the teammate what you filed and how many facts you captured.

Archiving and fact-extraction are separate: to just archive a doc "for the record," do
step 2 and stop.
````

- [ ] **Step 3: Add a recall note to `server/skill/SKILL.md`.** In the "## Recall" section, append a bullet after the existing step 3:

```markdown
4. `know search` may end with a `— also found in raw sources —` appendix: those are raw
   archived documents, not curated facts. Read them only if the curated hits above didn't
   answer, and cite them as raw sources. A curated fact's frontmatter `source:` may point
   at a `_sources/…` doc you can open for the fuller context behind the fact.
```

- [ ] **Step 4: Replace the "keep source docs out" convention in `server/kb-template/CLAUDE.md`.** Find the bullet (around line 145):

Old:
```markdown
- **Keep the source docs out of the repo.** Gitignore or delete your scratch folder;
  only the extracted facts belong in the bundle.
```
New:
```markdown
- **Archive the source, don't delete it.** On the box, `know file` stores the original
  (a meeting transcript, PRD, or ADR) under `_sources/` and returns its path; give each
  fact you extract a `source:` link back to that path, so provenance is traceable and the
  raw source stays searchable as a fallback. Off-box (a remote clone has no daemon),
  archive by hand: write `_sources/<kind>-<source>-<id>.md` with `type: Source`
  frontmatter and commit it yourself; the box reindexes it on the next pass. Re-filing the
  same source overwrites its doc in place, but re-extracted facts re-enter the inbox and
  rely on the secretary's dedupe to collapse — the same guarantee `save` always had.
```

- [ ] **Step 5: Verify the docs are consistent + privacy-clean**

Run:
```bash
grep -n "know file" server/skill/SKILL.md server/kb-template/CLAUDE.md
grep -rniE "<private client/vendor denylist>" server/skill/SKILL.md server/kb-template/CLAUDE.md || echo "privacy-clean"
```
Expected: the `know file` example appears in both docs with the neutral `--source notes` provider; the privacy grep prints `privacy-clean`.

- [ ] **Step 6: Commit**

```bash
git add server/skill/SKILL.md server/kb-template/CLAUDE.md
git commit -m "docs: bless source-doc archival — SKILL trigger + workflow, template convention"
```

---

## Final acceptance (run after all tasks)

- [ ] **Full gateway suite:** `cd server/gateway && python -m pytest -q` → all pass.
- [ ] **Full CLI suite:** `cd server/cli && python -m pytest -q` → all pass.
- [ ] **Installer seam:** `bash server/test-install-know.sh` → `0 failed`.
- [ ] **Privacy sweep (whole diff vs main):** `git diff origin/main --stat` then
  `git grep -niE "<private client/vendor denylist>" $(git diff --name-only origin/main)` → no matches (neutral names only).
- [ ] **Manual smoke (optional, on a scratch KB):** file a source, save a fact with `--source` pointing at it, `know search` a term in the source → confirm the concept hit and the raw-sources appendix both render, absolute paths resolve.
