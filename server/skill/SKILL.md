---
name: know
description: Use when a question is about what THIS team/project has already decided, learned, or documented — recall from the shared team brain — when a durable team fact was just established and should be saved, or when a teammate wants to file/archive a meeting, transcript, or document into the brain. Not for general knowledge.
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
4. `know search` may end with a `— also found in raw sources —` appendix: those are raw
   archived documents, not curated facts. Read them only if the curated hits above didn't
   answer, and cite them as raw sources. A curated fact's frontmatter `source:` may point
   at a `_sources/…` doc you can open for the fuller context behind the fact.

## Capture (a durable team fact was just established)

Run: `know save "<title>" --body "<the fact, self-contained>" --type <Decision|Convention|Gotcha|Runbook|Architecture|Reference>`

Save only durable, reusable team knowledge (a decision, a convention, a gotcha, a runbook
step) — not transient chat. Attribution is automatic (your session identity). The secretary
organizes, dedupes, and cross-links captures automatically; you don't place files yourself.

## File a source (meeting or doc)

When a teammate pastes a transcript or document and asks to "file this meeting" (or file a
PRD / notes / ADR):

1. Read it. Give it a real `--title` and, if you can tell, the `--date` it happened.
2. Archive the original:
   `know file --kind meeting --source notes --id <id> --title "Q3 billing sync" --date 2026-07-20 --body -`
   (pipe the document to stdin). Pass the meeting tool's own id as `--id` when you have
   one; for a pasted doc omit `--id` and the box derives a stable one from date+title, so
   re-filing the same doc overwrites rather than duplicating. For recurring meetings with a
   shared title (e.g., weekly syncs), always pass `--date` (or a real `--id`) to ensure each
   occurrence gets its own entry; omitting both can cause later filings to overwrite earlier ones.
   `know file` returns the archived path under `_sources/`.
3. Extract the durable team facts from it and save each with a link back to the source:
   `know save "<the fact>" --type <Decision|…> --source <the returned _sources/… path>`
4. Tell the teammate what you filed and how many facts you captured.

Archiving and fact-extraction are separate: to just archive a doc "for the record," do
step 2 and stop.

## Other verbs

- `know contradictions` — list open disputes; `know resolve <id> keep|replace` to settle one.
- `know list` — inventory; `know setup` — confirm the daemon is reachable.
