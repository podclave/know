# Developing know

The context to work **on** know. To stand one up or use it, see
[../README.md](../README.md).

Status: on-box model — a keyless Unix-socket daemon + single-file CLI + Claude Code
skill, with a separate keyed systemd unit for curation. No HTTP transport, no
per-user connector, no client-side plugin.

## The pieces

All server code is `server/gateway/` (stdlib + FastAPI-free — a plain Unix-socket
server), deployed to `/opt/know` by the installer. The KB data repo (`/root/<name>-kb`
by default) is the truth.

- **`layout.py`** — single source of truth for the dir-per-type OKF layout: the
  `_inbox/`/`_superseded/`/`_contradictions/` reserved dirs, the OKF `type` →
  type-dir mapping (`architecture/`, `conventions/`, `decisions/`, `gotchas/`,
  `runbooks/`, `reference/`), and `is_concept()`/`concept_files()` (a concept doc
  lives inside a type-dir, never at the repo root — keeps `CLAUDE.md` and the
  generated maps out of the bundle).
- **`store.py`** — the git-markdown store (`GitStore`). `save`/`list`/`supersede`,
  scrub-on-write, commits via the **env-pinned identity wrapper** (`-c user.name=…
  -c user.email=…` per invocation, never a clonable gitconfig) so the secretary's
  bot/human classifier can tell capture/secretary commits from human ones.
  `ensure_layout()` `git init`s and creates the type-dir skeleton if needed — the
  same code the installer calls to seed a fresh KB, so the installer and the
  running daemon never drift on what "the layout" is. `supersede` moves to
  `_superseded/` (never `rm`).
- **`fts.py`** — `FtsIndex`, a SQLite FTS5 index (`path`, `title`, `type`, `tags`,
  `body`) over the concept files. A **derived cache**, rebuildable from the repo at
  any time (`rebuild()`); lives under `<repo>/.git/know/index.db` so it never
  pollutes the tracked bundle. `search()` backs the daemon's `search` op.
- **`kb_stats.py`** — deterministic KB inventory (`fact_counts`, `secretary_behind`,
  `_open_contradictions`, `kb_snapshot`) — cheap counts with no agent call, used by
  `search`'s empty-brain honesty note and the secretary-behind flag.
- **`handlers.py`** — the keyless dispatch target for the daemon. Wires a `GitStore`
  + `FtsIndex` to the six verbs (`search`/`save`/`list`/`supersede`/
  `contradictions`/`resolve`); `save`/`supersede` take a write lock and,
  post-write, opportunistically fire `systemctl start --no-block
  know-secretary.service` (best-effort — `KNOW_NO_SYSTEMD=1` disables it, used by
  tests). No agent import at request time, no API key anywhere in this path.
- **`daemon.py`** — the keyless Unix-socket JSON-line server (`/run/know/know.sock`,
  mode 0600, loopback-only by construction — it's a filesystem socket, not a
  network listener). One thread per connection; `dispatch()` maps a `{"op": ...}`
  request onto a `Handlers` method and wraps any exception as a visible
  `{"ok": false, "error": ...}` reply rather than dropping the connection. This is
  the process `know.service` runs (`python -m daemon`).
- **`config.py`** — shared config for the on-box, keyless-daemon model: `KB_REPO`,
  `SOCKET_PATH`, `INDEX_DB`, `NAME` (all env-overridable), the two reserved bot
  identities (`CAPTURE_IDENTITY`/`SECRETARY_IDENTITY`, and `BOT_EMAILS` — the
  bot/human classifier trusts ONLY these two exact emails), `model_id()` (model-pin
  resolution: `KNOW_MODEL` env, else a hardcoded default), and `resolve_user()` (CLI
  user → `KNOW_USER` env → `KNOW_USER_FILE` → `$USER` → `"anonymous"`).
- **`boot_check.py`** — credential-free SDK runtime checks: `sdk_cli_version()`
  reads the Claude Agent SDK's *bundled* CLI version, `version_ok()` checks it
  against a floor (and an optionally recorded pin). No auth probe here by design —
  `know` makes no claims about auth, it just runs the Agent SDK against whatever
  `ANTHROPIC_API_KEY` the secretary unit has; the install-time save+recall smoke is
  the real auth+model check, and it warns rather than blocks.
