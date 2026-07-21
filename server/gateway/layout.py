"""Single source of truth for the dir-per-type OKF layout."""
from pathlib import Path

INBOX = "_inbox"
SUPERSEDED = "_superseded"
CONTRA = "_contradictions"
CONTRA_RESOLVED = "_contradictions/resolved"
SOURCES = "_sources"
RESERVED = {"README.md", "index.md", "log.md"}

# OKF `type` -> directory. Unknown/Fact fall back to reference.
TYPE_DIRS = {
    "Architecture": "architecture",
    "Convention": "conventions",
    "Decision": "decisions",
    "Gotcha": "gotchas",
    "Runbook": "runbooks",
    "Reference": "reference",
    "Fact": "reference",
}
_DISPLAY_ORDER = ["architecture", "conventions", "decisions", "gotchas", "runbooks", "reference"]


def all_type_dirs() -> list[str]:
    return list(_DISPLAY_ORDER)


def type_dir(concept_type: str | None) -> str:
    return TYPE_DIRS.get((concept_type or "").strip(), "reference")


def is_concept(path: Path, repo: Path) -> bool:
    if path.name in RESERVED or path.suffix != ".md":
        return False
    rel = path.relative_to(repo)
    if len(rel.parts) < 2:  # concepts live inside a type-dir, never at the repo root
        return False        # (keeps CLAUDE.md and other root docs out of the bundle)
    return not any(part.startswith((".", "_")) for part in rel.parts[:-1])


def concept_files(repo: Path) -> list[Path]:
    return sorted(p for p in repo.rglob("*.md") if is_concept(p, repo))


def source_files(repo: Path) -> list[Path]:
    """Archived raw source docs (meeting transcripts, PRDs). An internal `_`-dir, so
    these are NOT concepts — they never get curated, only indexed as a search fallback."""
    d = repo / SOURCES
    return sorted(d.glob("*.md")) if d.is_dir() else []
