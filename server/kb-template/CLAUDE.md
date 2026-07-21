# Team knowledge base — methodology

This repository **is** the team brain, and its root **is** an [Open Knowledge
Format](https://github.com/GoogleCloudPlatform/knowledge-catalog/blob/main/okf/SPEC.md)
(OKF) bundle — a portable, vendor-neutral standard for AI-agent knowledge that is "just
markdown, just files, just YAML frontmatter." Conforming costs us nothing (we were
already this shape) and means the bundle can be read by any OKF tool — e.g. rendered as
an interactive graph by the OKF static visualizer — with zero lock-in.

This file is how the brain stays useful. It is read by the recall agent, by the
secretary (the curator), and by any teammate who clones the repo. Editing this file is
how you evolve the methodology — it is pure convention, no code.

**One fact per file.** Every concept document holds a single durable, specific, true-for-now
statement. `README.md` and `index.md`, at the repo root, are **generated maps of the
bundle — never hand-edit them.** A tool regenerates both on every curation pass; a hand
edit is silently overwritten on the next pass.

> Humans: edit any fact freely. The secretary detects human edits by git author and
> treats them as authoritative — it will never clobber your edit, and a machine fact
> that contradicts yours becomes an open record in `_contradictions/` for you to resolve,
> never applied over the top of your change.
>
> You resolve a dispute one of two ways, and both close the record (moved to
> `_contradictions/resolved/`, never deleted): **(a) right in a Claude conversation** —
> ask "what's contested?" (the `contradictions` tool) and decide with the `resolve` tool
> (`keep` the curated fact, or `replace` it with a correction); the decision is attributed
> to you. Or **(b) edit the disputed concept file yourself** (power-user / git path).
> A conversational `resolve` commits under your name, so it rides the same "human always
> wins" protection a hand-edit does.

## Layout

- `_inbox/` — append-only capture, one fact per file, minimal frontmatter. Written by
  the `save` tool. **Never edited in place.** This is the write path: cheap,
  always-accept, and not itself part of the published bundle.
- Six **type-dirs** at the repo root — the read path, owned by the secretary. Recall
  searches these (plus the generated maps) first. Each type-dir holds polished,
  deduped OKF concept documents whose frontmatter `type` maps to that directory:

  | type-dir       | OKF `type`    |
  |----------------|---------------|
  | `architecture/`| Architecture  |
  | `conventions/` | Convention    |
  | `decisions/`   | Decision      |
  | `gotchas/`     | Gotcha        |
  | `runbooks/`    | Runbook       |
  | `reference/`   | Reference (also the fallback for `Fact` and any unknown/missing `type`) |

- `_superseded/` — retired facts. Nothing is ever deleted; superseding or promoting a
  fact moves the old file here so history is preserved and every change is reversible.
- `_contradictions/` — the human-resolvable contradiction queue: one structured record
  (`status`/`target`/sides) per OPEN conflict. The secretary never auto-picks a winner;
  it files a record and recall flags it. Resolved records move to
  `_contradictions/resolved/`.
- `_sources/` — archived raw source documents (meeting transcripts, PRDs, ADRs), written
  by `know file`. Not concepts and never curated; kept for provenance (a fact's `source:`
  can point at one) and made searchable as a below-the-fold fallback beneath the curated
  facts.

Any directory starting with `_` is internal machinery, not a place for concepts.
`README.md`, `index.md` (and the pass log `log.md`) are reserved filenames at the repo
root and are never treated as concepts.

## Type-dirs

`architecture/ conventions/ decisions/ gotchas/ runbooks/ reference/` is the
placement list, and it's authoritative: every concept lives in the type-dir matching
its frontmatter `type` (table above), one fact per file, filename a lowercase-hyphen
slug of the title. If a concept's `type` changes, it moves (git mv) to the matching
type-dir — it does not stay behind with a stale `type`.

A team may extend this list (a new type-dir for a recurring category the six don't
fit) — update this section and `layout.py`'s `TYPE_DIRS` together so placement, the
generated maps, and the secretary's write-whitelist all agree. Don't invent a
type-dir informally; an undeclared directory isn't part of the bundle and the
secretary won't write to it.

## How a fact is written

Every concept document is YAML frontmatter then a markdown body:

```
---
type: Decision            # REQUIRED — Fact | Decision | Convention | Gotcha | Runbook | Architecture | Reference
title: Primary database is PostgreSQL 16
description: The team standardized on PostgreSQL 16 for all services.
tags: [database, postgres]
timestamp: '2026-06-17T04:00:00Z'
author: dave
source: Q2 platform review notes
id: a1b2c3d4
---
The team standardized on PostgreSQL 16 for all services, decided in the Q2 review.
```

