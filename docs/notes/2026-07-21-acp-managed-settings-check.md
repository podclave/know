# ACP managed-settings check: does `claude-agent-acp` honor `/etc/claude-code/managed-settings.d/`?

**Date:** 2026-07-21
**Resolves:** design spec §11's one empirical unknown (Task 14 of the `know` shared-box
refactor plan).

## Question

The installer writes `/etc/claude-code/managed-settings.d/50-know.json` (`{"permissions":
{"allow": ["Bash(/usr/local/bin/know:*)"]}}`) so Lab sessions can run `know` without a
per-call permission prompt. Two things had to be established:

1. Does this box's Claude Code version read a `managed-settings.d/` **drop-in directory**,
   or only the single `managed-settings.json` file? If only the latter, the fragment as
   written would be inert.
2. Does `claude-agent-acp` (the ACP adapter Podclave Lab sessions spawn) actually go
   through that same managed-settings resolution, or does it bypass/restrict it?

## 1. Managed-settings location + format for Claude Code 2.1.207

**Finding: both `managed-settings.json` and a `managed-settings.d/*.json` drop-in
directory are supported and merged, on this exact installed version.**

Sources:

- **Official docs** — `https://docs.claude.com/en/docs/claude-code/settings` (redirects to
  `https://code.claude.com/docs/en/settings`), fetched 2026-07-21:
  > "File-based managed settings also support a drop-in directory at `managed-settings.d/`
  > in the same system directory alongside `managed-settings.json`. This lets separate
  > teams deploy independent policy fragments without coordinating edits to a single
  > file."
  >
  > "Following the systemd convention, `managed-settings.json` is merged first as the
  > base, then all `*.json` files in the drop-in directory are sorted alphabetically and
  > merged on top. Later files override earlier ones for scalar values, arrays are
  > concatenated and de-duplicated, and objects are deep-merged. Hidden files starting
  > with `.` are ignored."
  >
  > Linux/WSL location: `/etc/claude-code/` (matches what the installer targets).

- **Binary inspection of the box's installed CLI.** `claude --version` on this box reports
  `2.1.207 (Claude Code)`, resolving to
  `/root/.local/share/claude/versions/2.1.207` (a self-contained compiled ELF binary, no
  readable source tree). `strings -a` on that binary shows the settings-loader reads both
  paths and merges them, with explicit `hasBase`/`hasDropIns` tracking flags and a
  `managed-settings.d read failed:` error string for the directory-listing path — i.e. this
  is a real, exercised code path, not dead code:
  ```
  managed-settings.json
  managed-settings.d
  hasBase
  hasDropIns
  managed-settings.d read failed: 
  ```
  The base directory resolves to `/etc/claude-code` on Linux (confirmed via the
  `darwin`/`win32`/`default` platform switch embedded in the same binary, with `default`
  returning `/etc/claude-code`).

**Conclusion for §1: `managed-settings.d/` is supported by this Claude Code version. The
installer's fragment location is correct as-is — no installer change needed for this
part.**

## 2. Does `claude-agent-acp` inherit that resolution?

**Finding: yes, by strong static evidence — the adapter shares the exact same
settings-resolution code as Claude Code proper, calls it unconditionally, and the
`settingSources` restriction it applies cannot exclude the managed/policy tier.**

The box has `claude-agent-acp` (package `@agentclientprotocol/claude-agent-acp`) installed
at `/usr/local/lib/nodejs/node-v22.23.1-linux-x64/lib/node_modules/@agentclientprotocol/claude-agent-acp`,
**version 0.60.0**, built on top of `@anthropic-ai/claude-agent-sdk` **0.3.215**. Findings
from reading its `dist/*.js`:

- `dist/settings.js` (`SettingsManager`) resolves effective settings via
  `resolveSettings({ cwd })` imported from `@anthropic-ai/claude-agent-sdk` — "so the
  values we see match what `query()` would observe" (the file's own doc comment). It
  hardcodes the same per-platform managed-settings path Claude Code itself uses
  (`/etc/claude-code/managed-settings.json` on Linux, function `getManagedSettingsPath()`).

- `dist/index.js` (entry point), before any session is created:
  ```js
  // Apply env vars from the managed-policy tier before any SDK call so the
  // SDK subprocess inherits them. Going through resolveSettings (vs. a raw
  // read of managed-settings.json) also picks up MDM sources on macOS and
  // HKLM/HKCU on Windows.
  const policy = await resolveSettings({ settingSources: [] });
  ```
  Note this calls `resolveSettings` with an **empty** `settingSources` array and still
  expects (per the comment) to pick up the managed/policy tier — i.e. the policy tier is
  not gated by `settingSources` at all.

- `dist/acp-agent.js` (session creation, ~line 3933) passes
  `settingSources: ["user", "project", "local"]` to the SDK's `query()` options — this
  looks like it *could* exclude a "managed" source, but per the SDK's own internal source
  (`node_modules/@anthropic-ai/claude-agent-sdk/sdk.mjs`, function `nO`):
  ```js
  function nO(e){
    let t = new Set(e.allowedSources);
    return t.add("flagSettings"), t.add("policySettings"), bG.filter(r => t.has(r))
  }
  ```
  `"policySettings"` (the managed/`/etc/claude-code` tier) is **unconditionally added**
  regardless of what `allowedSources`/`settingSources` the caller passed. There is no way
  to pass a `settingSources` value that excludes it.

- The SDK's own settings-merge function (`tO`, same file) is structurally identical to
  what was found in the standalone `claude` CLI binary — it reads
  `managed-settings.json`, then lists `managed-settings.d`, filters to non-hidden `*.json`
  files, sorts, and deep-merges each on top. Same `managed-settings.d read failed:` error
  string.

