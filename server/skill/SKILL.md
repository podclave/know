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
