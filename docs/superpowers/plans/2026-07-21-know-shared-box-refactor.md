# know Shared-Box Refactor Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Reshape `know` from a remote MCP-over-HTTP brain box into an on-box team brain for Podclave Labs: a keyless Unix-socket daemon + single-file Python CLI + skill, with the API key scoped to a separate secretary unit, FTS-only recall, and a dir-per-type OKF layout.

**Architecture:** A long-running keyless Python daemon (`daemon.py`) owns git + scrub + a SQLite FTS index over a Unix domain socket. A thin single-file Python zipapp CLI (`know`) is the only client. The curator (`secretary.py`, reshaped for dir-per-type) runs as a separate systemd oneshot unit that holds the API key, triggered by a timer and by the daemon on save. Recall is FTS ranked-search plus synthesis by the caller's own session agent — there is no keyed recall agent.

**Tech Stack:** Python 3.12, stdlib `socketserver`/`asyncio` + `sqlite3` (FTS5), `pyyaml`, `claude-agent-sdk` (secretary only), `shiv` (zipapp build), systemd, git.

## Global Constraints

- **Deployment target:** Podclave Labs always-on boxes only. No Sprite, no `sprite-env`, no idle/wake.
- **Reserved bot identities (unchanged, verbatim):** `CAPTURE_IDENTITY = ("know-capture", "capture@know.local")`, `SECRETARY_IDENTITY = ("know-secretary", "secretary@know.local")`. The bot/human classifier keys on `BOT_EMAILS = {"capture@know.local", "secretary@know.local"}`.
- **Model pin default:** `_DEFAULT_MODEL = "claude-haiku-4-5-20251001"`, overridable by `KNOW_MODEL`.
- **Paths:** daemon code+venv `/opt/know`; KB repo `/root/<name>-kb` (default `/root/know-kb`); CLI `/usr/local/bin/know`; socket `/run/know/know.sock`; box config `/etc/know/config`; API key `/etc/know/know.env` (mode 0600); FTS index `<KB_REPO>/.git/know/index.db` (never committed).
- **Layout (dir-per-type, repo root = OKF bundle):** type-dirs `architecture/ conventions/ decisions/ gotchas/ runbooks/ reference/`; internal dirs `_inbox/` (was `raw/`), `_superseded/`, `_contradictions/` (was `contradictions/`, with `resolved/` under it); generated `README.md` + `index.md` at root, both reserved/excluded from discovery.
- **No key in the hot path:** the daemon and CLI never read `ANTHROPIC_API_KEY`. Only `know-secretary.service` gets it via `EnvironmentFile=/etc/know/know.env`.
- **Attribution:** `KNOW_USER` (resolution: `--user` flag → `KNOW_USER` → `KNOW_USER_FILE` contents → `$USER`/git email → `anonymous`). No secret, no per-user token, no capability URL.
- **Delivery:** one PR (branch `chat-4111b4c5-c157-448f-88ff-4af4540b92da`, podclave/know#9), segmented **by commits**. **No followups** — anything discovered mid-flight is folded in as a commit here.
- **Test command (gateway):** `cd server/gateway && .venv/bin/python -m pytest`.

---

## File Structure

**New files:**
- `server/gateway/fts.py` — SQLite FTS5 index: build, upsert, delete, query. Derived cache, rebuildable.
- `server/gateway/layout.py` — the dir-per-type constants + concept-discovery helpers shared by store/secretary/fts (single source of truth for the layout).
- `server/gateway/daemon.py` — the Unix-socket JSON-line server (replaces `app.py` + `mcp_endpoint.py`); keyless; wraps `Handlers`; triggers curation via `systemctl`.
- `server/gateway/handlers.py` — the dispatch target (`Handlers`) extracted from `app.py`, minus recall-agent/viewer.
- `server/gateway/secretary_run.py` — the oneshot entrypoint the systemd secretary unit runs (`python -m secretary_run`).
- `server/cli/know_cli.py` — the CLI source (built into the `know` zipapp).
- `server/cli/pyproject.toml` — zipapp build metadata for `shiv`.
- `server/units/know.service`, `server/units/know-secretary.service`, `server/units/know-secretary.timer`, `server/units/know.env.example` — systemd units + key env template.
- `server/skill/SKILL.md` — the session skill installed to `/root/.claude/skills/know/`.
- `server/etc/managed-settings-50-know.json` — the Bash-allow fragment the installer writes to `/etc/claude-code/managed-settings.d/`.
- `server/gateway/test_fts.py`, `server/gateway/test_layout.py`, `server/gateway/test_daemon.py`, `server/cli/test_know_cli.py` — new tests.

**Modified files:**
- `server/gateway/config.py` — new env/paths; drop `SECRET`/`NAME`/`PUBLIC_URL`.
- `server/gateway/store.py` — layout rename; FTS hook on save/supersede.
- `server/gateway/secretary.py` — dir-per-type discovery/placement; README+index generation; `_contradictions/` rename.
- `server/gateway/kb_stats.py` — count concepts across type-dirs; `_inbox` backlog.
- `server/gateway/scrub.py` — unchanged (verify only).
- `server/gateway/agent.py` — unchanged (secretary still uses `run_sync`).
- `server/gateway/boot_check.py` — unchanged (verify only).
- `server/install-know.sh` — full rewrite for the new model.
- `server/kb-template/CLAUDE.md` — rewrite for dir-per-type methodology.
- `README.md`, `docs/DEVELOPING.md` — rewrite.

**Deleted files:**
- `server/gateway/mcp_endpoint.py` + `test_mcp_endpoint.py`
- `server/gateway/app.py` (replaced by `daemon.py` + `handlers.py`)
- `server/gateway/recall.py` + `test_recall.py`
- `server/gateway/viewer/` (whole dir) + `test_viewer.py`
- `server/gateway/wake.py` + `test_wake.py`
- `server/know-gateway.service.example`
- `client-plugin/` (whole dir), `.claude-plugin/marketplace.json`
- `examples/managed/` (whole dir), `server/test-managed-overlay.sh`
- `know-architecture.svg` (regenerate or drop; drop for now)

---

## Task 1: Layout module (dir-per-type single source of truth)

**Files:**
- Create: `server/gateway/layout.py`
- Test: `server/gateway/test_layout.py`

**Interfaces:**
- Produces:
  - `TYPE_DIRS: dict[str, str]` — OKF `type` value → dir name, e.g. `{"Architecture":"architecture","Convention":"conventions","Decision":"decisions","Gotcha":"gotchas","Runbook":"runbooks","Reference":"reference","Fact":"reference"}` (unknown/`Fact` fall back to `reference`).
  - `INBOX = "_inbox"`, `SUPERSEDED = "_superseded"`, `CONTRA = "_contradictions"`, `CONTRA_RESOLVED = "_contradictions/resolved"`.
  - `RESERVED = {"README.md", "index.md", "log.md"}` — never treated as concepts.
  - `type_dir(concept_type: str | None) -> str` — dir name for a type (falls back to `"reference"`).
  - `concept_files(repo: Path) -> list[Path]` — all concept docs: every `*.md` under the repo EXCEPT those under `_`-prefixed dirs, `.git`, and `RESERVED` names.
  - `is_concept(path: Path, repo: Path) -> bool`.
  - `all_type_dirs() -> list[str]` — the six canonical dir names in display order.

- [ ] **Step 1: Write the failing test**

```python
# server/gateway/test_layout.py
from pathlib import Path
import layout

def test_type_dir_maps_known_and_falls_back():
    assert layout.type_dir("Decision") == "decisions"
    assert layout.type_dir("Architecture") == "architecture"
    assert layout.type_dir("Fact") == "reference"
    assert layout.type_dir(None) == "reference"
    assert layout.type_dir("Nonsense") == "reference"

def test_concept_files_excludes_internal_and_reserved(tmp_path: Path):
    (tmp_path / "decisions").mkdir()
    (tmp_path / "_inbox").mkdir()
    (tmp_path / ".git").mkdir()
    (tmp_path / "decisions" / "a.md").write_text("---\ntype: Decision\n---\nx")
    (tmp_path / "README.md").write_text("map")
    (tmp_path / "index.md").write_text("map")
    (tmp_path / "_inbox" / "b.md").write_text("---\n---\nraw")
    (tmp_path / ".git" / "c.md").write_text("junk")
    found = {p.name for p in layout.concept_files(tmp_path)}
    assert found == {"a.md"}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd server/gateway && .venv/bin/python -m pytest test_layout.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'layout'`

- [ ] **Step 3: Write the implementation**

```python
# server/gateway/layout.py
"""Single source of truth for the dir-per-type OKF layout."""
from pathlib import Path

INBOX = "_inbox"
SUPERSEDED = "_superseded"
CONTRA = "_contradictions"
CONTRA_RESOLVED = "_contradictions/resolved"
RESERVED = {"README.md", "index.md", "log.md"}

# OKF `type` -> directory. Unknown/Fact fall back to reference.
TYPE_DIRS = {
    "Architecture": "architecture",
    "Convention": "conventions",
    "Decision": "decisions",
    "Gotcha": "gotchas",
    "Runbook": "runbooks",
    "Reference": "reference",
    "Fact": "reference",
}
_DISPLAY_ORDER = ["architecture", "conventions", "decisions", "gotchas", "runbooks", "reference"]


def all_type_dirs() -> list[str]:
    return list(_DISPLAY_ORDER)


def type_dir(concept_type: str | None) -> str:
    return TYPE_DIRS.get((concept_type or "").strip(), "reference")


def is_concept(path: Path, repo: Path) -> bool:
    if path.name in RESERVED or path.suffix != ".md":
        return False
    rel = path.relative_to(repo)
    return not any(part.startswith((".", "_")) for part in rel.parts)


def concept_files(repo: Path) -> list[Path]:
    return sorted(p for p in repo.rglob("*.md") if is_concept(p, repo))
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd server/gateway && .venv/bin/python -m pytest test_layout.py -v`
Expected: PASS (2 passed)

- [ ] **Step 5: Commit**

```bash
git add server/gateway/layout.py server/gateway/test_layout.py
git commit -m "feat(layout): dir-per-type OKF layout module (single source of truth)"
```

---

## Task 2: Config reshape

**Files:**
- Modify: `server/gateway/config.py`
- Test: extend `server/gateway/test_kb_stats.py` is unrelated; add `server/gateway/test_config.py`

**Interfaces:**
- Produces (new/changed on `config`):
  - `KB_REPO: Path` — now reads `KNOW_KB_REPO` env, default `Path("/root/know-kb")`.
  - `SOCKET_PATH: Path` — reads `KNOW_SOCKET`, default `Path("/run/know/know.sock")`.
  - `INDEX_DB: Path` — `KB_REPO / ".git" / "know" / "index.db"` (override `KNOW_INDEX_DB`).
  - `resolve_user(cli_user: str | None = None) -> str` — attribution precedence: `cli_user` → `KNOW_USER` → contents of `KNOW_USER_FILE` (expandvars) → `$USER` → `"anonymous"`.
  - Kept: `GUARD_ENV`, `CAPTURE_IDENTITY`, `SECRETARY_IDENTITY`, `BOT_EMAILS`, `MIRROR_REMOTE`, `_DEFAULT_MODEL`, `model_id()`, `NAME` (kept for bundle display; default `"know"`).
  - Removed: `SECRET`, `PUBLIC_URL`.

- [ ] **Step 1: Write the failing test**

```python
# server/gateway/test_config.py
import importlib, os
from pathlib import Path

def _fresh(monkeypatch, **env):
    for k in ("KNOW_KB_REPO","KNOW_SOCKET","KNOW_USER","KNOW_USER_FILE","USER"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    import config
    return importlib.reload(config)

def test_paths_default_and_override(monkeypatch):
    c = _fresh(monkeypatch)
    assert c.KB_REPO == Path("/root/know-kb")
    assert c.SOCKET_PATH == Path("/run/know/know.sock")
    c = _fresh(monkeypatch, KNOW_KB_REPO="/root/acme-kb")
    assert c.KB_REPO == Path("/root/acme-kb")
    assert c.INDEX_DB == Path("/root/acme-kb/.git/know/index.db")

def test_resolve_user_precedence(monkeypatch, tmp_path):
    c = _fresh(monkeypatch, USER="fallback")
    assert c.resolve_user() == "fallback"
    assert c.resolve_user("flaguser") == "flaguser"
    c = _fresh(monkeypatch, KNOW_USER="envuser", USER="fallback")
    assert c.resolve_user() == "envuser"
    f = tmp_path / "email"; f.write_text("joe@acme\n")
    c = _fresh(monkeypatch, KNOW_USER_FILE=str(f), USER="fallback")
    assert c.resolve_user() == "joe@acme"

def test_no_secret_surface(monkeypatch):
    c = _fresh(monkeypatch)
    assert not hasattr(c, "SECRET")
    assert not hasattr(c, "PUBLIC_URL")
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd server/gateway && .venv/bin/python -m pytest test_config.py -v`
Expected: FAIL (`SECRET` still present / `SOCKET_PATH` missing).

- [ ] **Step 3: Rewrite `config.py`**

```python
# server/gateway/config.py
"""Shared config + reserved bot identities. On-box, keyless-daemon model."""
import os
from pathlib import Path

GUARD_ENV = "KNOW_AGENT"  # recursion guard, set on server-side agent runs

KB_REPO = Path(os.environ.get("KNOW_KB_REPO", "/root/know-kb"))
SOCKET_PATH = Path(os.environ.get("KNOW_SOCKET", "/run/know/know.sock"))
INDEX_DB = Path(os.environ.get("KNOW_INDEX_DB", str(KB_REPO / ".git" / "know" / "index.db")))
NAME = os.environ.get("KNOW_NAME", "know") or "know"

CAPTURE_IDENTITY = ("know-capture", "capture@know.local")
SECRETARY_IDENTITY = ("know-secretary", "secretary@know.local")
BOT_EMAILS = {CAPTURE_IDENTITY[1], SECRETARY_IDENTITY[1]}
MIRROR_REMOTE = "mirror"

_DEFAULT_MODEL = "claude-haiku-4-5-20251001"


def model_id() -> str:
    return os.environ.get("KNOW_MODEL", "").strip() or _DEFAULT_MODEL


def resolve_user(cli_user: str | None = None) -> str:
    if cli_user:
        return cli_user.strip()
    env = os.environ.get("KNOW_USER", "").strip()
    if env:
        return env
    path = os.environ.get("KNOW_USER_FILE", "").strip()
    if path:
        try:
            v = Path(os.path.expandvars(path)).read_text().strip()
            if v:
                return v
        except OSError:
            pass
    return os.environ.get("USER", "").strip() or "anonymous"
```

> **Note for later tasks:** `app.py`, `mcp_endpoint.py`, `recall.py`, `viewer/` still import the removed `SECRET`/`PUBLIC_URL` and will fail to import after this commit. They are deleted in Task 12, and the daemon that replaces them is not imported by the test suite until Task 8. Run only the targeted tests below for this commit; the full suite is green again at Task 12. This is an expected, bounded window inside the single PR.

- [ ] **Step 4: Run to verify it passes**

Run: `cd server/gateway && .venv/bin/python -m pytest test_config.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: Commit**

```bash
git add server/gateway/config.py server/gateway/test_config.py
git commit -m "feat(config): on-box paths, KNOW_USER resolution; drop secret/public-url"
```

---

## Task 3: FTS index module

**Files:**
- Create: `server/gateway/fts.py`
- Test: `server/gateway/test_fts.py`

**Interfaces:**
- Consumes: `layout.concept_files`, `store.parse_md` (frontmatter parse).
- Produces:
  - `class FtsIndex` with:
    - `__init__(self, db_path: Path)`
    - `rebuild(self, repo: Path) -> int` — wipe + index every concept; returns count.
    - `upsert(self, repo: Path, rel_path: str) -> None`
    - `delete(self, rel_path: str) -> None`
    - `search(self, query: str, limit: int = 8, disputed: set[str] | None = None) -> list[dict]` — each hit `{"path","title","type","score","snippet","disputed": bool}` ranked by bm25 (lower = better; returned best-first).
  - Schema: FTS5 virtual table `concepts(path UNINDEXED, title, type UNINDEXED, tags, body)`.

- [ ] **Step 1: Write the failing test**

```python
# server/gateway/test_fts.py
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
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd server/gateway && .venv/bin/python -m pytest test_fts.py -v`
Expected: FAIL (`No module named 'fts'`).

- [ ] **Step 3: Implement `fts.py`**

```python
# server/gateway/fts.py
"""SQLite FTS5 index over concept docs. A derived cache — rebuildable from the repo."""
import sqlite3
from pathlib import Path

import layout
import store

_SCHEMA = (
    "CREATE VIRTUAL TABLE IF NOT EXISTS concepts USING fts5("
    "path UNINDEXED, title, type UNINDEXED, tags, body);"
)


class FtsIndex:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    def _conn(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.db_path)
        con.execute(_SCHEMA)
        return con

    def _row(self, repo: Path, path: Path):
        meta, body = store.parse_md(path.read_text())
        rel = str(path.relative_to(repo))
        tags = " ".join(meta.get("tags") or []) if isinstance(meta.get("tags"), list) else str(meta.get("tags") or "")
        return (rel, meta.get("title") or path.stem, meta.get("type") or "", tags, body)

    def rebuild(self, repo: Path) -> int:
        con = self._conn()
        try:
            con.execute("DELETE FROM concepts;")
            rows = [self._row(repo, p) for p in layout.concept_files(repo)]
            con.executemany("INSERT INTO concepts(path,title,type,tags,body) VALUES (?,?,?,?,?);", rows)
            con.commit()
            return len(rows)
        finally:
            con.close()

    def upsert(self, repo: Path, rel_path: str) -> None:
        con = self._conn()
        try:
            con.execute("DELETE FROM concepts WHERE path = ?;", (rel_path,))
            p = repo / rel_path
            if p.exists():
                con.execute("INSERT INTO concepts(path,title,type,tags,body) VALUES (?,?,?,?,?);",
                            self._row(repo, p))
            con.commit()
        finally:
            con.close()

    def delete(self, rel_path: str) -> None:
        con = self._conn()
        try:
            con.execute("DELETE FROM concepts WHERE path = ?;", (rel_path,))
            con.commit()
        finally:
            con.close()

    def search(self, query: str, limit: int = 8, disputed: set[str] | None = None) -> list[dict]:
        disputed = disputed or set()
        con = self._conn()
        try:
            match = " ".join(f'"{tok}"' for tok in query.split() if tok)
            if not match:
                return []
            cur = con.execute(
                "SELECT path, title, type, bm25(concepts) AS score, "
                "snippet(concepts, 4, '[', ']', '…', 12) AS snip "
                "FROM concepts WHERE concepts MATCH ? ORDER BY score LIMIT ?;",
                (match, limit),
            )
            out = []
            for path, title, type_, score, snip in cur.fetchall():
                out.append({"path": path, "title": title, "type": type_,
                            "score": float(score), "snippet": snip,
                            "disputed": path in disputed})
            return out
        except sqlite3.OperationalError:
            return []
        finally:
            con.close()
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd server/gateway && .venv/bin/python -m pytest test_fts.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: Commit**

```bash
git add server/gateway/fts.py server/gateway/test_fts.py
git commit -m "feat(fts): SQLite FTS5 index with bm25 ranking + disputed flag"
```

---

## Task 4: Store reshape to dir-per-type + FTS hook

**Files:**
- Modify: `server/gateway/store.py`
- Modify: `server/gateway/test_store.py`

**Interfaces:**
- Consumes: `layout` (INBOX, SUPERSEDED, type_dir, concept_files), `fts.FtsIndex`, `config.INDEX_DB`.
- Produces (changed `GitStore`):
  - `__init__(self, repo: Path, index: FtsIndex | None = None)` — optional injected index; when present, `save`/`supersede` call `index.upsert`/`index.delete` for the affected path.
  - `ensure_layout(self)` — creates `_inbox/`, `_superseded/`, `_contradictions/`, and the six type-dirs, each with `.gitkeep`.
  - `save(...)` — unchanged signature; now writes to `_inbox/<slug>-<fid>.md` (captures still land in the inbox for the secretary to place). Commit message + `CAPTURE_IDENTITY` unchanged. Returns same dict shape. Calls `index.upsert(repo, rel)` when indexed (inbox docs are searchable too).
  - `list(...)` — scans `layout.concept_files(repo)` + `_inbox/`; same return shape (`status` = `"curated"` if under a type-dir, `"raw"` if under `_inbox`).
  - `supersede(...)` — `git mv` into `_superseded/`; calls `index.delete(old_rel)`.
- Unchanged: `_git`, `commit`, `push_mirror`, `render_md`, `parse_md`, `_slug`, `_now_iso`, `_FM_ORDER`.

- [ ] **Step 1: Update the failing tests**

Replace the layout-dependent assertions in `test_store.py`. Add:

```python
# additions to server/gateway/test_store.py
import layout, fts

def test_save_lands_in_inbox_and_indexes(tmp_path):
    idx = fts.FtsIndex(tmp_path / "index.db")
    s = store.GitStore(tmp_path, index=idx); s.ensure_layout()
    res = s.save("HOME is not stable", "HOME forks per session on Podclave boxes.",
                 type="Gotcha", attribution="joe@acme")
    assert res["status"] == "saved"
    assert res["path"].startswith("_inbox/")
    assert (tmp_path / res["path"]).exists()
    assert idx.search("HOME forks")[0]["path"] == res["path"]

def test_ensure_layout_creates_type_dirs(tmp_path):
    s = store.GitStore(tmp_path); s.ensure_layout()
    for d in layout.all_type_dirs():
        assert (tmp_path / d).is_dir()
    for d in (layout.INBOX, layout.SUPERSEDED, layout.CONTRA):
        assert (tmp_path / d).is_dir()

def test_supersede_moves_and_deindexes(tmp_path):
    idx = fts.FtsIndex(tmp_path / "index.db")
    s = store.GitStore(tmp_path, index=idx); s.ensure_layout()
    res = s.save("Old fact", "body text here", type="Fact", attribution="joe@acme")
    s.supersede(res["id"], by=None, attribution="joe@acme")
    assert idx.search("body text") == []
    assert list((tmp_path / "_superseded").glob("*.md"))
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd server/gateway && .venv/bin/python -m pytest test_store.py -v`
Expected: FAIL (`ensure_layout` still makes `raw/curated`; `save` writes to `raw/`).

- [ ] **Step 3: Apply the reshape to `store.py`**

Concrete edits (against the map's line numbers):
1. Replace the layout constants block (lines 27–31: `RAW/CURATED/SUPERSEDED/CONTRADICTIONS/SUBDIRS`) with `import layout` and derive dir lists from it.
2. `ensure_layout` (line 119): create `layout.INBOX`, `layout.SUPERSEDED`, `layout.CONTRA`, and every `layout.all_type_dirs()` with `.gitkeep`.
3. `__init__` (line 116): add `index: "fts.FtsIndex | None" = None` param, store `self.index = index`.
4. `save` (line 145): change target dir from `RAW` to `layout.INBOX`; after `commit`+`push_mirror`, `if self.index: self.index.upsert(self.repo, rel)`.
5. `list` (line 168): iterate `layout.concept_files(self.repo)` for curated + `(_inbox).glob("*.md")` for raw; `status` from location.
6. `supersede` (line 190): destination `_superseded/`; after commit, `if self.index: self.index.delete(old_rel)`.
7. `_find` (line 132): scan `layout.concept_files` + `_inbox` instead of `curated`+`raw`.

Full replacement of the constants + `__init__` + `save` target (illustrative of the exact changes):

```python
import layout
# (delete RAW/CURATED/SUPERSEDED/CONTRADICTIONS/SUBDIRS constants)

class GitStore:
    def __init__(self, repo: Path, index=None):
        self.repo = Path(repo)
        self.index = index

    def ensure_layout(self):
        _git(self.repo, "init", "-q", check=False)
        dirs = [layout.INBOX, layout.SUPERSEDED, layout.CONTRA, *layout.all_type_dirs()]
        for d in dirs:
            p = self.repo / d
            p.mkdir(parents=True, exist_ok=True)
            (p / ".gitkeep").touch()
```

(In `save`, the write path line becomes `rel = f"{layout.INBOX}/{_slug(title)}-{fid}.md"`; keep the `CAPTURE_IDENTITY` commit and message verbatim. Append the `self.index` upsert after `push_mirror(self.repo)`.)

- [ ] **Step 4: Run to verify it passes**

Run: `cd server/gateway && .venv/bin/python -m pytest test_store.py -v`
Expected: PASS (all store tests)

- [ ] **Step 5: Commit**

```bash
git add server/gateway/store.py server/gateway/test_store.py
git commit -m "feat(store): dir-per-type layout, captures to _inbox, FTS upsert on write"
```

---

## Task 5: kb_stats for new layout

**Files:**
- Modify: `server/gateway/kb_stats.py`
- Modify: `server/gateway/test_kb_stats.py`

**Interfaces:**
- Produces (changed):
  - `fact_counts(repo) -> tuple[int, int]` — `(curated concepts across type-dirs, _inbox backlog)`.
  - `kb_snapshot(repo) -> dict` — `{curated_facts, raw_backlog, open_contradictions, secretary_behind}` where `open_contradictions` counts `_contradictions/*.md` (excluding `resolved/`).
  - `secretary_behind(curated, raw)` — unchanged logic.

- [ ] **Step 1: Update the failing test**

```python
# server/gateway/test_kb_stats.py (rewrite the layout parts)
import kb_stats, layout, store

def test_fact_counts_and_snapshot(tmp_path):
    s = store.GitStore(tmp_path); s.ensure_layout()
    (tmp_path / "decisions" / "d1.md").write_text(store.render_md({"type":"Decision","title":"D1"}, "x"))
    (tmp_path / "_inbox" / "r1.md").write_text(store.render_md({"title":"R1"}, "y"))
    (tmp_path / "_contradictions").mkdir(exist_ok=True)
    (tmp_path / "_contradictions" / "c1.md").write_text("---\n---\ndispute")
    curated, raw = kb_stats.fact_counts(tmp_path)
    assert (curated, raw) == (1, 1)
    snap = kb_stats.kb_snapshot(tmp_path)
    assert snap["curated_facts"] == 1 and snap["raw_backlog"] == 1
    assert snap["open_contradictions"] == 1
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd server/gateway && .venv/bin/python -m pytest test_kb_stats.py -v`
Expected: FAIL (counts read old `curated/`/`raw/`).

- [ ] **Step 3: Implement**

```python
# server/gateway/kb_stats.py
from pathlib import Path
import layout

def fact_counts(repo: Path) -> tuple[int, int]:
    curated = len(layout.concept_files(repo))
    inbox = repo / layout.INBOX
    raw = len([p for p in inbox.glob("*.md")]) if inbox.is_dir() else 0
    return curated, raw

def secretary_behind(curated: int, raw: int) -> bool:
    return bool(raw and (curated == 0 or raw > max(5, curated * 3)))

def _open_contradictions(repo: Path) -> int:
    d = repo / layout.CONTRA
    if not d.is_dir():
        return 0
    return len([p for p in d.glob("*.md")])  # excludes resolved/ (subdir)

def kb_snapshot(repo: Path) -> dict:
    curated, raw = fact_counts(repo)
    return {"curated_facts": curated, "raw_backlog": raw,
            "open_contradictions": _open_contradictions(repo),
            "secretary_behind": secretary_behind(curated, raw)}
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd server/gateway && .venv/bin/python -m pytest test_kb_stats.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add server/gateway/kb_stats.py server/gateway/test_kb_stats.py
git commit -m "feat(kb_stats): count concepts across type-dirs and _inbox backlog"
```

---

## Task 6: Secretary reshape (dir-per-type placement, README+index, _contradictions)

**Files:**
- Modify: `server/gateway/secretary.py`
- Modify: `server/gateway/test_secretary.py`

**Interfaces:**
- Consumes: `layout`, `config` (identities), `agent.run_sync`, `store` helpers, `fts.FtsIndex` (rebuild after a pass).
- Produces (changed):
  - `_concept_files(repo)` → delegates to `layout.concept_files(repo)` (now spans type-dirs, not flat `curated/`).
  - Contradiction dir constants use `layout.CONTRA` / `layout.CONTRA_RESOLVED`.
  - `_allowed_write(path, protected)` — allows writes under any type-dir + `_contradictions/` (not `curated/`).
  - `generate_index(repo)` → writes BOTH `repo/README.md` and `repo/index.md` (identical categorized map grouped by type-dir, with `okf_version`). Renamed conceptually to `generate_maps(repo)`; keep `generate_index` as an alias for test stability.
  - `_represented(repo, raw_rel, target_text)` — unchanged logic; `target_text` now the whole-bundle text via `layout.concept_files`.
  - `run_pass(...)` — after finalize, rebuild the FTS index (`FtsIndex(config.INDEX_DB).rebuild(repo)`), best-effort.
  - The `CURATION_PROMPT` updated: instruct the agent to place each concept into the correct type-dir (`architecture/…reference/`) per its `type`, keep one-fact-per-file, cross-link with file-relative paths, and never write to `_`-prefixed dirs. (Prompt text change; no signature change.)
- Unchanged invariants (must still pass): never-rm, human-wins, represented-before-move, OCC abort, single-flight, one revertable `secretary:` commit, contradiction file/dequeue, resolve keep/replace.

- [ ] **Step 1: Update the failing tests**

Update `test_secretary.py`'s fixtures/assertions from flat `curated/` to type-dirs and `contradictions/`→`_contradictions/`. Add:

```python
# additions/updates to server/gateway/test_secretary.py
import layout

def test_generate_maps_writes_readme_and_index(tmp_path):
    import secretary, store
    s = store.GitStore(tmp_path); s.ensure_layout()
    (tmp_path / "decisions" / "d.md").write_text(store.render_md(
        {"type":"Decision","title":"Use systemd timers"}, "body"))
    secretary.generate_index(tmp_path)
    readme = (tmp_path / "README.md").read_text()
    index = (tmp_path / "index.md").read_text()
    assert "Use systemd timers" in readme and "Use systemd timers" in index
    assert "decisions/d.md" in readme  # file-relative link into the type-dir

def test_readme_index_not_treated_as_concepts(tmp_path):
    secretary_files = layout.concept_files(tmp_path)
    assert all(p.name not in {"README.md","index.md"} for p in secretary_files)
```

For the placement invariant, use the existing fake-agent harness: script the fake agent to write a concept into `decisions/` and assert `run_pass` keeps it (allowed) while a write into `_inbox/` is reverted by `enforce_whitelist`.

- [ ] **Step 2: Run to verify it fails**

Run: `cd server/gateway && .venv/bin/python -m pytest test_secretary.py -v`
Expected: FAIL on the map/type-dir cases.

- [ ] **Step 3: Apply the reshape**

Edits against the map:
1. Line 40–41: `CONTRA_DIR = layout.CONTRA`, `CONTRA_RESOLVED = layout.CONTRA_RESOLVED`.
2. Line 468 `_concept_files`: `return layout.concept_files(repo)`.
3. Line 248/251 `_bundle_text`/`open_contradictions`: read from `layout.CONTRA` and concatenate `layout.concept_files`.
4. Line 207 `_allowed_write`: allow when `rel.parts[0] in set(layout.all_type_dirs())` or `rel.parts[0] == layout.CONTRA`, unless protected.
5. Lines 494–517 `generate_index`: rewrite to build one categorized map (heading per type-dir, bulleted `- [title](reldir/file.md) — description`), write to BOTH `repo/"README.md"` and `repo/"index.md"`. Include a top line `<!-- generated by know secretary; do not edit -->` and `okf_version`.
6. Lines 69–139 `CURATION_PROMPT`: add explicit placement rules (type→dir table, `_`-dir prohibition, file-relative cross-links).
7. `_run_pass_locked` finalize (after `validate_links`): `try: fts.FtsIndex(config.INDEX_DB).rebuild(repo) except Exception: pass` and import `fts`, `config`.

- [ ] **Step 4: Run to verify it passes**

Run: `cd server/gateway && .venv/bin/python -m pytest test_secretary.py -v`
Expected: PASS (all safety invariants + new map tests)

- [ ] **Step 5: Commit**

```bash
git add server/gateway/secretary.py server/gateway/test_secretary.py
git commit -m "feat(secretary): dir-per-type placement, README+index maps, _contradictions, FTS rebuild"
```

---

## Task 7: Handlers extraction (keyless dispatch target)

**Files:**
- Create: `server/gateway/handlers.py`
- Test: `server/gateway/test_daemon.py` (created here, exercises Handlers directly)

**Interfaces:**
- Consumes: `store.GitStore`, `fts.FtsIndex`, `kb_stats`, `secretary.contradiction_records`, `secretary.resolve_contradiction`, `config`.
- Produces:
  - `class Handlers` with sync methods (no asyncio; the daemon calls them in a thread):
    - `__init__(self, repo: Path)` — builds `FtsIndex(config.INDEX_DB)`, `GitStore(repo, index=self.index)`; rebuilds index if DB missing.
    - `search(self, query: str, limit: int = 8) -> dict` — `{"query","hits":[...], "curated":K, "raw":M, "empty": bool, "secretary_behind": bool, "note": str}`. `note` carries the empty-brain honesty message when `curated==raw==0`. `disputed` set derived from `secretary.contradiction_records`.
    - `save(self, title, body, type, tags, source, user) -> dict` — `store.save(..., attribution=user)`; then trigger curation via `self._trigger_curation()`.
    - `list(self, filt) -> dict`, `supersede(self, fact_id, by, user) -> dict`, `contradictions(self) -> dict`, `resolve(self, ident, decision, correction, note, user) -> dict`.
    - `_trigger_curation(self) -> None` — `subprocess.run(["systemctl","start","--no-block","know-secretary.service"])`, best-effort (swallow errors; e.g. not-on-systemd in tests when `KNOW_NO_SYSTEMD=1`).

- [ ] **Step 1: Write the failing test**

```python
# server/gateway/test_daemon.py  (Handlers portion)
import os
from pathlib import Path
import handlers, store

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
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd server/gateway && .venv/bin/python -m pytest test_daemon.py -v`
Expected: FAIL (`No module named 'handlers'`).

- [ ] **Step 3: Implement `handlers.py`**

```python
# server/gateway/handlers.py
"""Keyless dispatch target for the daemon. No agent, no key."""
import os
import subprocess
from pathlib import Path

import config
import kb_stats
import secretary
from fts import FtsIndex
from store import GitStore

EMPTY_NOTE = ("The brain is empty — nothing has been captured yet. "
              "Save durable facts with `know save`.")


class Handlers:
    def __init__(self, repo: Path):
        self.repo = Path(repo)
        self.index = FtsIndex(config.INDEX_DB)
        self.store = GitStore(self.repo, index=self.index)
        if not config.INDEX_DB.exists():
            try:
                self.index.rebuild(self.repo)
            except Exception:
                pass

    def _disputed(self) -> set[str]:
        out = set()
        for rec in secretary.contradiction_records(self.repo):
            t = rec.get("target")
            if t:
                out.add(t)
        return out

    def search(self, query: str, limit: int = 8) -> dict:
        curated, raw = kb_stats.fact_counts(self.repo)
        empty = curated == 0 and raw == 0
        hits = [] if empty else self.index.search(query, limit=limit, disputed=self._disputed())
        return {"query": query, "hits": hits, "curated": curated, "raw": raw,
                "empty": empty, "secretary_behind": kb_stats.secretary_behind(curated, raw),
                "note": EMPTY_NOTE if empty else ""}

    def save(self, title, body, type=None, tags=None, source=None, user="anonymous") -> dict:
        res = self.store.save(title, body, type=type, tags=tags, source=source, attribution=user)
        self._trigger_curation()
        return res

    def list(self, filt=None) -> dict:
        return self.store.list(filt)

    def supersede(self, fact_id, by=None, user="anonymous") -> dict:
        return self.store.supersede(fact_id, by=by, attribution=user)

    def contradictions(self) -> dict:
        return {"records": secretary.contradiction_records(self.repo)}

    def resolve(self, ident, decision, correction=None, note=None, user="anonymous") -> dict:
        return secretary.resolve_contradiction(self.repo, ident, decision,
                                               text=correction, note=note, actor=user)

    def _trigger_curation(self) -> None:
        if os.environ.get("KNOW_NO_SYSTEMD") == "1":
            return
        try:
            subprocess.run(["systemctl", "start", "--no-block", "know-secretary.service"],
                           check=False, capture_output=True, timeout=5)
        except Exception:
            pass
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd server/gateway && .venv/bin/python -m pytest test_daemon.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add server/gateway/handlers.py server/gateway/test_daemon.py
git commit -m "feat(handlers): keyless dispatch target with FTS search + curation trigger"
```

---

## Task 8: The Unix-socket daemon

**Files:**
- Create: `server/gateway/daemon.py`
- Modify: `server/gateway/test_daemon.py` (add socket round-trip)

**Interfaces:**
- Consumes: `handlers.Handlers`, `config.SOCKET_PATH`, `config.KB_REPO`.
- Produces:
  - Wire protocol: newline-delimited JSON. Request `{"op": "<verb>", ...args}`; response `{"ok": true, "result": {...}}` or `{"ok": false, "error": "..."}`. One request/response per connection.
  - `dispatch(handlers, req: dict) -> dict` — pure function mapping a request to a response dict (unit-testable without a socket). Verbs: `search`, `save`, `list`, `supersede`, `contradictions`, `resolve`, `ping`.
  - `serve(socket_path: Path, repo: Path) -> None` — binds a `SOCK_STREAM` unix socket (unlink stale, `0o600`), accepts connections, calls `dispatch` in a worker thread, writes the JSON response.
  - `main(argv=None) -> int` — entrypoint used by `know.service` (`python -m daemon`).

- [ ] **Step 1: Write the failing test**

```python
# additions to server/gateway/test_daemon.py
import json, socket, threading, time
import daemon, handlers

def test_dispatch_pure(tmp_path):
    import os; os.environ["KNOW_NO_SYSTEMD"] = "1"
    h = handlers.Handlers(tmp_path); h.store.ensure_layout()
    assert daemon.dispatch(h, {"op": "ping"})["ok"] is True
    r = daemon.dispatch(h, {"op": "save", "title": "T", "body": "some body",
                            "type": "Fact", "user": "joe@acme"})
    assert r["ok"] and r["result"]["status"] == "saved"
    s = daemon.dispatch(h, {"op": "search", "query": "some body"})
    assert s["ok"] and s["result"]["hits"][0]["title"] == "T"

def test_dispatch_unknown_op(tmp_path):
    import os; os.environ["KNOW_NO_SYSTEMD"] = "1"
    h = handlers.Handlers(tmp_path); h.store.ensure_layout()
    r = daemon.dispatch(h, {"op": "nope"})
    assert r["ok"] is False and "unknown" in r["error"].lower()

def test_socket_roundtrip(tmp_path):
    import os; os.environ["KNOW_NO_SYSTEMD"] = "1"
    sock = tmp_path / "know.sock"
    t = threading.Thread(target=daemon.serve, args=(sock, tmp_path), daemon=True)
    t.start()
    for _ in range(50):
        if sock.exists(): break
        time.sleep(0.02)
    c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); c.connect(str(sock))
    c.sendall((json.dumps({"op": "ping"}) + "\n").encode())
    buf = b""
    while not buf.endswith(b"\n"):
        buf += c.recv(4096)
    assert json.loads(buf)["ok"] is True
    c.close()
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd server/gateway && .venv/bin/python -m pytest test_daemon.py -v`
Expected: FAIL (`No module named 'daemon'`).

- [ ] **Step 3: Implement `daemon.py`**

```python
# server/gateway/daemon.py
"""Keyless Unix-socket JSON-line server. The on-box front door for the CLI."""
import json
import os
import socket
import threading
from pathlib import Path

import config
from handlers import Handlers

_VERBS = {"search", "save", "list", "supersede", "contradictions", "resolve"}


def dispatch(h: Handlers, req: dict) -> dict:
    op = req.get("op")
    try:
        if op == "ping":
            return {"ok": True, "result": {"pong": True}}
        if op not in _VERBS:
            return {"ok": False, "error": f"unknown op: {op!r}"}
        args = {k: v for k, v in req.items() if k != "op"}
        result = getattr(h, op)(**args)
        return {"ok": True, "result": result}
    except TypeError as e:
        return {"ok": False, "error": f"bad args for {op}: {e}"}
    except Exception as e:  # surfaced to the CLI as a visible error
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


def _handle(conn: socket.socket, h: Handlers) -> None:
    try:
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = conn.recv(4096)
            if not chunk:
                break
            buf += chunk
        if not buf.strip():
            return
        req = json.loads(buf)
        resp = dispatch(h, req)
        conn.sendall((json.dumps(resp) + "\n").encode())
    except Exception as e:
        try:
            conn.sendall((json.dumps({"ok": False, "error": str(e)}) + "\n").encode())
        except Exception:
            pass
    finally:
        conn.close()


def serve(socket_path: Path, repo: Path) -> None:
    socket_path = Path(socket_path)
    socket_path.parent.mkdir(parents=True, exist_ok=True)
    if socket_path.exists():
        socket_path.unlink()
    h = Handlers(repo)
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(socket_path))
    os.chmod(socket_path, 0o600)
    srv.listen(16)
    while True:
        conn, _ = srv.accept()
        threading.Thread(target=_handle, args=(conn, h), daemon=True).start()


def main(argv=None) -> int:
    serve(config.SOCKET_PATH, config.KB_REPO)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd server/gateway && .venv/bin/python -m pytest test_daemon.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add server/gateway/daemon.py server/gateway/test_daemon.py
git commit -m "feat(daemon): keyless Unix-socket JSON-line server"
```

---

## Task 9: The CLI (single-file zipapp source)

**Files:**
- Create: `server/cli/know_cli.py`
- Create: `server/cli/pyproject.toml`
- Test: `server/cli/test_know_cli.py`

**Interfaces:**
- Consumes: the daemon wire protocol (newline-delimited JSON over `SOCKET_PATH`).
- Produces:
  - `know_cli.main(argv: list[str]) -> int`. Subcommands: `search <query>`, `save <title> [--body -|<text>] [--type T] [--tags a,b] [--source s]`, `list [filter]`, `supersede <id> [--by id]`, `contradictions`, `resolve <id> <keep|replace> [--correction text] [--note text]`, `setup` (pings the socket, prints status).
  - `_request(payload: dict, socket_path: str) -> dict` — connect, send one JSON line, read one JSON line.
  - User attribution resolved by `_resolve_user(args_user)` mirroring `config.resolve_user` precedence (the CLI is standalone; it does NOT import the gateway package — it reimplements the small precedence so the zipapp has no server deps).
  - Human-readable rendering of `search` hits (ranked list with `⚠ disputed` markers, source paths, empty-brain note).
- Env: `KNOW_SOCKET` (default `/run/know/know.sock`), `KNOW_USER`/`KNOW_USER_FILE`.

- [ ] **Step 1: Write the failing test**

```python
# server/cli/test_know_cli.py
import json, socket, threading, time, os
from pathlib import Path
import know_cli

def _fake_daemon(sock_path, responder):
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(sock_path)); srv.listen(4)
    def loop():
        while True:
            conn, _ = srv.accept()
            buf = b""
            while not buf.endswith(b"\n"):
                buf += conn.recv(4096)
            req = json.loads(buf)
            conn.sendall((json.dumps(responder(req)) + "\n").encode()); conn.close()
    threading.Thread(target=loop, daemon=True).start()
    return srv

def test_search_renders_hits(tmp_path, capsys, monkeypatch):
    sock = tmp_path / "s.sock"
    _fake_daemon(sock, lambda req: {"ok": True, "result": {
        "query": req.get("query"), "empty": False, "secretary_behind": False, "note": "",
        "curated": 1, "raw": 0,
        "hits": [{"path":"runbooks/x.md","title":"X","type":"Runbook","score":-1.0,
                  "snippet":"…", "disputed": True}]}})
    monkeypatch.setenv("KNOW_SOCKET", str(sock))
    rc = know_cli.main(["search", "payments", "retry"])
    out = capsys.readouterr().out
    assert rc == 0 and "runbooks/x.md" in out and "disputed" in out.lower()

def test_save_sends_user(tmp_path, monkeypatch):
    sock = tmp_path / "s.sock"; seen = {}
    def responder(req):
        seen.update(req); return {"ok": True, "result": {"status":"saved","id":"ab","title":"T","path":"_inbox/t-ab.md"}}
    _fake_daemon(sock, responder)
    monkeypatch.setenv("KNOW_SOCKET", str(sock)); monkeypatch.setenv("KNOW_USER", "joe@acme")
    rc = know_cli.main(["save", "T", "--body", "some body", "--type", "Fact"])
    time.sleep(0.05)
    assert rc == 0 and seen["user"] == "joe@acme" and seen["op"] == "save"
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd server/cli && python -m pytest test_know_cli.py -v`
Expected: FAIL (`No module named 'know_cli'`).

- [ ] **Step 3: Implement `know_cli.py`** (stdlib-only, no gateway imports)

```python
# server/cli/know_cli.py
"""know — thin CLI client for the on-box brain daemon. Stdlib only; single-file zipapp."""
import argparse
import json
import os
import socket
import sys
from pathlib import Path

DEFAULT_SOCKET = "/run/know/know.sock"


def _resolve_user(cli_user):
    if cli_user:
        return cli_user.strip()
    for env in ("KNOW_USER",):
        v = os.environ.get(env, "").strip()
        if v:
            return v
    path = os.environ.get("KNOW_USER_FILE", "").strip()
    if path:
        try:
            v = Path(os.path.expandvars(path)).read_text().strip()
            if v:
                return v
        except OSError:
            pass
    return os.environ.get("USER", "").strip() or "anonymous"


def _request(payload, socket_path):
    c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        c.connect(socket_path)
    except OSError as e:
        return {"ok": False, "error": f"cannot reach know daemon at {socket_path}: {e}"}
    try:
        c.sendall((json.dumps(payload) + "\n").encode())
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = c.recv(4096)
            if not chunk:
                break
            buf += chunk
        return json.loads(buf) if buf.strip() else {"ok": False, "error": "empty response"}
    finally:
        c.close()


def _render_search(res):
    if res.get("empty"):
        print(res.get("note") or "The brain is empty.")
        return
    hits = res.get("hits") or []
    if not hits:
        print(f"No matches. ({res.get('curated',0)} curated / {res.get('raw',0)} in inbox)")
        return
    for h in hits:
        flag = "  ⚠ disputed" if h.get("disputed") else ""
        print(f"- {h['title']}  [{h.get('type','')}]  {h['path']}{flag}")
        if h.get("snippet"):
            print(f"    {h['snippet']}")
    if res.get("secretary_behind"):
        print("\n(note: the inbox is ahead of curation — some facts may not be organized yet)")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    sock = os.environ.get("KNOW_SOCKET", DEFAULT_SOCKET)
    p = argparse.ArgumentParser(prog="know")
    p.add_argument("--user")
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("search"); sp.add_argument("query", nargs="+")
    ss = sub.add_parser("save"); ss.add_argument("title"); ss.add_argument("--body", default="-")
    ss.add_argument("--type"); ss.add_argument("--tags"); ss.add_argument("--source")
    sl = sub.add_parser("list"); sl.add_argument("filter", nargs="?")
    su = sub.add_parser("supersede"); su.add_argument("id"); su.add_argument("--by")
    sub.add_parser("contradictions")
    sr = sub.add_parser("resolve"); sr.add_argument("id"); sr.add_argument("decision", choices=["keep","replace"])
    sr.add_argument("--correction"); sr.add_argument("--note")
    sub.add_parser("setup")
    a = p.parse_args(argv)
    user = _resolve_user(a.user)

    if a.cmd == "setup":
        r = _request({"op": "ping"}, sock)
        print("know: connected" if r.get("ok") else f"know: NOT connected ({r.get('error')})")
        return 0 if r.get("ok") else 1
    if a.cmd == "search":
        r = _request({"op": "search", "query": " ".join(a.query)}, sock)
    elif a.cmd == "save":
        body = sys.stdin.read() if a.body == "-" and not sys.stdin.isatty() else (a.body if a.body != "-" else "")
        tags = [t.strip() for t in a.tags.split(",")] if a.tags else None
        r = _request({"op": "save", "title": a.title, "body": body, "type": a.type,
                      "tags": tags, "source": a.source, "user": user}, sock)
    elif a.cmd == "list":
        r = _request({"op": "list", "filt": a.filter}, sock)
    elif a.cmd == "supersede":
        r = _request({"op": "supersede", "fact_id": a.id, "by": a.by, "user": user}, sock)
    elif a.cmd == "contradictions":
        r = _request({"op": "contradictions"}, sock)
    elif a.cmd == "resolve":
        r = _request({"op": "resolve", "ident": a.id, "decision": a.decision,
                      "correction": a.correction, "note": a.note, "user": user}, sock)
    else:
        p.error("unknown command")

    if not r.get("ok"):
        print(f"know error: {r.get('error')}", file=sys.stderr)
        return 1
    if a.cmd == "search":
        _render_search(r["result"])
    else:
        print(json.dumps(r["result"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

```toml
# server/cli/pyproject.toml
[project]
name = "know-cli"
version = "0.1.0"
description = "know on-box CLI"
requires-python = ">=3.11"

[tool.shiv]
console_script = "know"
entry_point = "know_cli:main"
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd server/cli && python -m pytest test_know_cli.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add server/cli/know_cli.py server/cli/pyproject.toml server/cli/test_know_cli.py
git commit -m "feat(cli): single-file know CLI (stdlib client over the unix socket)"
```

---

## Task 10: Secretary oneshot entrypoint + systemd units

**Files:**
- Create: `server/gateway/secretary_run.py`
- Create: `server/units/know.service`, `server/units/know-secretary.service`, `server/units/know-secretary.timer`, `server/units/know.env.example`
- Test: `server/gateway/test_secretary_run.py`

**Interfaces:**
- Consumes: `secretary.run_pass`, `config.KB_REPO`.
- Produces:
  - `secretary_run.main(argv=None) -> int` — runs `run_pass(config.KB_REPO)`, prints the result dict as JSON, returns `0` on `status in {committed,noop,skipped,deferred}` else `1`. Reads `ANTHROPIC_API_KEY` from the environment (provided by the unit's `EnvironmentFile`); if missing, prints a clear error and returns `2` (so a misconfigured key fails visibly, not silently).

- [ ] **Step 1: Write the failing test**

```python
# server/gateway/test_secretary_run.py
import json
import secretary_run

def test_missing_key_fails_visibly(monkeypatch, capsys, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(secretary_run.config, "KB_REPO", tmp_path)
    rc = secretary_run.main([])
    assert rc == 2
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err

def test_runs_pass_when_key_present(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setattr(secretary_run.config, "KB_REPO", tmp_path)
    monkeypatch.setattr(secretary_run.secretary, "run_pass",
                        lambda repo: {"status": "noop", "summary": "nothing to do"})
    rc = secretary_run.main([])
    assert rc == 0
    assert json.loads(capsys.readouterr().out)["status"] == "noop"
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd server/gateway && .venv/bin/python -m pytest test_secretary_run.py -v`
Expected: FAIL (`No module named 'secretary_run'`).

- [ ] **Step 3: Implement `secretary_run.py` + units**

```python
# server/gateway/secretary_run.py
"""Oneshot entrypoint for the systemd secretary unit. The ONLY keyed process."""
import json
import os
import sys

import config
import secretary


def main(argv=None) -> int:
    if not os.environ.get("ANTHROPIC_API_KEY", "").strip():
        print("secretary: ANTHROPIC_API_KEY is not set (expected from "
              "EnvironmentFile=/etc/know/know.env)", file=sys.stderr)
        return 2
    res = secretary.run_pass(config.KB_REPO)
    print(json.dumps(res, default=str))
    return 0 if res.get("status") in {"committed", "noop", "skipped", "deferred"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
```

```ini
# server/units/know.service
[Unit]
Description=know brain daemon (keyless, unix socket)
After=network-online.target

[Service]
Type=simple
WorkingDirectory=/opt/know
Environment=KNOW_KB_REPO=/root/know-kb
ExecStart=/opt/know/.venv/bin/python -m daemon
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
```

```ini
# server/units/know-secretary.service
[Unit]
Description=know secretary (curation pass; the only keyed unit)

[Service]
Type=oneshot
WorkingDirectory=/opt/know
Environment=KNOW_KB_REPO=/root/know-kb
EnvironmentFile=/etc/know/know.env
ExecStart=/opt/know/.venv/bin/python -m secretary_run
```

```ini
# server/units/know-secretary.timer
[Unit]
Description=know secretary periodic curation

[Timer]
OnBootSec=10min
OnUnitActiveSec=1h
Persistent=true

[Install]
WantedBy=timers.target
```

```bash
# server/units/know.env.example  (installed to /etc/know/know.env, mode 0600)
# The ONLY place the API key lives. Read only by know-secretary.service.
ANTHROPIC_API_KEY=sk-ant-REPLACE-ME
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd server/gateway && .venv/bin/python -m pytest test_secretary_run.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add server/gateway/secretary_run.py server/gateway/test_secretary_run.py server/units/
git commit -m "feat(secretary): oneshot entrypoint + systemd units (key scoped to secretary)"
```

---

## Task 11: Skill + managed-settings fragment + kb-template methodology

**Files:**
- Create: `server/skill/SKILL.md`
- Create: `server/etc/managed-settings-50-know.json`
- Rewrite: `server/kb-template/CLAUDE.md`

**Interfaces:** none (static assets). The installer places these (Task 13).

- [ ] **Step 1: Write `server/skill/SKILL.md`**

```markdown
---
name: know
description: Use when a question is about what THIS team/project has already decided, learned, or documented — recall from the shared team brain — or when a durable team fact was just established and should be saved. Not for general knowledge.
---

# know — the team brain on this box

This box has a shared team brain: a git repo of one-fact-per-file markdown, organized by
type (architecture / conventions / decisions / gotchas / runbooks / reference). A CLI at
`/usr/local/bin/know` talks to a local daemon. You never need a URL, token, or setup.

## Recall (answer "what does the team know about X?")

1. Run: `know search <words>` — returns ranked hits with their file paths, and flags any
   `⚠ disputed` fact.
2. Read the top hit files (they are plain markdown on disk) and synthesize an answer.
   Cite the file paths. If a hit is flagged disputed, say so.
3. If `know search` returns nothing, say the brain doesn't have it — don't invent.

## Capture (a durable team fact was just established)

Run: `know save "<title>" --body "<the fact, self-contained>" --type <Decision|Convention|Gotcha|Runbook|Architecture|Reference>`

Save only durable, reusable team knowledge (a decision, a convention, a gotcha, a runbook
step) — not transient chat. Attribution is automatic (your session identity). The secretary
organizes, dedupes, and cross-links captures automatically; you don't place files yourself.

## Other verbs

- `know contradictions` — list open disputes; `know resolve <id> keep|replace` to settle one.
- `know list` — inventory; `know setup` — confirm the daemon is reachable.
```

- [ ] **Step 2: Write the managed-settings fragment**

```json
// server/etc/managed-settings-50-know.json
{
  "permissions": {
    "allow": ["Bash(/usr/local/bin/know:*)"]
  }
}
```

- [ ] **Step 3: Rewrite `server/kb-template/CLAUDE.md`** for dir-per-type

Replace the current flat-`curated/` methodology with the dir-per-type one. Required headings and content:
- `# Team knowledge base — methodology` — intro: repo root IS the OKF bundle; one fact per file; `README.md`/`index.md` are generated maps, never hand-edit.
- `## Layout` — the six type-dirs (with the OKF `type` each maps to) + the `_`-prefixed internal dirs (`_inbox/`, `_superseded/`, `_contradictions/`).
- `## Type-dirs` — the editable list a team may extend (this list is authoritative for placement).
- `## How a fact is written` — OKF frontmatter (`type` required; `title`/`description`/`tags`/`timestamp` + `author`/`source`/`id`), one-fact-per-file, self-contained, no secrets.
- `## Cross-linking` — file-relative links (never absolute), only to existing concepts, one link per mention, none in headings/code.
- `## Editing directly (power user)` — clone, edit, commit as yourself; the secretary treats human commits as authoritative (human-wins) and files a contradiction rather than clobbering.
- `## How the secretary curates` — places `_inbox` captures into type-dirs, dedupes, cross-links, files contradictions, regenerates README+index, never deletes (moves to `_superseded/`).

- [ ] **Step 4: Verify assets are well-formed**

Run: `cd server && python3 -c "import json; json.load(open('etc/managed-settings-50-know.json')); print('ok')"`
Expected: `ok`
Run: `head -3 skill/SKILL.md` — Expected: shows the YAML frontmatter with `name: know`.

- [ ] **Step 5: Commit**

```bash
git add server/skill/SKILL.md server/etc/managed-settings-50-know.json server/kb-template/CLAUDE.md
git commit -m "feat: session skill, Bash-allow fragment, dir-per-type methodology"
```

---

## Task 12: Delete remote-era code + fix imports

**Files:**
- Delete: `server/gateway/mcp_endpoint.py`, `test_mcp_endpoint.py`, `app.py`, `recall.py`, `test_recall.py`, `wake.py`, `test_wake.py`, `test_viewer.py`, `viewer/` (whole dir)
- Delete: `server/know-gateway.service.example`
- Modify: `server/gateway/test_app.py` — remove viewer/healthz-HTTP cases; keep nothing that imports `app`/`mcp_endpoint` (delete the file if fully obsolete).

**Interfaces:** none produced. Goal: the full gateway suite is green again with only the new architecture.

- [ ] **Step 1: Delete the files**

```bash
cd server/gateway
git rm mcp_endpoint.py test_mcp_endpoint.py app.py recall.py test_recall.py wake.py test_wake.py test_viewer.py test_app.py
git rm -r viewer
cd ..
git rm know-gateway.service.example
```

- [ ] **Step 2: Grep for dangling references**

Run: `cd server/gateway && grep -rEn "import (app|mcp_endpoint|recall|wake|viewer)|from (app|mcp_endpoint|recall|wake|viewer)" . ; echo "exit:$?"`
Expected: no matches (grep exit 1). If any remain (e.g. a leftover import in a kept test), remove them.

- [ ] **Step 3: Run the full gateway suite**

Run: `cd server/gateway && .venv/bin/python -m pytest -v`
Expected: PASS — the suite now covers `test_layout`, `test_config`, `test_fts`, `test_store`, `test_kb_stats`, `test_secretary`, `test_daemon`, `test_secretary_run`, `test_scrub`, `test_boot_check`.

- [ ] **Step 4: Confirm no secret/viewer/wake symbols survive**

Run: `cd server/gateway && grep -rEn "SECRET|PUBLIC_URL|generate_html|def wake" . ; echo "exit:$?"`
Expected: no matches.

- [ ] **Step 5: Commit**

```bash
git add -A
git commit -m "refactor: delete MCP-HTTP transport, viewer, wake, recall agent, old app"
```

---

## Task 13: Installer rewrite

**Files:**
- Rewrite: `server/install-know.sh`
- Modify: `server/test-install-know.sh` (keep the KB/remote seam; drop secret/sprite assertions)

**Interfaces:** the installer is the box bootstrap. It must be idempotent and honor `--name`, `--remote`/`--no-remote`, `--podclave`.

**What it does (phases), all with absolute paths:**
1. Args: `--name <label>` (default `know`), `--remote <url>` | `--no-remote`, `--podclave`. Derive `KB_REPO=/root/<slug>-kb` (slug of name; default `/root/know-kb`).
2. Preflight: require `python3 git openssl` (no `sprite-env`). Create `/opt/know`, `/etc/know`, `/run/know`.
3. Deploy gateway: `cp server/gateway/*.py server/gateway/requirements.txt /opt/know/`; create `/opt/know/.venv`; `pip install -r requirements.txt shiv`.
4. Build + install CLI: `shiv -o /usr/local/bin/know -e know_cli:main --site-packages server/cli` (or `shiv` from `server/cli/pyproject.toml`); `chmod 755`.
5. KB setup: seed (`ensure_layout` via `/opt/know/.venv/bin/python -c "import store,fts,config; s=store.GitStore(config.KB_REPO); s.ensure_layout()"`, copy `kb-template/CLAUDE.md`, generate initial README/index, first commit as `know-capture`) or clone from `--remote`; wire `mirror` remote; verify push.
6. Write `/etc/know/config` (`KNOW_KB_REPO`, model pin; `--podclave` adds `KNOW_USER_FILE=$HOME/.podclave/user-email`). The units read `KNOW_KB_REPO` via `Environment=` — regenerate the two unit files with the resolved KB path.
7. Place the API key file `/etc/know/know.env` (prompt if absent; `chmod 600`).
8. Install units: `cp server/units/know*.{service,timer} /etc/systemd/system/`; `systemctl daemon-reload`; `systemctl enable --now know.service know-secretary.timer`.
9. Install skill: `mkdir -p /root/.claude/skills/know && cp server/skill/SKILL.md /root/.claude/skills/know/`.
10. Session allowlist (Task 14 verifies the adapter): `mkdir -p /etc/claude-code/managed-settings.d && cp server/etc/managed-settings-50-know.json /etc/claude-code/managed-settings.d/50-know.json`.
11. Smoke: `know save` a canary via the socket, `know search` it, `know supersede` it; print an onboarding card (KB path, socket, "browse on GitHub: <remote>", how to open a session).

- [ ] **Step 1: Write the installer** (bash; each phase a function; `set -euo pipefail`). Reuse the current `resolve_remote`/`_seed_kb`/`_wire_mirror`/`_guided_deploy_key` logic (map lines 57–223) with paths swapped to absolute and the secret/sprite/viewer phases removed.

- [ ] **Step 2: Update `test-install-know.sh`** to exercise the `KNOW_SETUP_TEST` seam (KB seed/adopt/remote) with the new layout dirs; drop secret-mint and sprite-public assertions.

- [ ] **Step 3: Run the installer test**

Run: `cd server && KNOW_SETUP_TEST=1 bash test-install-know.sh`
Expected: PASS (KB seeded with type-dirs + `_inbox`; remote resolve/adopt paths covered).

- [ ] **Step 4: Shellcheck**

Run: `shellcheck server/install-know.sh || true` — fix any error-level findings.

- [ ] **Step 5: Commit**

```bash
git add server/install-know.sh server/test-install-know.sh
git commit -m "feat(installer): on-box bootstrap — daemon, CLI, units, skill, allowlist; no secret/sprite"
```

---

## Task 14: ACP allowlist verification spike + fallback wiring

**Files:**
- Create: `docs/notes/2026-07-21-acp-managed-settings-check.md` (findings)
- Possibly modify: `server/install-know.sh` (fallback path)

**Interfaces:** none. This resolves the one empirical unknown from spec §11: does `claude-agent-acp` honor `/etc/claude-code/managed-settings.d/*`?

- [ ] **Step 1: Verify empirically** — with the fragment installed (Task 13 step 10), open a Lab ACP session and confirm `know search x` runs without a permission prompt. Record the result (Claude Code version, adapter version) in the notes file.

- [ ] **Step 2: If honored** — no code change; note "confirmed" and that the installer step is sufficient.

- [ ] **Step 3: If NOT honored** — fold in the fallback within this PR (no followup): the installer prints a clear instruction that sessions will prompt once per user, and open a targeted podclave ask (link it in the notes) to add `Bash(/usr/local/bin/know:*)` to the enforced session-home settings baseline (`apply_settings_policy`). Do not block the release on it.

- [ ] **Step 4: Commit**

```bash
git add docs/notes/2026-07-21-acp-managed-settings-check.md server/install-know.sh
git commit -m "test: verify ACP honors managed-settings allowlist; wire fallback"
```

---

## Task 15: Delete client plugin + org overlay + regenerate docs

**Files:**
- Delete: `client-plugin/` (whole dir), `.claude-plugin/marketplace.json`, `examples/managed/` (whole dir), `server/test-managed-overlay.sh`, `know-architecture.svg`
- Rewrite: `README.md`, `docs/DEVELOPING.md`

- [ ] **Step 1: Delete**

```bash
git rm -r client-plugin examples/managed
git rm .claude-plugin/marketplace.json server/test-managed-overlay.sh know-architecture.svg
```

- [ ] **Step 2: Rewrite `README.md`** — new narrative: on-box team brain for shared boxes; install with `install-know.sh`; use via the skill + `know` CLI in any session; browse on GitHub; backup/restore via the git remote; the secretary; security (loopback socket, key scoped to the secretary unit, attribution self-asserted). Remove all Connect/plugin/claude.ai/viewer/managed-overlay/wake sections.

- [ ] **Step 3: Rewrite `docs/DEVELOPING.md`** — new pieces map (layout, fts, daemon, handlers, secretary, secretary_run, cli, units); the secretary safety model section is preserved (update `curated/`→type-dirs, `contradictions/`→`_contradictions/`, add the FTS-rebuild step); update the test list; note the keyless-daemon / keyed-secretary split.

- [ ] **Step 4: Verify no dangling references**

Run: `grep -rEn "know:recall|/mcp/|capability URL|sprite-env|wake\.py|viewer/<secret>|managed-mcp|nudge" README.md docs/DEVELOPING.md ; echo "exit:$?"`
Expected: no matches.

- [ ] **Step 5: Commit**

```bash
git add -A
git commit -m "docs: delete plugin+overlay, rewrite README/DEVELOPING for on-box model"
```

---

## Task 16: Full-suite green + acceptance smoke

**Files:** none (verification), fold in fixes as commits if anything fails.

- [ ] **Step 1: Run the full gateway suite**

Run: `cd server/gateway && .venv/bin/python -m pytest -v`
Expected: PASS, no skips of core invariants.

- [ ] **Step 2: Run the CLI suite**

Run: `cd server/cli && python -m pytest -v`
Expected: PASS.

- [ ] **Step 3: Run the installer seam test**

Run: `cd server && KNOW_SETUP_TEST=1 bash test-install-know.sh`
Expected: PASS.

- [ ] **Step 4: End-to-end acceptance (on a real box or a scratch dir)** — seed a KB, start the daemon against it, then exercise the spec §13 acceptance test: `know save` a fact (attributed to `KNOW_USER`), `know search` finds it ranked #1, plant a contradiction and confirm `know search` flags it disputed, run `secretary_run` with a key and confirm it curates + regenerates README/index. Record the transcript in `docs/notes/`.

- [ ] **Step 5: Commit any fold-in fixes + push**

```bash
git add -A
git commit -m "test: full-suite green + acceptance smoke for on-box refactor"
git push
```

---

## Self-Review (completed during authoring)

- **Spec coverage:** §3 architecture → Tasks 7/8 (daemon), 9 (CLI), 10 (units/secretary entry), 6 (secretary). §4 identity → Task 2 + CLI 9. §5 layout → Tasks 1/4/6. §6 recall FTS-only → Tasks 3/7 (no `know ask` built — matches out-of-scope). §7 preserved invariants → Task 6 keeps `test_secretary.py` green. §8 deletions → Tasks 12/15. §9 paths → Global Constraints + Tasks 10/13. §10 installer → Task 13. §11 allowlist → Tasks 11/13/14. §13 acceptance → Task 16.
- **Placeholder scan:** no "TBD"/"handle errors" — reshape tasks (4/6/13) cite exact map line numbers and show the load-bearing code; large-file edits are described as precise transformations rather than reproducing 700 lines, which is the intended granularity for modifying existing files.
- **Type consistency:** `Handlers.search` returns `{hits,curated,raw,empty,secretary_behind,note}` (Task 7) consumed identically by `daemon.dispatch` (Task 8) and `_render_search` (Task 9); `resolve_user` precedence identical in `config` (Task 2) and `know_cli` (Task 9, reimplemented deliberately — no gateway import); `generate_index` retained as alias (Task 6) so `test_secretary` references stay valid.