- **`agent.py`** — the one place that calls the Claude Agent SDK (`claude-agent-sdk`,
  bundles a pinned, native/Node-free CLI in the venv). `run_sync()` runs an agent in
  a worker thread with `allowed_tools`, `cwd`, `setting_sources=None` (isolated from
  the box owner's `~/.claude`), a `max_budget_usd` ceiling, and structured JSON
  output; returns an `AgentResult` (text/structured/cost/tokens). The **only**
  caller today is the secretary — there is no keyed recall agent (see "Recall" below).
- **`secretary.py`** — the curator (see safety model below): `run_pass()` drives one
  curation pass; `generate_maps()`/`generate_index` deterministically rebuild the
  repo-root `README.md`/`index.md`; `contradiction_records()`/
  `resolve_contradiction()` back the `contradictions`/`resolve` daemon ops;
  `backfill_types()`/`validate_links()` enforce OKF conformance.
- **`secretary_run.py`** — the oneshot entrypoint for the `know-secretary.service`
  systemd unit, and **the only keyed process in the whole system**. Fails loud
  (exit 2) if `ANTHROPIC_API_KEY` isn't set (expected to arrive via
  `EnvironmentFile=/etc/know/know.env`); otherwise calls `secretary.run_pass()` and
  prints the result as JSON.
- **`scrub.py`** — secret-redaction backstop, run on every fact body before it hits
  git (defense-in-depth on a shared repo — one leaked credential is everyone's
  problem). Standalone/no external deps so it deploys with the rest of
  `server/gateway/*.py`.
- **`server/cli/know_cli.py`** — the on-box `know` CLI. Stdlib-only (no deps), so the
  installer builds it into a single-file zipapp with `shiv` and installs it at
  `/usr/local/bin/know`. Talks JSON-lines to the daemon over `KNOW_SOCKET`
  (default `/run/know/know.sock`); resolves the acting user the same way
  `config.resolve_user()` does, plus a fallback that reads `KNOW_USER_FILE` out of
  `/etc/know/config` (`KNOW_CONFIG`) — the bridge `--podclave` installs, so a session
  gets its identity with zero per-user config. `server/cli/pyproject.toml` only
  carries shiv metadata (no `[build-system]`, so it's not `pip install`-able as a
  package; the installer stages the single file and hands it to `shiv
  --site-packages`).
- **`server/units/`** — the systemd unit templates the installer copies verbatim
  (they load `KNOW_KB_REPO`/`KNOW_MODEL`/etc. from `/etc/know/config` at start time,
  not baked in): `know.service` (the daemon, `Restart=always`), `know-secretary.service`
  + `know-secretary.timer` (the keyed oneshot, hourly + `OnBootSec=10min`,
  `Persistent=true`), `know.env.example` (the `ANTHROPIC_API_KEY=` placeholder
  copied to `/etc/know/know.env` on first install only).
- **`server/skill/SKILL.md`** — the Claude Code skill installed to
  `/root/.claude/skills/know` by the installer. Tells the model when to reach for
  `know search`/`know save` and how to render/cite results — this is what gets a
  session using the brain with zero per-user setup (no MCP connector, no slash
  commands to install).
- **`server/etc/managed-settings-50-know.json`** — the session allowlist (copied to
  `/etc/claude-code/managed-settings.d/50-know.json`) that pre-approves
  `Bash(/usr/local/bin/know:*)` so a session can call the CLI without a per-call
  permission prompt.
- **`server/kb-template/CLAUDE.md`** — the methodology seeded into each KB repo.
  **This is the real product surface** — curation quality rides on it, and it's pure
  convention (no code), so it stays editable forever.

## Recall: FTS + session-agent synthesis, no keyed agent

There is no server-side recall agent and no API key on the read path. `know search`
hits `daemon.py` → `Handlers.search()`, which runs `FtsIndex.search()` (SQLite FTS5
over the type-dirs) and returns ranked hits (title/type/path/snippet, `disputed`
flagged from open `_contradictions/` records) plus the deterministic empty-brain and
secretary-behind observables from `kb_stats.py`. Nothing in that path calls a model.
Synthesis — reading the hit files and turning them into a cited, "flag if disputed"
answer — happens in the **session's own agent** (the Claude Code session on the box,
per `server/skill/SKILL.md`), not a server-side process. This is why the daemon can be
keyless: the only agent invocation left in the system is the secretary's curation pass.

## The secretary's safety model (the important part)

A cheap model curates; **deterministic Python enforces every safety invariant around
it.** That split is the whole design — a weak model's judgment must never be able to
clobber a human edit, delete a fact, or run away across the repo. The secretary is
also the **only keyed process** (`secretary_run.py`, run by `know-secretary.service`);
the daemon serving `search`/`save`/`list`/`supersede`/`contradictions`/`resolve` never
sees `ANTHROPIC_API_KEY`.

