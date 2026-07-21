# Acceptance smoke: full-suite verification + keyless end-to-end (Task 16)

**Date:** 2026-07-21
**Resolves:** design spec §13 acceptance test (Task 16 of the `know` shared-box refactor
plan), minus the keyed secretary curation pass and anything that requires a real box.

## 1. Full gateway suite

```
cd server/gateway && .venv/bin/python -m pytest -v
```

**Result: 82 passed, 0 failed** (12 test modules: `test_boot_check`, `test_config`,
`test_daemon`, `test_fts`, `test_kb_stats`, `test_layout`, `test_scrub`, `test_secretary`,
`test_secretary_run`, `test_store` — plus no skips). Full tail of the run:

```
test_boot_check.py::test_version_ok_below_floor_fails PASSED             [  1%]
test_boot_check.py::test_version_ok_at_floor_passes PASSED               [  2%]
test_boot_check.py::test_version_ok_recorded_mismatch_fails PASSED       [  3%]
test_boot_check.py::test_full_check_passes_on_good_runtime PASSED        [  4%]
test_boot_check.py::test_no_rest_auth_surface_remains PASSED             [  6%]
test_config.py::test_paths_default_and_override PASSED                   [  7%]
test_config.py::test_resolve_user_precedence PASSED                      [  8%]
test_config.py::test_no_secret_surface PASSED                            [  9%]
test_daemon.py::test_save_then_search PASSED                             [ 10%]
test_daemon.py::test_search_empty_brain_is_honest PASSED                 [ 12%]
test_daemon.py::test_dispatch_pure PASSED                                [ 13%]
test_daemon.py::test_dispatch_unknown_op PASSED                          [ 14%]
test_daemon.py::test_socket_roundtrip PASSED                             [ 15%]
test_daemon.py::test_dispatch_non_dict_request_returns_error PASSED      [ 17%]
test_daemon.py::test_concurrent_saves_are_serialized PASSED              [ 18%]
test_fts.py::test_rebuild_and_rank PASSED                                [ 19%]
test_fts.py::test_disputed_flag PASSED                                   [ 20%]
test_fts.py::test_upsert_and_delete PASSED                               [ 21%]
test_fts.py::test_search_with_embedded_quote_does_not_crash PASSED       [ 23%]
test_fts.py::test_search_empty_query_returns_empty PASSED                [ 24%]
test_kb_stats.py::test_fact_counts_and_snapshot PASSED                   [ 25%]
test_kb_stats.py::test_secretary_behind_heuristic PASSED                 [ 26%]
test_kb_stats.py::test_kb_snapshot_open_contradictions PASSED            [ 28%]
test_layout.py::test_type_dir_maps_known_and_falls_back PASSED           [ 29%]
test_layout.py::test_concept_files_excludes_internal_and_reserved PASSED [ 30%]
test_layout.py::test_concept_files_excludes_root_level_docs PASSED       [ 31%]
test_layout.py::test_concept_files_keeps_underscore_prefixed_filename PASSED [ 32%]
test_scrub.py::test_scrub_imports_from_deploy_shaped_layout PASSED       [ 34%]
test_scrub.py::test_store_imports_scrub_on_deploy_layout PASSED          [ 35%]
test_scrub.py::test_scrub_redacts_common_secret_shapes[...] PASSED  (x7 secret-shape cases)
test_scrub.py::test_scrub_leaves_benign_text_alone PASSED                [ 43%]
test_scrub.py::test_private_key_block_redacted PASSED                    [ 45%]
test_secretary.py::... (26 tests, all PASSED — includes the preserved invariants:
  test_promotes_raw_moves_to_superseded_commits_as_secretary,
  test_never_rm_agent_deletion_of_raw_is_reverted,
  test_human_edited_curated_file_survives_pass,
  test_contradiction_filed_as_structured_record_not_overwriting,
  test_human_edit_closes_open_contradiction,
  test_generate_maps_writes_readme_and_index, etc.)
test_secretary_run.py::test_missing_key_fails_visibly PASSED
test_secretary_run.py::test_runs_pass_when_key_present PASSED
test_store.py::... (13 tests, all PASSED)

============================== 82 passed in 2.51s ===============================
```

## 2. CLI suite

```
cd server/cli && <gateway-venv>/bin/python -m pytest test_know_cli.py -v
```

**Result: 4 passed, 0 failed.**

