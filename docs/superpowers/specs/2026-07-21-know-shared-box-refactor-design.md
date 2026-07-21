# know — refactor for the one-shared-box-per-project model

**Date:** 2026-07-21
**Status:** design, pending review
**Scope:** a clean-slate reshaping of `know` from a remote MCP-over-HTTP brain box into
an on-box team brain for Podclave Labs always-on boxes. Not backward compatible by
design — teams wanting the old behavior pin an old commit.

## 1. Motivation

`know` was built as its own box: an MCP-over-HTTP gateway reached remotely by each
teammate's editor over a capability URL. Podclave moved off Sprites to **one always-on
shared box per project** — humans (via Claude Code / ACP sessions), agents, and cron all
run *on* the box as shared `root`, and the brain repo lives on the same filesystem as the
work. Most of the remote-era machinery (HTTP transport, capability-URL secret, per-user
plugin install, idle/wake heartbeat) is now friction, not feature. This refactor deletes
it and reshapes the differentiators — the secretary, contradiction tracking, agent-powered
recall, attribution — around the on-box reality.

The core value is unchanged and preserved intact: **the secretary** (dedup, cross-link,
contradiction tracking, index refresh) and its deterministic-Python safety model, which is
what keeps a KB from rotting. Nothing about that safety model changes in spirit.

## 2. Deployment target (specific, not generic)

Podclave Labs boxes only. Established facts about how a Lab session runs (verified against
`/root/podclave` source):

- Sessions spawn `claude-agent-acp` **bare** — no `--mcp-config`, no flags
  (`lib/podclave/acp/agent_profile.ex:107`). Launch env sets only `IS_SANDBOX=1`.
