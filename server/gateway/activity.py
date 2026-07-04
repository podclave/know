"""What's-new + recent activity, read straight off the KB git history.

Deterministic and free — this is the 'shared context becomes push, not pull'
surface: the whatsnew tool, /know:whatsnew, the weekly digest, and the viewer
status strip all read from here. Newest mention of a path wins (git log order)."""
from pathlib import Path

from config import BOT_EMAILS
from store import _git


def _log_entries(repo: Path, days: int, paths: tuple):
    """[(path, status_letter, who, date)] newest-first for commits touching `paths`."""
    out = _git(repo, "log", f"--since={days} days ago", "--date=short",
               "--format=%x01%an%x09%ae%x09%ad", "--name-status", "--", *paths,
               check=False).stdout
    who = when = ""
    entries = []
    for line in out.splitlines():
        if line.startswith("\x01"):
            an, ae, ad = (line[1:].split("\t") + ["", ""])[:3]
            who = "the secretary" if ae in BOT_EMAILS else (an or "unknown")
            when = ad
            continue
        if "\t" not in line:
            continue
        status, rest = line.split("\t", 1)
        entries.append((rest.split("\t")[-1], status[:1], who, when))
    return entries


def whatsnew(repo: Path, days: int = 7) -> str:
    seen, added, updated, disputes, resolved = set(), [], [], [], []
    for path, status, who, when in _log_entries(repo, days, ("curated/", "contradictions/")):
        name = Path(path).name
        if path in seen or name in (".gitkeep", "index.md"):
            continue
        seen.add(path)
        line = f"- {name} — {when} by {who}"
        if path.startswith("curated/"):
            (added if status == "A" else updated).append(line)
        elif path.startswith("contradictions/resolved/"):
            resolved.append(line)
        elif path.startswith("contradictions/"):
            disputes.append(line)
    if not (added or updated or disputes or resolved):
        return f"No changes to the team brain in the last {days} day(s)."
    parts = [f"Team brain changes in the last {days} day(s):"]
    for title, rows in (("New facts", added), ("Updated facts", updated),
                        ("Disputes filed", disputes), ("Disputes resolved", resolved)):
        if rows:
            parts.append(f"\n{title}:\n" + "\n".join(rows))
    return "\n".join(parts)


def recent_concepts(repo: Path, n: int = 5) -> list:
    """The n most recently touched curated concepts: [(filename, date)]."""
    out = []
    for path, _status, _who, when in _log_entries(repo, 3650, ("curated/",)):
        name = Path(path).name
        if name in (".gitkeep", "index.md") or any(name == m for m, _ in out):
            continue
        out.append((name, when))
        if len(out) >= n:
            break
    return out