- The **agent** (judgment) may write ONLY to the type-dirs (`architecture/`,
  `conventions/`, `decisions/`, `gotchas/`, `runbooks/`, `reference/`) and
  `_contradictions/`; it has no Bash, so it can't `rm` or `git`. It runs via the
  Agent SDK with a forced `output_format` JSON schema, so it reports a
  **schema-validated manifest** (which inbox facts it incorporated/queued/deferred)
  in `ResultMessage.structured_output` — mapped by `_result_to_manifest()`, no
  regex-salvage. The same result carries `total_cost_usd` + token `usage`, which
  land in the per-pass observables note (`[cost] pass_usd=… tokens_in/out=…`) and
  the `run_pass` result.
- **Python** (safety), after the agent runs, regardless of what the agent did:
  - **never rm** — `enforce_whitelist()` reverts any agent change outside that
    write-whitelist (incl. anything it touched under `_inbox/`/`_superseded/`); the
    only inbox mutation is Python's own `git mv` of incorporated/queued facts to
    `_superseded/`.
  - **a fact leaves `_inbox/` only when it's verifiably represented** —
    `_represented()` checks the inbox fact's title tokens against the type-dirs
    (incorporated) or `_contradictions/` (queued) using a FRESH `_inbox/` snapshot
    taken after the agent runs. Content-based, so it blocks a lying/empty manifest
    from moving uncurated facts AND self-heals facts already represented (a re-run,
    or a `save` that lands mid-pass as a `capture` commit) instead of leaving them
    duplicated in `_inbox/` + a type-dir.
  - **human always wins** — files touched by unreconciled HUMAN commits (author
    email ≠ the two reserved bot identities) are in `protected`; the agent is told
    to skip them and Python reverts them if it doesn't. A contradicting machine fact
    goes to a structured `_contradictions/<slug>.md` record, never over the human.
  - **contradiction dequeue** — `resolve_contradictions()`: when a human edits a
    curated concept that a PRE-EXISTING open contradiction targets, the human has
    spoken, so the record is closed (moved to `_contradictions/resolved/`, never rm).
    A record filed in the same pass isn't auto-closed (a pass-start snapshot gates
    this). Recall (`search`) flags any open record on the queried concept; the
    observables report the open count.
  - **no blast-radius cap (by design)** — a pass commits whatever it produced; it is
    bounded by the agent's per-pass turn/budget/timeout, not a file-count wall. A
    hard cap that *bailed* a too-large pass would permanently wedge a big backlog
    (bulk ingest): reset → re-read the same `_inbox/` → bail again, forever.
    Convergence over wedging — a backlog drains over successive passes (a pass that
    leaves `_inbox/` non-empty re-fires), each one a revertable `secretary:` commit.
  - **optimistic concurrency** — if a human commit lands mid-pass (HEAD moved off
    the start ref R with a non-bot author), abort and defer to the next pass.
  - **single-flight** — an flock so two passes never race.
  - **revertable** — every pass is one distinct `secretary:`-tagged commit; a local
    `refs/secretary/base` marks the last reconciled HEAD.
  - **FTS rebuild** — every pass ends with `generate_index(repo)` (regenerating the
    root `README.md`/`index.md` maps) and an `FtsIndex.rebuild(repo)`, so the SQLite
    search index the keyless daemon serves out of never drifts from what curation
    just committed — a save that triggers curation is searchable-fresh by the time
    the pass's commit lands, not just eventually via a stale cache.

`test_secretary.py` proves each invariant with a **fake agent** (scripted file actions,
no model). Quality — does it organize a messy repo well — is verified live, separately
(it does: merges paraphrase dupes, queues contradictions, protects human facts,
idempotent on a second pass).

## OKF — the type-dirs are an Open Knowledge Format bundle