- **The actual subprocess claude-agent-acp spawns for a live session is also a compiled
  Claude Code binary, and it independently supports `managed-settings.d`.**
  `claudeCliPath()` resolves `pathToClaudeCodeExecutable` to the native binary shipped as
  an optional dependency of `@anthropic-ai/claude-agent-sdk`
  (`@anthropic-ai/claude-agent-sdk-linux-x64/claude`). On this box that binary reports
  `claude --version` → **2.1.215** (newer than the standalone 2.1.207 on `PATH`).
  `strings -a` on that bundled binary shows the same `managed-settings.d` /
  `hasBase`/`hasDropIns` merge logic as the standalone CLI.

- **Independent production corroboration from this box's `/root/podclave` checkout**
  (`git rev-parse --short HEAD` = `e730f0b7` at time of this check). Podclave's own
  `Podclave.Sprites.Materializer` (the older per-Sprite-VM provisioning path, distinct
  from the newer shared-Lab-box model this refactor targets) *already* writes a
  Podclave-owned fragment at `/etc/claude-code/managed-settings.d/10-podclave-keepalive.json`
  for every Sprite, with the engineering comment:
  > "systemd-style drop-in dir Claude Code merges on top of managed-settings.json"
  > (`lib/podclave/sprites/materializer.ex:89`)

  Sprite sessions and Lab sessions both invoke Claude via the same
  `Podclave.Acp.AgentProfile.invocation("claude") -> "claude-agent-acp"` path
  (`lib/podclave/acp/agent_profile.ex:107`) — there is no separate ACP binary or launch
  mechanism per deployment model. So this is real, already-shipped Podclave
  infrastructure relying on exactly the mechanism §11 assumes, via the exact same
  adapter. It's the closest thing to a production precedent short of watching a `know`
  session directly.

  Design-doc-established facts about the **current Lab model specifically** (verified
  earlier against `/root/podclave` source, see
  `docs/superpowers/specs/2026-07-21-know-shared-box-refactor-design.md` §2): Lab sessions
  spawn `claude-agent-acp` bare (`lib/podclave/acp/agent_profile.ex:107`, no
  `--setting-sources` or other flags); there is an enforced session-home `settings.json`
  baseline Podclave already owns and writes into session homes; and — as of this check —
  **no `/etc/claude-code` fragment is written by the Lab provisioning path today** (that
  machinery currently only runs for the older Sprite model). The `know` installer's
  fragment, once deployed to a Lab box's `/etc/claude-code/managed-settings.d/`, would be
  the first fragment written for that box under the Lab model — but per §1/§2 above there
  is no version- or adapter-level reason it would be treated differently from the Sprite
  case.

## Honesty note: what remains a manual confirmation step

Everything above is static/code-level analysis — reading the installed binaries, the
adapter's bundled source, the official docs, and Podclave's own provisioning code. **It
is not a substitute for opening a real Lab ACP chat session and observing that `know
search x` runs without a permission prompt.** That live test cannot be performed from
this environment (this is a worktree agent, not a Lab chat session), and per the task's
honesty requirement it is not fabricated here.

**CONFIRMED — 2026-07-21, live Lab ACP session (Claude Code 2.1.207 on a Podclave Labs
box).** In a real chat session on an installed box, the `know` skill was discovered and
launched ("Launching skill: know") and the agent ran `know search encryption` via its
Bash tool **to Completed with no permission prompt** (Agent Activity panel: Completed 4,
Failed 0), then read the returned type-dir hit files (`cat /root/<name>-kb/gotchas/…`,
`.../decisions/…`) and synthesized — i.e. the full skill → allowlisted `know search` →
session-agent-synthesis loop works end to end. The `managed-settings.d/` allowlist is
honored by the ACP adapter as the analysis above predicted; no fallback was needed.

Original pending procedure (kept for reference / re-verification on other boxes):

1. Open a Lab chat session on that box (started *after* `install-know.sh` ran).
2. Run `know search <anything>` (or any `know` subcommand).
3. Confirm no "Allow Bash(...)?" permission prompt appears.
4. Record the Claude Code / `claude-agent-acp` versions and pass/fail.

If that live check comes back negative despite the static evidence above (e.g. a Lab-model
difference not visible from this box, or a session-home settings override that shadows
`/etc/claude-code`), the fallback path below is already the documented plan — no further
design change would be needed, just executing it.

## Fallback posture (unchanged from spec §11, restated for completeness)

- **Interim, always true regardless of outcome:** if the allowlist fragment isn't honored
  for any reason, a session's first `know` call shows one permission prompt; choosing
  "allow always" persists it for that session's lifetime. This is not a blocking failure
  mode — it degrades to "one prompt per session on first use," not "broken."
- **Permanent fix if the manual check above ever comes back negative:** file a narrow
  podclave ask to add `Bash(/usr/local/bin/know:*)` to the enforced session-home
  `settings.json` baseline Podclave already writes into every session home
  (`apply_settings_policy`, `lib/podclave/sprite/claude_settings.ex:118` — note: today
  scoped to the Sprite model; the Lab-model equivalent would need identifying/confirming
  as part of that ask), tracked alongside podclave/podclave **#567**'s box-local
  capability work. Not filed as part of this task — the static evidence above is strong
  enough that filing it preemptively isn't warranted; file it only if the manual check in
  the previous section fails.

## Installer change

**None.** §1 confirms `managed-settings.d/` is read by this Claude Code version (both via
the docs and via binary inspection), so `server/install-know.sh`'s existing target
(`/etc/claude-code/managed-settings.d/50-know.json`, written at installer step 10) is
correct as shipped. `server/etc/managed-settings-50-know.json` is unchanged.
`bash -n server/install-know.sh` still passes (verified as part of this check, no edits
made).