```
test_know_cli.py::test_search_renders_hits PASSED                        [ 25%]
test_know_cli.py::test_save_sends_user PASSED                            [ 50%]
test_know_cli.py::test_resolve_user_reads_box_config PASSED              [ 75%]
test_know_cli.py::test_resolve_user_flag_and_env_beat_config PASSED      [100%]

============================== 4 passed in 0.07s ===============================
```

## 3. Installer seam test

```
cd server && KNOW_SETUP_TEST=1 bash test-install-know.sh
```

**Result: RESULT: 53 passed, 0 failed.** Covers: fail-fast with no `--remote`/`--no-remote`,
fail-fast on an unreachable `--remote` in a non-TTY (never hangs on the deploy-key
prompt), scenario A (`--no-remote` local-only seed, full layout + identity floor pinned
to the bot identity `know-capture <capture@know.local>`, not a global identity), scenario
B (fresh empty remote → seed + push), scenario C (existing non-empty remote → restore
onto a fresh box, canary fact recovered, identity floor re-pinned, self-heals any missing
type-dirs), scenario D (adding a remote to an existing local-only brain seeds it), and a
plain re-run on an existing KB (idempotent, adopts the existing mirror).

## 4. Keyless end-to-end smoke (spec §13, minus the keyed secretary pass)

All of this ran in a fresh `TMP=$(mktemp -d)` (e.g. `/tmp/tmp.ZJcGS9kcBC`), fully outside
the repo and outside `$HOME`, with no systemd unit and no `ANTHROPIC_API_KEY`. The
directory was deleted afterward.

### Setup

```
$GATEWAY/.venv/bin/python -c "
import store
s = store.GitStore(Path(TMP)/'kb')
s.ensure_layout()
"
```
→ `layout ensured`; `TMP/kb` came up with the full type-dir set (`architecture/`,
`conventions/`, `decisions/`, `gotchas/`, `runbooks/`, `reference/`, `_inbox/`,
`_superseded/`, `_contradictions/`, plus `.git`). No git-identity failure — the store's
`_git` helper passes `-c user.name`/`-c user.email` per invocation, so `ensure_layout`'s
own commit succeeded with no local/global git config needed.

Daemon started in the background against that KB on a temp socket:

```
cd server/gateway
KNOW_KB_REPO=$TMP/kb KNOW_SOCKET=$TMP/know.sock KNOW_NO_SYSTEMD=1 \
  .venv/bin/python -m daemon > $TMP/daemon.log 2>&1 &
```

Polled until `$TMP/know.sock` existed (came up within ~1s). `daemon.log` stayed empty for
the entire smoke — no warnings or errors at any point.

### (a) SAVE a fact attributed to a user

```
KNOW_SOCKET=$TMP/know.sock KNOW_USER=joe@acme \
  .venv/bin/python server/cli/know_cli.py save "Payments retry backoff" \
  --body "The payments service retries with exponential backoff on 5xx." --type Runbook
```

Output:

```json
{
  "status": "saved",
  "id": "696c28e9",
  "title": "Payments retry backoff",
  "path": "_inbox/payments-retry-backoff-696c28e9.md"
}
```

**PASS** — status `saved`.

### (b) SEARCH finds it ranked #1

```
KNOW_SOCKET=$TMP/know.sock .venv/bin/python server/cli/know_cli.py search payments retry
```

Output:

```
- Payments retry backoff  [Runbook]  _inbox/payments-retry-backoff-696c28e9.md
    The [payments] service retries with exponential backoff on 5xx.


(note: the inbox is ahead of curation — some facts may not be organized yet)
```

**PASS** — the saved fact is the (only, hence top) hit.

### (c) DISPUTED flag

No CLI/daemon op exists to author a curated concept or a contradiction record directly
(the daemon's verb set is `{search, save, list, supersede, contradictions, resolve}` —
concept placement is normally done by the secretary curation pass). Per the brief, this
was done as a manual curation-like placement:

1. Wrote a curated concept directly into a type-dir and committed it as the bot identity
   (mirroring what the secretary would produce):
   `$KB/decisions/database.md` — `type: Decision`, title "Primary database", body "The
   primary database is PostgreSQL 16."; committed with `git commit -m "curate: primary
   database decision"`.
2. Indexed it into the FTS db directly (`fts.FtsIndex(config.index_db(repo)).upsert(repo,
   'decisions/database.md')`) — the same sqlite db the running daemon reads per-query
   (`FtsIndex` opens a fresh connection per call, no long-lived handle), so this is visible
   to the live daemon without a restart. Confirmed indexed:
   `idx.search('primary database')` → one hit, `disputed: False` (not yet disputed).
