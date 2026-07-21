"""Deterministic KB inventory — cheap counts feeding the daemon's search honesty signals."""
from pathlib import Path
import layout


def fact_counts(repo: Path) -> tuple[int, int]:
    curated = len(layout.concept_files(repo))
    inbox = repo / layout.INBOX
    raw = len([p for p in inbox.glob("*.md")]) if inbox.is_dir() else 0
    return curated, raw


def secretary_behind(curated: int, raw: int) -> bool:
    return bool(raw and (curated == 0 or raw > max(5, curated * 3)))


def _open_contradictions(repo: Path) -> int:
    d = repo / layout.CONTRA
    if not d.is_dir():
        return 0
    return len([p for p in d.glob("*.md")])  # excludes resolved/ (subdir)


def kb_snapshot(repo: Path) -> dict:
    """A cheap inventory snapshot for operators (no agent calls)."""
    curated, raw = fact_counts(repo)
    return {"curated_facts": curated, "raw_backlog": raw,
            "open_contradictions": _open_contradictions(repo),
            "secretary_behind": secretary_behind(curated, raw)}