[OKF](https://github.com/GoogleCloudPlatform/knowledge-catalog/blob/main/okf/SPEC.md)
is Google's vendor-neutral spec for the "LLM-wiki" pattern — markdown concept docs with
YAML frontmatter, an `index.md`, and cross-links. know was ~90% this shape already;
conforming costs nothing and means the bundle is readable by any OKF tool (e.g. the OKF
static graph visualizer) with zero lock-in and no GCP dependency.

Mapping: the six type-dirs together **are** the bundle; `_inbox/`, `_superseded/`,
`CLAUDE.md`, `_contradictions/` are know-internal, outside it. Each concept doc carries
`type` (OKF's one required field) / `title` / `description` / `tags` / `timestamp` plus
know extension keys (`author`/`surface`/`source`/`id`, which OKF preserves). Frontmatter
is real YAML (`pyyaml`) since other tools parse it.

Same split as the safety model — **the agent authors judgment, Python guarantees the
invariant:**
- The agent writes conformant concept docs and **cross-links** them, following Google's
  own enrichment-agent rules (from their `enrichment_instruction.md`): link in prose when
  naturally referencing another concept; file-relative paths only (never start with `/`);
  only link concepts that exist; one link per mention; no links in headings/code/self.
- Python (`secretary.py`) then **guarantees conformance regardless of the model**:
  `backfill_types()` sets a default `type` on any concept missing one; `generate_maps()`
  (aliased `generate_index`) deterministically rebuilds the repo-root `README.md`/
  `index.md`; `validate_links()` checks every intra-bundle link resolves and reports
  broken/absolute ones in the pass observables (OKF tolerates broken links, so this
  reports, not fails).

## Lessons baked in from the start (pre-empted, not rediscovered)

- **A down brain must be a VISIBLE tool error**, never silent success. `daemon.py`
  wraps any handler exception as an `{"ok": false, "error": ...}` reply the CLI (and
  therefore the model) sees; the CLI prints `know error: …` to stderr and exits
  non-zero rather than swallowing the failure.
- **The daemon is keyless by construction, the secretary is the one keyed unit.**
  Splitting the read/write daemon from curation into two systemd units means
  `ANTHROPIC_API_KEY` lives in exactly one file (`/etc/know/know.env`, mode 600,
  `EnvironmentFile=` on `know-secretary.service` only) — a compromised or merely
  curious session on the box can search/save/supersede all day without ever being
  able to read the key.
- **Agents run via the Claude Agent SDK, not `claude -p`** → the SDK bundles a pinned,
  native (Node-free) CLI in the venv, so the secretary's runtime is self-contained,
  version-reproducible across installs (the SDK version IS the pin — no `claude
  update`, no record-the-resolved-version dance), and isolated from the box owner's
  interactive `claude` (`setting_sources=None` + the bundled binary, so no user
  hooks/settings load). This is what makes standing a brain up on any host a `pip
  install`. The recursion-guard env (`KNOW_AGENT`) is still set, belt-and-suspenders.
- **The skill never auto-saves** → `server/skill/SKILL.md` tells the model to save
  only durable, reusable facts as they come up in a normal conversation; there's no
  background distiller and nothing re-ingests a transcript. Saves are scrubbed
  server-side in `store.py` regardless of what triggered them.
- **Pin the model + record the runtime** — the model id lives on one line in the KB
  repo's `CLAUDE.md` (`KNOW_MODEL` at install overrides it), and the agent runtime is
  pinned by the `claude-agent-sdk` version; `boot_check.py`'s `version_ok()` verifies
  the bundled CLI still meets the floor (and optionally matches a recorded pin) so
  brain #1 and #N run identical runtimes.

## Known limitations (deliberate)

- **Cheap-tier curation has a quality ceiling** as `_inbox/` grows. The fix is a
  **manual** re-pin to a costlier model (edit the KB's `CLAUDE.md` model line, or
  `KNOW_MODEL=<id>` at re-install) — never a metric-driven auto-bump.
- **Capture is uniform-by-reliance, not in-practice** — only session-initiated `know
  save` calls are load-bearing; a team that talks to the brain less builds a thinner
  one. There is no background/passive capture path.
- **Curation latency is bounded by the timer + the opportunistic trigger** — a save
  fires `know-secretary.service` immediately (best-effort, `systemctl start
  --no-block`), with the hourly timer as the backstop if that fails or is disabled.
- **Attribution is self-asserted** — the session identity (`KNOW_USER`/the
  `/etc/know/config` bridge) is trusted, not authenticated; the bot/human classifier
  is forgery-resistant not -proof. All fine for a trusted-team, on-box model; out of
  scope is anything resembling a hostile-tenant threat model. Commit signing is
  harden-later.

## Tests

```bash
cd server/gateway && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pytest
.venv/bin/python -m pytest          # layout, config, fts, store, kb_stats, secretary, daemon, secretary_run, scrub, boot_check
```

Current suite: `test_layout.py`, `test_config.py`, `test_fts.py`, `test_store.py`,
`test_kb_stats.py`, `test_secretary.py`, `test_daemon.py`, `test_secretary_run.py`,
`test_scrub.py`, `test_boot_check.py`, plus `server/cli/test_know_cli.py` for the CLI
(run separately — it only needs the stdlib: `cd server/cli && python3 -m pytest`).

All of it runs with no agent calls and no network — the secretary's agent is injected
as a fake in `test_secretary.py`, and `test_secretary_run.py` monkeypatches
`secretary.run_pass`. Secretary curation *quality* (does it organize a messy repo
well) is checked live, separately, by pointing a real key at a fixture repo.
