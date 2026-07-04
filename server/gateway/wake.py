#!/usr/bin/env python3
"""know wake — the one-shot heartbeat, run by a scheduler instead of an HTTP route.

Replaces the old /wake endpoint + external HTTP pinger. A Podclave Schedule (on a
Sprite) or a crontab line (on a plain VM) runs this hourly:
  python wake.py
It does the one thing the live box can't see — an off-box mirror push — by pulling the
mirror remote and, if it moved, running a reconcile curation pass. It also reports
curator liveness + KB inventory, and alerts (KNOW_ALERT_WEBHOOK) if a reconcile errors.

`know` makes no claims about auth: there is no separate credential probe. If the agent
can't run, the reconcile pass surfaces it as an error here (and alerts); routine saves
and recalls surface it as a loud tool error. Make sure `claude` works on this box.
"""
import json
import sys
import time

import config
from activity import whatsnew as activity_whatsnew
from alerts import alert as _alert
from kb_stats import kb_snapshot
from secretary import run_pass
from store import _git, push_mirror


def _last_secretary_age(repo) -> float | None:
    """Seconds since the last secretary commit (curator liveness), or None."""
    out = _git(repo, "log", "--format=%ct", f"--author={config.SECRETARY_IDENTITY[1]}",
               "-1", check=False).stdout.strip()
    return (time.time() - float(out)) if out else None


def mirror_lag(repo) -> int | None:
    """How many commits local HEAD is ahead of the mirror remote — i.e. how much
    KB history would be lost if this box died right now. None = no mirror wired."""
    remotes = _git(repo, "remote", check=False).stdout.split()
    if config.MIRROR_REMOTE not in remotes:
        return None
    out = _git(repo, "ls-remote", config.MIRROR_REMOTE, "HEAD", check=False).stdout.split()
    remote_sha = out[0] if out else ""
    if not remote_sha:  # empty remote: everything local is unbacked
        r = _git(repo, "rev-list", "--count", "HEAD", check=False).stdout.strip()
    else:
        r = _git(repo, "rev-list", "--count", f"{remote_sha}..HEAD", check=False).stdout.strip()
    try:
        return int(r)
    except ValueError:
        return None


def wake(repo) -> dict:
    out = {"name": config.NAME, "woke": time.time()}
    # pull the mirror (the one event the box can't see) + reconcile if it moved
    try:
        remotes = _git(repo, "remote", check=False).stdout.split()
        if config.MIRROR_REMOTE in remotes:
            before = _git(repo, "rev-parse", "HEAD", check=False).stdout.strip()
            _git(repo, "pull", "--ff-only", config.MIRROR_REMOTE, check=False)
            after = _git(repo, "rev-parse", "HEAD", check=False).stdout.strip()
            if before != after:
                out["mirror"] = "pulled new commits"
                res = run_pass(repo)
                status = res.get("status") if isinstance(res, dict) else "unknown"
                out["reconcile"] = status
                # benign run_pass statuses: committed, noop, skipped (single-flight), deferred (OCC)
                if status not in ("committed", "noop", "skipped", "deferred"):
                    _alert(f"reconcile failed: {res}")
            else:
                out["mirror"] = "up to date"
        else:
            out["mirror"] = "no remote"
    except Exception as e:  # noqa: BLE001
        out["mirror_error"] = str(e)
        _alert(f"wake error: {e}")
    # backup health: local commits the mirror doesn't have = data at risk
    try:
        lag = mirror_lag(repo)
        if lag:
            push_mirror(repo)           # try to self-heal before crying wolf
            lag = mirror_lag(repo)
        if lag:
            out["mirror_lag"] = lag
            _alert(f"mirror is {lag} commit(s) behind — backup pushes are failing "
                   f"(check the deploy key / remote); the KB is at risk if this box dies")
        elif lag == 0:
            out["mirror_lag"] = 0
    except Exception as e:  # noqa: BLE001
        out["mirror_lag_error"] = str(e)
    # liveness + inventory
    age = _last_secretary_age(repo)
    out["last_curation_secs_ago"] = round(age) if age is not None else None
    out.update(kb_snapshot(repo))
    return out


def digest(repo) -> str:
    """The weekly team digest — inventory + what changed. Posted to the alert
    webhook by `wake.py --digest` (schedule it weekly); also just printable."""
    snap = kb_snapshot(repo)
    head = (f"Weekly digest — {config.NAME}: {snap['curated_facts']} curated fact(s), "
            f"{snap['open_contradictions']} open dispute(s), "
            f"{snap.get('stale_facts', 0)} stale fact(s) awaiting re-confirm.")
    body = activity_whatsnew(repo, 7)
    lag = mirror_lag(repo)
    tail = f"\n\nWARNING: mirror is {lag} commit(s) behind — backups failing." if lag else ""
    return f"{head}\n\n{body}{tail}"


def main():
    if "--digest" in sys.argv[1:]:
        text = digest(config.KB_REPO)
        _alert(text)
        print(text)
        return 0
    print(json.dumps(wake(config.KB_REPO)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