- **`type` is required** (OKF's one hard rule); it decides which type-dir the file
  lives in. `title`/`description`/`tags`/`timestamp` are recommended: `description` is
  a one-line summary used in previews and the generated index. `author`/`source`/`id`
  are provenance extensions OKF allows and preserves — `author` and `id` are usually
  set automatically by the tooling that wrote the file; `source` is worth setting by
  hand when you fold in external material (a doc, an ADR, a decision) so its origin
  survives.
- **One fact per file.** A single durable, specific, true-for-now statement — not a
  grab-bag of related trivia.
- **Self-contained.** A reader with no other context should understand it. Prefer "The
  API gateway is Kong, owned by the platform team, on port 8000" over "We use Kong."
- **Scope it.** A brain is per *concern*, not per repo — name the area in the title/body
  so "what's for what" stays clear (e.g. "Frontend (web-app): built with Next.js 14").
- **No secrets.** Tokens/keys/passwords never belong in a fact; scrubbed on write as a
  backstop, but don't rely on it.

## Cross-linking

Concepts link to each other with plain markdown links, forming an OKF knowledge graph.
Follow these rules (they keep the graph honest and the noise low):

- Link when a concept's prose **naturally references another concept by name** —
  `[Deploy pipeline](deploy-pipeline.md)` for a sibling in the same type-dir, or
  `[Primary database](../decisions/database.md)` to reach into another type-dir.
- **File-relative paths only.** Never start a link with `/` — an absolute path breaks
  GitHub rendering and is reported as broken on every curation pass.
- **Only link concepts that actually exist.** Never invent a link target.
- **One link per concept mention per section** — do not over-link. No links in headings,
  code blocks, or frontmatter; never link a document to itself.

## Editing directly (power user)

Clone the repo and curate it in a Claude Code session instead of going through `save` —
the right move when you're folding in external material (PRDs, ADRs, research, notes on
the same machine). **Your session is the smart one here.** The on-box secretary is a cheap
model running janitorial passes; when you work directly, the heavy lifting — reading the
sources, deciding what's durable, structuring and connecting it — is yours. Do it well;
don't write sloppy facts and count on the box to fix them.

Folding a pile of docs into the bundle:

- **Read it all, then extract.** Pull out durable, atomic facts — one per
  `<type-dir>/<slug>.md`, in the format above. Skip the ephemeral. Split a doc into
  several facts; merge several docs into one fact where they say the same thing.
- **Dedupe against what's here first.** Read the type-dirs before you write — fold new
  knowledge into an existing concept rather than adding a near-duplicate.
- **Write straight to the matching type-dir** (you're curating; `_inbox/` is the
  always-accept capture path for the `save` tool). Set `type`, a one-line
  `description`, and `source`.
- **Cross-link as you go** (rules above). The box won't add links *into* your files on
  the pass right after you push — they're yours, protected — so the graph is only as
  connected as you make it.
- **Archive the source, don't delete it.** On the box, `know file` stores the original
  (a meeting transcript, PRD, or ADR) under `_sources/` and returns its path; give each
  fact you extract a `source:` link back to that path, so provenance is traceable and the
  raw source stays searchable as a fallback. Off-box (a remote clone has no daemon),
  archive by hand: write `_sources/<kind>-<source>-<id>.md` with `type: Source`
  frontmatter and commit it yourself; the box reindexes it on the next pass. Re-filing the
  same source overwrites its doc in place, but re-extracted facts re-enter the inbox and
  rely on the secretary's dedupe to collapse — the same guarantee `save` always had.
- **Commit as yourself — never as a bot identity.** Human authorship is exactly what
  makes your work authoritative; the box never clobbers a human-authored fact. Because
  git author is how the secretary tells human commits from its own, **human commits are
  authoritative (human-wins):** a file you touch is hard-skipped by the next curation
  pass, and any machine fact that would contradict your edit is filed as an open record
  in `_contradictions/` instead of overwriting it.

`README.md`/`index.md`, `type` backfill, and link validation are regenerated **on the
box** on the next pass after you push (via the scheduled heartbeat) — there's no curator
in your clone. Leave the maps alone, or regenerate them for a correct local view; the
box is authoritative.

## How the secretary curates (each pass)

1. **Place.** Read `_inbox/` and the type-dirs, and for each inbox fact create or update
   a well-titled concept document in the type-dir matching its `type` (grouping related
   facts where it makes sense). The inbox file then moves to `_superseded/`.
2. **Dedupe**, including paraphrases — "Frontend is Next.js" and "the web-app uses
   Next.js 14" are the same fact; merge to the more specific one.
3. **Cross-link** related concepts per the rules above.
4. **Contradictions → the queue.** If an inbox fact disagrees with a concept already
   curated, file a structured record in `_contradictions/<slug>.md` (`status: open`,
   `target:` the disputed concept's path, both sides) — first check for an existing
   open record on that target so you don't duplicate. Do not overwrite the curated
   fact. **Human always wins:** a human-edited concept is authoritative; a contradicting
   machine fact is queued, never applied over it. When a human edits a disputed
   concept, the open record on it is closed automatically (moved to
   `_contradictions/resolved/`).
5. **Never delete** — retiring or superseding a fact moves it to `_superseded/`.
   Regenerate `README.md` and `index.md` from the current type-dirs. Keep every pass a
   single revertible commit.