- The **only** MCP injection path is the ACP `session/new` `mcpServers` param, built by
  the control plane (`agent_session.ex:3819`) — currently a single hardcoded Podclave
  server. A project-scope `.mcp.json` is **not** honored (no `enableAllProjectMcpServers`
  in the enforced session-home settings baseline; project MCP servers need an interactive
  approval an ACP pane can't answer; and chat worktrees are fresh `git worktree add`s).
- **`session/load` injects `mcpServers: []`** (`agent_session.ex:3785`) — resumed sessions
  lose all MCP. Filed as podclave/podclave **#566** (ASAP).
- **What works today with zero per-user setup: the skills channel.** On every session
  materialize the CP rsyncs `/root/.claude/skills/` into each session home
  (`creds_push.ex:228`, no `--delete`), spike-proven discoverable by the agent with no
  `--add-dir`. Identity reaches the session as the **file** `$HOME/.podclave/user-email`
  (not an env var).
- Generic box-local MCP injection (a config file the CP merges into `session/new` *and*
  `session/load`) is filed as podclave/podclave **#567** (later, not blocking).

**Consequence:** know's primary session surface is a **skill + a box-local CLI**, not MCP.
MCP is an optional future front-end if #567 ships; know's on-box contract is the CLI.

## 3. Architecture

Four pieces. The write path is centralized in one Python implementation; the client is a
thin binary; the credential lives only in the periodic curation job.

### 3.1 The keyless daemon (`know.service`)

A long-running Python process (reuses today's `store.py` + scrub + a new FTS index),
`Restart=always`, bound to a **Unix domain socket** at `/run/know/know.sock`
(root-only; no TCP, no port, no network surface, no secret). Handles the hot path:

- `save` — scrub-on-write, single-writer git commit via the env-pinned identity wrapper
  (flock single-flight retained), then updates the FTS index and triggers curation
  (`systemctl start --no-block know-secretary.service`, debounced).
- `search` — ranked full-text query over the FTS index. Deterministically annotates hits
  with `⚠ disputed` markers (from open `_contradictions/` records) and empty-brain /
  curated-K-vs-raw-M honesty counts. **No Claude call.**
- `list` / `supersede` — as today (`supersede` moves to `_superseded/`, never `rm`).

The daemon holds **no API key**. It centralizes git + scrub + FTS in one place so the CLI
never reimplements them. This is what lets the CLI stay a thin single binary.

### 3.2 The CLI (`/usr/local/bin/know`)

A **single-file Python zipapp** (built with `shiv`/`pex`), installed as one executable at
`/usr/local/bin/know`. A thin client: parse args → one request to the socket → print
result. Does no git, no scrub, no FTS itself. Verbs: `search`, `save`, `list`, `supersede`,
`contradictions`, `resolve`. Reads `KNOW_USER` for attribution (see §4). Key-free.

The zipapp gives the one thing that matters — a single executable at a fixed path with no
venv/PATH coupling for the client — while keeping the whole project one language, one test
suite, and one release path. The daemon owning git + scrub + FTS is what keeps the CLI this
thin; the CLI reimplements none of it. Startup latency is a non-issue for an
agent-invoked command.

### 3.3 The skill (`/root/.claude/skills/know/SKILL.md`)

Pure prose telling a session agent how to use the brain: to recall, run `know search <q>`
then read the top hits and synthesize; to save a durable fact, run `know save …`;
attribution is automatic. Holds no logic and no safety role. Delivered to **every** session
with zero per-user steps via podclave's existing skills rsync (§2).

### 3.4 The secretary unit (`know-secretary.service` + `.timer`)

A oneshot systemd unit that runs the curator (today's `secretary.py`, reshaped for the new
layout). **This is the only process that holds the API key**, via a root-only
`EnvironmentFile=/etc/know/know.env` (mode 0600) referenced by this unit alone — never a
system-wide env var, so no session agent inherits `ANTHROPIC_API_KEY`. Triggered two ways:

- `know-secretary.timer` — periodic (belt).
- the daemon on save — `systemctl start --no-block` (suspenders, event-driven feel).

The secretary's deterministic-Python safety model is preserved verbatim in spirit: agent
writes judgment only to the bundle + `_contradictions/`; Python enforces never-rm,
represented-before-leaving-inbox, human-always-wins, contradiction dequeue, optimistic
concurrency, single-flight, revertable `secretary:` commits. See §7.

## 4. Identity & attribution

Attribution used to ride in the per-user capability URL; on-box it comes from the session
environment. **know core stays portable** — zero `.podclave` strings in know:

- User resolution precedence (CLI-side, per-invocation): `--user` flag → `KNOW_USER` env →
  `KNOW_USER_FILE` (a path from config/env, contents read) → generic fallback (`$USER` /
  git email / `anonymous`).
- The **podclave-specific** knowledge lives in the adapter layer as *data*, not code:
  `/etc/know/config` (written by the installer's `--podclave` mode) sets
  `user_file = $HOME/.podclave/user-email`, expanded by the CLI at call time (in-session
  `$HOME` is the session home, where the file exists).

Attribution is a stamp, never auth — it was already "self-asserted and unverified." No
per-user token, no secret.

## 5. Storage layout

Repo root **is** the OKF bundle (OKF allows/encourages subdirs; discovery is glob-the-tree;
`index.md` may live at bundle root). Dir-per-type is a conformant house convention, not part
of OKF — chosen because humans and agents both navigate it best.

```
know-kb/  (repo root = OKF bundle, at /root/know-kb)
├── README.md          generated: categorized map (GitHub landing page); reserved, excluded from discovery
├── index.md           generated: OKF index for tools; reserved by OKF, excluded from discovery
├── CLAUDE.md          methodology + the type-dir list (editable per-brain, no config code)
├── architecture/  conventions/  decisions/  gotchas/  runbooks/  reference/   (concept docs)
├── _inbox/            append-only capture awaiting curation (was raw/)
├── _superseded/       retired (never rm)
└── _contradictions/   open + resolved/ disputes
```

- **Type-dirs are a fixed, known set** mapping to the OKF `type` field; the secretary places
  each concept deterministically. The set is listed in the KB's `CLAUDE.md` so a team can add
  one by editing a line — no layout config system.
- **The secretary generates both `README.md` and `index.md`** in the same pass from the same
  index model — never hand-edited, so there is no sync burden. `README.md` is what GitHub
  renders on landing (browsing is now on GitHub — the secret-in-path viewer is deleted),
  fixing the current "click into curated/ to find the index" dead end; `index.md` is the
  OKF-reserved map for tools. A bare non-frontmatter map at the bundle root would otherwise
  be mis-globbed as a concept, so `README.md` is added to know's reserved-exclude set
  alongside OKF's `index.md`/`log.md`.
- Know-internal dirs are **underscore-prefixed** (`_inbox/`, `_superseded/`,
  `_contradictions/`) so they read as secondary, sort to the bottom, and are trivially
  excluded from bundle discovery.
- Each concept doc keeps OKF frontmatter (`type`/`title`/`description`/`tags`/`timestamp` +
  know extensions `author`/`surface`/`source`/`id`). OKF remains the interchange format.

## 6. Recall

Recall is **FTS + session-agent synthesis**. `know search` returns ranked hits + `⚠ disputed`
flags + honesty counts + source paths, token-free and key-free; the **session's own agent**
reads the hits and synthesizes. On-box this is both cheaper *and* higher quality — the
session model is typically stronger than a pinned cheap recall model, and it has full
conversation context. There is no daemon-side recall agent and no key in the recall path.

**Out of scope for v1:** a daemon-side `know ask` (keyed synthesis, like today's
`recall.py`). It is added only if a *non-agent* consumer (a scout, a cron report) later needs
an encapsulated answer — and even then it is keyed and off the default path, never the
recall a session uses.

## 7. What is preserved (the crown jewels)

- The secretary's **deterministic-Python safety model** — every invariant in
  `docs/DEVELOPING.md` "safety model" holds: never-rm, represented-before-leaving-`_inbox`,
  human-always-wins, contradiction dequeue, optimistic concurrency, single-flight,
  revertable `secretary:` commits, no blast-radius cap (convergence over wedging).
- **Contradiction tracking** — records in `_contradictions/`, surfaced deterministically in
  `know search` results (an improvement: disputes now show up in the cheap retrieval path,
  not just agent recall).
- **OKF conformance** — Python guarantees it regardless of the model (`backfill_types`,
  `generate_index`/README, `validate_links`).
- **Model pin + boot check** — `boot_check.py` verifies the pinned model still resolves.
- **The git remote as backup/restore** — every save/curation pushes; re-running the
  installer against the same remote restores a dead box.
- **Scrub-on-write** — secret-pattern scrubbing in `store.py`, one implementation.

## 8. What is deleted (100% clean slate)

- MCP-over-HTTP transport (`mcp_endpoint.py`), capability-URL secret auth,
  `hmac.compare_digest` path check, per-user URL token.
- The secret-in-path OKF **viewer** (browse on GitHub instead).
- `wake.py` + the entire idle/spin-down/heartbeat/reconcile-latency story (always-on box).
- The **client plugin** entirely — `.mcp.json` connector, `/know:*` commands, the `nudge.py`
  `UserPromptSubmit` hook, per-user plugin-install docs.
- The Podclave **managed-overlay / sprite-env** machinery (`examples/managed/`,
  `.env.podclave.know`, `managed-settings.d`), claude.ai / Cowork connector docs.
- The `--remote`-as-connectivity framing and all "Connect" README sections.

Old behavior remains available by pinning an old commit. Nothing stays in-tree for compat.

## 9. Paths & credential summary

| Thing | Location | Notes |
|---|---|---|
| Daemon code + venv | `/opt/know` | box infra; no CLAUDE.md tree involvement |
| KB data (git repo) | `/root/<name>-kb` (default `/root/know-kb`) | top-level sibling in the box CLAUDE.md tree; own methodology CLAUDE.md |
| CLI | `/usr/local/bin/know` | single-file Python zipapp |
| Socket | `/run/know/know.sock` | root-only, no network |
| Box config | `/etc/know/config` | identity source, model pin, KB path |
| API key | `/etc/know/know.env` (0600) | referenced by `know-secretary.service` **only** |
| Units | `know.service`, `know-secretary.service`, `know-secretary.timer` | |

Naming note: the KB path derives from `--name` (`--name acme` → `/root/acme-kb`), defaulting
to `/root/know-kb` — deliberately not `/root/know`, which collides with the know source
checkout. It is a top-level sibling, never nested inside the served project (the brain is its
own git repo with its own backup remote).

## 10. Installer

`install-know.sh` on a fresh box, one command:

```
bash install-know.sh --name <label> --remote <clone-url> [--podclave]
```

Steps: verify the remote is pushable (fail fast) → install daemon to `/opt/know` (venv,
pinned `claude-agent-sdk`) → seed or clone the KB to `/root/<name>-kb` (dir-per-type + OKF,
generated README + index) → install the single-file Python zipapp CLI to
`/usr/local/bin/know` → write the three systemd units (daemon always-on keyless; secretary
oneshot + timer with the key env-file) → drop the skill at `/root/.claude/skills/know/` →
write the session allowlist fragment (§11) → write `/etc/know/config` (+ `--podclave` sets
the identity bridge) → prompt for / place the API key at `/etc/know/know.env` → run a save +
search smoke test → print an onboarding card. Idempotent; re-run reuses the wired remote and
preserves `--name`.

Target: a new team box fully wired in <5 minutes, zero per-user setup beyond opening a
session.

## 11. Session allowlisting for the `know` CLI

Session agents must be able to run `know` without a permission prompt each time. The
mechanism is a **box-level managed-settings fragment the installer writes** —
`/etc/claude-code/managed-settings.d/50-know.json` allowing `Bash(/usr/local/bin/know:*)`.
This keeps allowlisting a know-owned install step with no podclave dependency.

One empirical fact gates it — a planning-time spike, not a design choice: **does
`claude-agent-acp` honor `/etc/claude-code` managed settings?** (Claude Code proper does; the
ACP adapter is untested here.)

- **If honored** (expected): the installer writes the fragment; done.
- **If not**: interim, sessions accept the one-time "allow always" prompt on first `know`
  call; permanent fix is a narrow podclave ask to add the rule to the enforced session-home
  settings baseline they already own (`apply_settings_policy`), tracked with #567's box-local
  capability work.

## 12. Dependencies filed upstream

- podclave/podclave **#566** (ASAP) — `session/load` drops `mcpServers`. Needed for any
  future MCP surface; does **not** block this refactor (skill+CLI path).
- podclave/podclave **#567** (later) — box-local MCP config file. Would enable an optional
  MCP front-end later; not required.

## 13. Acceptance test

On a fresh shared box: run the installer pointed at an existing plain-markdown repo in the
dir-per-type layout → a Claude Code / ACP session started **anywhere** on the box can
(a) ranked-search the brain (`know search`), (b) ask a question and get synthesized recall
with sources (session agent over the hits), (c) capture a fact attributed to the session
user (`know save`, stamped from `KNOW_USER`), and (d) the secretary runs from the timer
overnight, dedups/cross-links, refreshes the README map, and flags one deliberately-planted
contradiction — with zero per-user setup steps beyond opening a session.
