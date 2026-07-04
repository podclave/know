# Tuning a know brain

Two tuning surfaces, by design:

1. **The KB's own `CLAUDE.md`** (in your brain's git repo) — *judgment* policy: merge
   aggressiveness, writing style, type taxonomy, per-tag rules, linking. The secretary
   re-reads it every pass; edit → push (or edit on the box) → next pass obeys. The
   template ships a "Curation policy" + "Tuning the secretary" section with worked
   examples — that file is the source of truth for what's tunable.
2. **Service env vars** — *mechanical* dials (re-run the installer to persist):

| Env | Default | What it does |
| --- | --- | --- |
| `KNOW_MODEL` | pinned at install | Shared model pin for both agents. |
| `KNOW_RECALL_MODEL` | `KNOW_MODEL` | Recall agent only (user-facing latency). |
| `KNOW_SECRETARY_MODEL` | `KNOW_MODEL` | Curation agent only (background batch). |
| `KNOW_STALE_DAYS` | 365 | Staleness threshold for recall/list/review flags. |
| `KNOW_RECALL_DAILY_CAP` | 200 | Agent-backed recalls per UTC day (0 = off). |
| `KNOW_ALERT_WEBHOOK` | unset | Alerts + weekly digest destination. |
| `KNOW_VIEWER_SECRET` | minted at install | Read-only viewer secret. |

Client-side (per user): `KNOW_NUDGE=0`, `KNOW_NUDGE_MIN_TURNS`, `KNOW_NUDGE_GAP_TURNS`,
`KNOW_SESSION_CONTEXT=0` (disable the ambient session summary).

**Not tunable** (code-enforced): never-delete, human-always-wins, the secretary's
write-whitelist, contradiction queueing (no auto-picked winners), one revertable
commit per pass.
