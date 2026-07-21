# know

A small, self-hosted **team brain** for a shared, always-on box. It's a git repo of
one-fact-per-file markdown — the git repo is the truth — served by a **keyless** local
daemon over a Unix socket, with a single-file `know` CLI every session on the box can
call and a Claude Code **skill** that wires it in automatically. No URL, no token, no
per-user plugin install.

> A lean engine: no vector DB, just git + markdown + SQLite FTS5, with a cheap `claude`
> agent doing only the curation (never the read path).

## How it works

- **Storage is a dir-per-type [Open Knowledge Format](https://github.com/GoogleCloudPlatform/knowledge-catalog/blob/main/okf/SPEC.md)
  (OKF) bundle** — Google's vendor-neutral "LLM-wiki" spec. Facts land in `_inbox/`
  (append-only capture) and the **secretary** promotes each into the type-dir matching
  its `type`: `architecture/`, `conventions/`, `decisions/`, `gotchas/`, `runbooks/`,
  `reference/`. Disputes go to `_contradictions/`; nothing is ever `rm`'d — retired
  facts move to `_superseded/`. Methodology lives in the repo's own
  [`CLAUDE.md`](server/kb-template/CLAUDE.md).
- Each concept doc is markdown with YAML frontmatter (`type`/`title`/`description`/
  `tags`/`timestamp`) plus inline cross-links, so the bundle reads as a knowledge graph
  and is consumable by any OKF tool with zero lock-in. The repo-root `README.md` /
  `index.md` are **generated maps** of the bundle, regenerated deterministically by the
  secretary on every pass — never hand-edit them.
- **The daemon is keyless.** It answers `search`/`save`/`list`/`supersede`/
  `contradictions`/`resolve` over a loopback Unix socket by querying a SQLite FTS5 index
  and writing straight to the git repo — no model call, no API key, no network surface.
- **The secretary is the one keyed piece.** A separate systemd oneshot (`know-secretary`,
  on a timer) runs a cheap `claude` agent to dedupe, organize, cross-link, and file
  contradictions. Its judgment is bounded by deterministic Python that enforces every
  safety invariant around it (see [docs/DEVELOPING.md](docs/DEVELOPING.md)).

## Install (stand up a brain)

On the shared box, with root:

```bash
bash server/install-know.sh --name <label> --remote <clone-url> [--podclave]
```

One command. It installs the daemon to `/opt/know`, the KB git repo to
`/root/<name>-kb` (from `--name`, slugified), the CLI to `/usr/local/bin/know`, the
`know.service` + `know-secretary.service`/`.timer` systemd units, the Claude Code skill
to `/root/.claude/skills/know`, and a session allowlist so `know` runs without a
per-call permission prompt. Idempotent — safe to re-run; a re-run reuses the wired
remote and preserves the existing `--name`.

You must point the brain at a git remote it can push to (`--remote <clone-url>`, any
host you can push to) — that remote is both your **backup** and your **restore
source** (see below). Pass `--no-remote` instead to run local-only on purpose. The
installer verifies the remote before doing the slow work and fails fast with help if
it's missing or unreachable; an interactive install without push access offers to mint
a per-repo SSH deploy key and walks you through adding it.

`--podclave` bridges session identity: it wires `/etc/know/config`'s `KNOW_USER_FILE` to
`$HOME/.podclave/user-email` (expanded per-session, not at install time) so saves are
attributed to the logged-in Podclave user instead of falling back to `$USER`.

**The API key goes in `/etc/know/know.env`** (`ANTHROPIC_API_KEY=...`, mode 600) — the
installer drops a placeholder there on first install; edit it in. It is read **only** by
`know-secretary.service`. The daemon itself is keyless and never sees it — recall
(`search`), `save`, `list`, and `supersede` all work with no key at all; only the
curation pass (organizing `_inbox/` into the type-dirs) needs it.

Flags: `--name <label>` (display name; default `know`, also the KB dir slug),
`--remote <clone-url>` / `--no-remote`, `--podclave`. Env: `KNOW_MODEL=<id>` (pin a
specific model on (re)install).

## Use it

In any Claude Code (or other ACP) session started on the box, the `know` skill loads
automatically — nothing to install per user.

- **Ask a question:** *"what does the team know about X?"* The agent runs
  `know search <words>`, reads the returned file paths (plain markdown on disk),
  synthesizes an answer, cites the paths, and flags any hit marked `⚠ disputed`. If
  search comes back empty, it says the brain doesn't have it — it doesn't invent.
- **State a durable fact:** the agent runs
  `know save "<title>" --body "<fact>" --type <Decision|Convention|Gotcha|Runbook|Architecture|Reference>`.
  Attribution is automatic — it comes from the session identity (`KNOW_USER`, or the
  `/etc/know/config` → `KNOW_USER_FILE` bridge set up by `--podclave`), not a manually
  typed name.
- **Disputes:** `know contradictions` lists open records; `know resolve <id> keep|replace`
  settles one (attributed to the resolver, so it carries the same "human always wins"
  protection as a direct git edit).
- **Check the connection:** `know setup` confirms the daemon is reachable over the
  socket.

## The secretary

`know-secretary.service` (a oneshot, fired by `know-secretary.timer` hourly, and
triggered opportunistically right after a `save`) is the **only** keyed process. A cheap
`claude` agent reads `_inbox/` + the type-dirs and promotes/dedupes/organizes each
concept per the repo's own `CLAUDE.md` methodology; deterministic Python wraps it and
enforces every safety invariant regardless of what the agent does — it never deletes
(retired facts move to `_superseded/`, never `rm`), it never overwrites a human edit
(files touched by an unreconciled human commit are hard-skipped), and a machine fact
that contradicts a human one is filed as an open record in `_contradictions/` rather
than applied over the top. Every pass regenerates the repo-root `README.md`/`index.md`
maps and rebuilds the FTS index so recall reflects the latest curation. Full detail —
this is the crown jewel of the design — is in
[docs/DEVELOPING.md](docs/DEVELOPING.md#the-secretarys-safety-model-the-important-part).

## Browse the brain

The KB is a plain git repo — browse it wherever its remote lives (e.g. on GitHub). The
repo-root `README.md` is a generated map of the whole bundle: every concept, grouped by
type, with a description and a link. It's regenerated on every secretary pass, so it's
always current.

## Backup & restore

The KB's git remote (wired by `--remote` at install) is both the backup and the restore
path: every `save`, `supersede`, and secretary pass pushes to it. If the box dies,
re-running `install-know.sh --name <same label> --remote <same url>` against a fresh box
clones the whole KB back — facts, history, contradictions, all of it. `--no-remote` is
explicit opt-out: no backup, no restore, no off-box browsing.

## Security

- **No network surface.** The daemon listens on a loopback Unix socket
  (`/run/know/know.sock`) only — nothing is bound to a network interface, no HTTP, no
  secret or token in a URL to leak via logs or browser history.
- **Keyless by default.** `ANTHROPIC_API_KEY` lives in one file (`/etc/know/know.env`,
  mode 600), read only by `know-secretary.service`. Recall and save need no credential
  at all.
- **Saves are scrubbed** for common secret patterns (`server/gateway/scrub.py`) before
  they hit git, regardless of client — but don't put credentials in facts.
- **Attribution is self-asserted and unverified** — trusted-team model, not an
  authentication boundary. The bot/human classifier trusts exactly two reserved commit
  identities (`capture@know.local`, `secretary@know.local`); anything else counts as a
  human edit and is protected accordingly.

## Developing

See [docs/DEVELOPING.md](docs/DEVELOPING.md) for the module map, the safety model behind
the secretary, and the test suites (`cd server/gateway && .venv/bin/python -m pytest`).