3. Wrote `$KB/_contradictions/database.md`:
   ```
   ---
   type: Contradiction
   status: open
   target: decisions/database.md
   created: '2026-07-21T04:30:00Z'
   sources: [dave]
   ---
   **Curated fact** (decisions/database.md): The primary database is PostgreSQL 16.
   **Conflicting claim** (_inbox, from dave): Migrated to MySQL 8.
   **Resolve by:** confirm with dave + the DBA; update the curated fact if real.
   ```
   and committed it.
4. Re-ran the search through the CLI against the live daemon:
   ```
   KNOW_SOCKET=$TMP/know.sock .venv/bin/python server/cli/know_cli.py search primary database
   ```
   Output:
   ```
   - Primary database  [Decision]  decisions/database.md  ⚠ disputed
     The [primary] [database] is PostgreSQL 16.
   ```

**PASS** — `⚠ disputed` shown, sourced from `handlers.Handlers._disputed()` reading
`secretary.contradiction_records()` off the just-written record's `target:` field, exactly
as `test_fts.py::test_disputed_flag` and `test_kb_stats.py::test_kb_snapshot_open_contradictions`
exercise in isolation — this closes the loop end-to-end through the live socket.

### (d) Verify attribution

```
cat $TMP/kb/_inbox/payments-retry-backoff-696c28e9.md
```

```
---
type: Runbook
title: Payments retry backoff
timestamp: '2026-07-21T04:27:47Z'
author: joe@acme
surface: mcp
id: 696c28e9
---

The payments service retries with exponential backoff on 5xx.
```

**PASS** — `author: joe@acme` in frontmatter, matching the `KNOW_USER` env var passed to
`know save`.

### Teardown

Daemon killed (`kill $PID`; exited cleanly, no lingering process, `daemon.log` empty
throughout). `$TMP` removed (`rm -rf`).

## Summary: keyless e2e smoke

| Step | Result |
|---|---|
| (a) save, attributed | PASS |
| (b) search ranks #1 | PASS |
| (c) disputed flag | PASS |
| (d) attribution in frontmatter | PASS |

---

## MANUAL / REAL-BOX PENDING

The following parts of spec §13 / the Task 16 brief **cannot** be verified in this
sandboxed worktree and were **not** run. No results are fabricated for them — they remain
open until exercised on an actual box:

1. **Keyed secretary curation pass (`secretary_run`).** `secretary_run.main` hard-fails
   fast if `ANTHROPIC_API_KEY` is unset (`secretary_run.py:10-12`) — that's it doing its
   job (`test_secretary_run.py::test_missing_key_fails_visibly` covers exactly this path
   and passed above). Running it for real requires the key sourced from
   `/etc/know/know.env` on a real box, invoking the actual secretary agent against the
   `_inbox/` fact saved in step (a), and confirming: the fact is folded into a curated
   concept, `_inbox/` is emptied of it (moved to `_superseded/`), and `README.md`/
   `index.md` are regenerated to reflect the new concept. The unit coverage for this
   behavior (`test_secretary.py`, all 26 cases passing above) is thorough but is not a
   substitute for one live run against a real Anthropic key.
2. **The full `install-know.sh` run (unguarded, real box).** Only the `KNOW_SETUP_TEST=1`
   seam (§3 above, 53/53 passing) was run — that harness exercises the installer's logic
   against fixtures without touching real system paths. A real, non-test run mutates
   `/etc/know/`, `/usr/local/bin/know`, a systemd unit, and (per Task 13/14) the
   `/etc/claude-code/managed-settings.d/` drop-in — none of which this worktree should
   touch.
3. **Live Podclave Lab ACP session confirming zero-prompt `know` calls.** Cross-ref
   `docs/notes/2026-07-21-acp-managed-settings-check.md` (Task 14), which established from
   the docs and installer code that `claude-agent-acp` honors the
   `managed-settings.d/50-know.json` drop-in on this Claude Code version — but that note is
   itself a documentation/config check, not a live session transcript. Confirming it live
   requires opening an actual Lab ACP session on a box where the installer has run and
   observing that `know save`/`know search` invocations do not hit a permission prompt.

None of the three above were weakened, skipped-and-marked-pass, or worked around — they
are genuinely out of reach from this environment (no API key provisioned here per policy,
and this is a worktree, not the real box the installer targets).
