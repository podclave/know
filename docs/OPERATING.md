# Operating a know brain

Day-2 operations for whoever stood the brain up. Standing one up: see the README's
Install section. Working ON know: [DEVELOPING.md](DEVELOPING.md).

## Backup (the git remote)

Every save/curation pushes to the `mirror` remote — that remote is the backup AND the
restore source (`install-know.sh --remote <same-url>` on a fresh box restores the whole
KB). The hourly `wake.py` heartbeat measures **mirror lag** (local commits the remote
lacks), retries one push, and alerts if the backup is still behind — a revoked deploy
key can no longer fail silently.

## Scheduled jobs

| Job | Cadence | Command |
| --- | --- | --- |
| Heartbeat (pull remote, reconcile human edits, check mirror lag) | hourly | `~/know-gateway/.venv/bin/python ~/know-gateway/wake.py` |
| Team digest (posts to the webhook) | weekly | `~/know-gateway/.venv/bin/python ~/know-gateway/wake.py --digest` |

On a Sprite use Podclave Schedules (a spun-down Sprite can't run its own cron); on a
plain VM, crontab.

## Alerts

Set `KNOW_ALERT_WEBHOOK` (Slack-style webhook) on the service env. You'll hear about:
reconcile failures, event-driven secretary pass errors, and mirror lag. The weekly
digest posts through the same webhook.

## Secrets & rotation

- The connector URL carries the team secret — treat it like a password.
- The **viewer secret** (`/viewer/<viewer-secret>/`) is read-only; share it more freely.
- Rotate both in one step: `bash server/install-know.sh --rotate-secret` — old URLs die
  on restart; re-issue the printed card to the team.

## Spend controls

- `KNOW_RECALL_DAILY_CAP` (default 200) caps agent-backed recalls per UTC day; the
  deterministic fast path is uncapped (free). Exhaustion is a loud tool error.
- Per-pass secretary cost rides in every `secretary:` commit message (`[cost] ...`).
- Recall telemetry: `~/.know/recall-log.jsonl` (query, fast/agent path, cost).

## Health

`GET /healthz` (no secret; no KB content) reports: curated/raw counts, open
contradictions, stale-fact count, secretary-behind flag, curation scheduling state.

## Measuring recall quality

Copy `server/gateway/fixtures/eval-seed.example.jsonl`, replace the queries/expects
with facts your brain should know, then:

    ~/know-gateway/.venv/bin/python ~/know-gateway/eval_recall.py ~/know-kb seed.jsonl

Add `--live` to also exercise the agent path (costs money). Informational only — a
miss usually means the brain doesn't hold the fact; save it.
