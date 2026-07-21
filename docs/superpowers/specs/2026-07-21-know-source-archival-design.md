# know: source-doc archival + meeting ingestion — design

**Goal:** Let a team archive raw source documents (meeting transcripts, PRDs, ADRs)
in the brain as first-class, provenance-linkable, searchable-as-fallback artifacts —
so "file this meeting" reliably archives the transcript and captures the durable facts
extracted from it.

**Status:** approved design, ready for implementation planning.

**Base:** `origin/main` @ `39cefb9` (the shared-box refactor, merged as PR #10 after the
history rewrite). New work lands as one PR on branch `know-source-archival`.

---

## Global Constraints

These bind every task in the resulting plan.

- **Privacy.** Every shipped artifact — this spec, code, tests, `SKILL.md`,
  `kb-template/CLAUDE.md`, and all frontmatter/example snippets — uses only neutral,
  invented names: generic people (`alice`, `dana`), generic topics ("Q3 billing sync"),
  and a neutral provider placeholder (`notes`). **No** client, project, personal, or
  real-vendor names, and no real meeting content. "Podclave" is allowed (it is the
  author's own). Do not put real third-party product/vendor names in
  shipped files.
- **Delivery.** ONE PR, segmented by commits, no followups. Anything found mid-flight is
  folded in as a commit, not deferred.
- **No new dependencies.** Gateway stays on its current deps (`pyyaml`); the CLI stays
  stdlib-only, single-file zipapp, socket-client-only (it never writes files directly).
- **Back-compat of existing contracts.** `FtsIndex.search()` keeps its current signature
  and return shape; `handlers.search()` keeps `hits` for concepts (adds a new key). The
  existing gateway + CLI + installer suites stay green.
- **Reuse, don't fork.** Source docs are rendered with the existing `store.render_md`,
  committed with the existing `store.commit`/`push_mirror`, and indexed with the existing
  `FtsIndex` — no parallel rendering/commit machinery.

---

## Architecture

Three pieces, small blast radius, no change to the concept/curation model:

1. **A new artifact class — the archived source doc.** It lives under `_sources/`, an
   internal `_`-prefixed directory. Because `layout.is_concept()` already excludes
   `_`-dirs, source docs are invisible to concept discovery: never curated, deduped,
   linked, superseded, or listed in the generated maps. A source doc is a *receipt*, not
   a fact.

2. **A `know file` verb (through the daemon)** that does the *mechanical* half of
   ingestion — normalize frontmatter, write to a stable path, commit, index, back up.
   The *smart* half (reading the transcript, titling it, deciding the date, and
   extracting durable facts) stays with the agent and is driven by `SKILL.md`. The verb
   goes through the daemon because the daemon is the repo's serialized, identity-aware git
   writer; its write-lock is what keeps "file this meeting" from racing the secretary or
   another teammate's `save` on a shared box.

3. **A second FTS scope** so source docs are searchable as a below-the-fold fallback,
   ranked *independently* of curated facts (its own term statistics, so a long transcript
   can't skew concept ranking or masquerade as a curated fact).

Data flow when a teammate pastes a transcript and says "file this meeting":

```
agent (smart)                     daemon (mechanical, serialized)
  reads + titles transcript
  know file --kind meeting ... --body -  ─────►  Handlers.file()
                                                   └─ GitStore.file_source(): write
                                                      _sources/<kind>-<source>-<id>.md,
                                                      commit, push_mirror, index sources row
  ◄──────────────────────────────────────────────  { path: "_sources/meeting-notes-…md" }
  extracts N durable facts
  for each: know save "<fact>" --source _sources/meeting-notes-…md  ─►  Handlers.save() (inbox)
                                                   secretary later curates the inbox facts,
                                                   preserving their `source:` link
```

Archive and extraction are two independent steps, so "archive-only" (a PRD for the
record, no facts worth extracting) is just step 1 with no step 2 — no special-casing.

---

## Components

### 1. `layout.py` — declare the sources dir

- New constant `SOURCES = "_sources"`.
- New helper `source_files(repo) -> list[Path]`: `sorted((repo / SOURCES).glob("*.md"))`
  (flat; one dir). Returns `[]` if the dir is absent.
- `is_concept()` is unchanged — it already returns `False` for any `_`-prefixed dir, so
  source docs are excluded from concepts with no edit. (A test pins this.)
- `SOURCES` is added to the dirs created by `GitStore.ensure_layout` (below) and to the
  installer's seeded layout.

### 2. `store.py` — `GitStore.file_source(...)`

New method, sibling to `save()`:

```python
def file_source(self, title, body, kind="doc", source="pasted",
                id=None, date=None, attribution="unknown") -> dict
```

Behavior:
- `ensure_layout()`; `scrub()` title and body (secrets backstop, same as `save`); reject
  empty body with `ValueError` (same as `save`).
- **Stable id (folds in gap #1):** if `id` is falsy, derive a deterministic one from
  date + title so re-filing a *pasted* source (which has no external id) collides and
  overwrites instead of duplicating: `id = f"{date}-{_slug(title)}"` when `date` is set,
  else `_slug(title)`. The agent still passes the MCP's external id when it has one; this
  is the robust default when it doesn't.
- Filename is a pure function of stable inputs so re-filing overwrites in place:
  `rel = f"{layout.SOURCES}/{_slug(kind)}-{_slug(source)}-{_slug(id)}.md"`.
- Frontmatter is built as a normal meta dict and rendered with the existing
  `store.render_md` (no new renderer). It reuses existing frontmatter keys where they fit
  and adds two OKF-extension keys (`render_md` preserves unknown keys):

  ```yaml
  ---
  type: Source              # marks it raw, not a curated concept
  title: Q3 billing sync
  timestamp: '2026-07-21T15:00:00Z'   # filed_at (reuses the concept key)
  author: alice                        # filed_by  (reuses the concept key)
  source: notes                        # provider/origin
  id: 2026-07-20-billing-sync          # stable id: external id, or derived slug
  kind: meeting                        # extension
  date: '2026-07-20'                   # extension: when it happened
  ---
  <transcript / doc body, verbatim>
  ```
  The body is stored **verbatim** — the verb never rewrites prose (lossy, and the agent
  already did the smart part).
- Commit with `CAPTURE_IDENTITY` (bot), same as `save` — a daemon write is a
  capture-class action, and the filer is recorded in frontmatter `author` + the commit
  message (`file: <title> [<attribution>]`). Source docs are never curated, so git
  authorship is audit-only for them and human-wins classification does not apply.
- `push_mirror()` (best-effort backup, same as `save`).
- If `self.index`, index the sources row (see FTS below). Does **not** trigger curation.
- Return `{"status": "filed", "path": rel, "id": id, "title": title, "kind": kind}`.

Add `type` value `Source` is a plain string; no `TYPE_DIRS` entry (source docs never live
in a type-dir).

### 3. `fts.py` — a second table for sources

A **separate** table (not a `scope` column on `concepts`) gives each scope its own bm25
term statistics, and carries the appendix's label fields as UNINDEXED columns so the
daemon can supply them directly (the CLI is a thin socket client and never reads files):

```sql
CREATE VIRTUAL TABLE IF NOT EXISTS sources USING fts5(
  path UNINDEXED, title, kind UNINDEXED, source UNINDEXED, date UNINDEXED, body);
```

- Only `title` and `body` are indexed (searchable); `kind`/`source`/`date` ride along
  UNINDEXED purely to render the appendix label. `body` is column index **5**, so
  `snippet(sources, 5, …)` (contrast the concepts table, where body is column 4).
- New `_source_row(repo, path)`: reads frontmatter via `store.parse_md` and returns
  `(rel, title, kind, source, date, body)` — `kind` from `meta["kind"]` (fallback
  `meta["type"]`), `source`/`date` from frontmatter. Distinct from the concept `_row()`
  because the column set differs.
- `rebuild(repo)`:
  - still returns the **concept-scope count** (concepts + inbox) — unchanged contract, so
    existing tests/callers (`handlers`, `secretary_run` logging) are unaffected;
  - additionally clears + repopulates the `sources` table from `layout.source_files(repo)`
    via `_source_row`.
- New `upsert_source(repo, rel_path)`: DELETE-by-path then INSERT via `_source_row`, for
  the `file` write path (idempotent overwrite).
- New `search_sources(query, limit=3) -> list[dict]`: same OR-tokens + bm25 logic as
  `search()` (reuse the quote-strip + empty-match guard), against the `sources` table,
  capped small. Each hit:
  `{"path", "title", "kind", "source", "date", "score", "snippet"}`. No `disputed`
  (sources are never disputed).
- `search()` (concepts) is unchanged.

### 4. `handlers.py` — the `file` op + source hits in search

- `Handlers.search()` adds one key to its return dict:
  `"source_hits": self.index.search_sources(query, limit=3)` (empty list when the brain is
  empty or nothing matches). `hits` (concepts) is unchanged.
- New `Handlers.file(self, title, body, kind="doc", source="pasted", id=None, date=None,
  user="anonymous")`: takes `self._write_lock`, calls
  `self.store.file_source(..., attribution=user)`, returns its result. Does **not** call
  `_trigger_curation()` (sources aren't curated).

### 5. `daemon.py` — dispatch the `file` op

- Route `op == "file"` to `Handlers.file(**args)` in the existing dispatch table, with the
  same non-dict-request guard and error handling as other ops. No protocol change (still
  newline-JSON over the unix socket).

### 6. `cli/know_cli.py` — the `know file` verb + search rendering

- New subparser `file`:
  ```
  know file --kind meeting --source notes --id <id> \
            --title "Q3 billing sync" --date 2026-07-20 --body -
  ```
  - `--title` required; `--body` defaults to `-` (read from stdin, same convention as
    `save`); `--kind` default `doc`; `--source` default `pasted`; `--id`/`--date` optional.
  - Sends `{"op": "file", "title", "body", "kind", "source", "id", "date", "user": user}`.
  - Prints the returned JSON (filed path), same as other write verbs.
- `_render_search()`: after the existing concept hits, if `res.get("source_hits")` is
  non-empty, print an appendix:
  ```
  — also found in raw sources (not curated facts) —
  - Q3 billing sync  [meeting · notes · 2026-07-20]  /root/know-kb/_sources/meeting-notes-….md
      …snippet…
  ```
  Absolute paths (root + rel), same as concept hits. The appendix is omitted entirely when
  there are no source hits.

### 7. `secretary` — no curation change, indexing is free

- The secretary never touches `_sources/` (excluded from `is_concept`), so placement,
  dedupe, linking, superseding, and contradiction-filing all skip it with zero code change.
- The secretary's existing FTS rebuild call (`fts.rebuild` via `config.index_db(repo)`) now
  also repopulates the `sources` table — so a source doc filed off-box (by hand, in a clone)
  becomes searchable on the next pass with no new wiring.
- Generated maps (`README.md`/`index.md`) stay **concept-only**. Source docs are found via
  search, not the map. (No "N sources" footer — omitted for simplicity.)

### 8. Installer — seed `_sources/`

- `install-know.sh`: `_sources/` is created via the gateway's `GitStore.ensure_layout`
  (already the source of truth the installer calls), so the seeded skeleton includes it.
- `test-install-know.sh`: add `_sources` to the seeded-dir assertions (the list currently
  checking `_inbox _superseded _contradictions`).

### 9. Methodology docs

- **`server/skill/SKILL.md`:**
  - Broaden the skill `description` so it triggers on filing sources — e.g. add "…or when
    a teammate wants to **file/archive a meeting, transcript, or document** into the brain."
    (folds in gap #2 — without this, "file this meeting" may never wake the skill).
  - New section "File a source (meeting / doc)":
    1. read the pasted/pulled source, give it a real title and date;
    2. `know file --kind meeting --source notes --id <id> --title "…" --date <d> --body -`
       (pass the meeting MCP's external id as `--id` when you have one; for a pasted doc,
       omit `--id` and the box derives a stable one from date+title so re-filing overwrites);
    3. extract the durable facts and `know save "<fact>" --source <returned path>` for each;
    4. tell the teammate what was filed and how many facts were captured.
  - Recall section: note that a fact's frontmatter `source:` may point at `_sources/…`
    (openable for context), and that `know search` may show a raw-sources appendix — read
    those only if the curated hits didn't answer, and cite them as raw sources, not facts
    (folds in the provenance-surfacing point).
- **`server/kb-template/CLAUDE.md`:** replace the current line-145 convention ("Keep the
  source docs out of the repo. Gitignore or delete your scratch folder…") with the blessed
  archival pattern:
  - On the box: `know file` archives the source under `_sources/`; extracted facts carry a
    real `source:` link back to it.
  - Off-box / power-user (folds in gap #4): `know file` needs the on-box daemon, so in a
    remote clone archive by hand — write `_sources/<kind>-<source>-<id>.md` with the
    frontmatter above and commit as yourself; the box reindexes it on the next pass.
  - State honestly (folds in gap #3): re-filing overwrites the *source doc* idempotently,
    but re-extracted facts re-enter the inbox and rely on the secretary's dedupe (incl.
    paraphrases) to collapse — the same guarantee `save` always had.

---

## Error handling

- Empty body → `ValueError` surfaced as a daemon error (same path as `save`).
- Unreachable daemon → the CLI's existing "cannot reach know daemon" message.
- FTS query with stray quotes / all-stopword → `search_sources` reuses `search`'s
  quote-stripping + empty-match guard (returns `[]`, never crashes) — the existing
  behavior, applied to the second table.
- A malformed source doc on disk (bad frontmatter) → `store.parse_md` already returns `{}`
  meta rather than raising, so rebuild/indexing degrades gracefully.

---

## Testing

- **`layout`:** `source_files` finds `_sources/*.md`; `is_concept` still excludes
  `_sources/…`.
- **`store.file_source`:** writes the correct path + normalized frontmatter (via
  `render_md`); commits as `CAPTURE_IDENTITY` with the filer in frontmatter `author`;
  re-filing the same `kind+source+id` overwrites in place — no duplicate file, exactly one
  new commit; a pasted source with no `id` derives a stable id from date+title and a
  re-file with the same title+date collides (idempotent).
- **`fts`:** a filed source is found by `search_sources`; source hits are capped;
  concept `search()` ranking is unaffected by a keyword-dense transcript (the fairness
  guarantee — assert a real concept still outranks nothing / that sources never appear in
  the concept `hits`); `rebuild` still returns the concept-scope count and also populates
  the sources table.
- **`handlers`/`daemon`:** the `file` op round-trips through the socket, is serialized
  under `_write_lock`, and does not trigger curation; `search()` includes `source_hits`
  and leaves `hits` unchanged.
- **`cli`:** `know file` sends the right payload (kind/source/id/date/body/user);
  `_render_search` prints the sources appendix when `source_hits` is present and omits it
  when empty.
- **`installer` seam:** the seeded layout includes `_sources/`.
- **Full existing suites stay green** (gateway, CLI, installer) — the concept `hits` shape
  and `search()`/`rebuild()` contracts are unchanged.
