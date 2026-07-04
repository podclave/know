"""Deterministic KB inventory — cheap counts for healthz/wake/recall observables."""
import os
from datetime import datetime, timezone
from pathlib import Path


STALE_DAYS_DEFAULT = 365


def stale_days() -> int:
    """Staleness threshold in days (KNOW_STALE_DAYS env; per-team dial, see docs/TUNING.md)."""
    try:
        return max(1, int(os.environ.get("KNOW_STALE_DAYS", "") or STALE_DAYS_DEFAULT))
    except ValueError:
        return STALE_DAYS_DEFAULT


def fact_age_days(meta: dict) -> int | None:
    ts = str(meta.get("timestamp") or "").strip()
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return max(0, (datetime.now(timezone.utc) - dt).days)


def stale_facts(repo: Path, days: int | None = None) -> list:
    """Curated facts older than the threshold: [(filename, title, age_days)], oldest last-touched
    wins honesty — a 'true-for-now' fact past this age deserves a re-confirm (see /know:review)."""
    from store import parse_md
    days = days or stale_days()
    out = []
    d = Path(repo) / "curated"
    if not d.is_dir():
        return out
    for f in sorted(d.glob("*.md")):
        if f.name == "index.md":
            continue
        meta, _ = parse_md(f.read_text())
        age = fact_age_days(meta)
        if age is not None and age > days:
            out.append((f.name, str(meta.get("title") or f.stem), age))
    return out


def _md_count(repo: Path, sub: str, *, exclude_index: bool = False) -> int:
    d = repo / sub
    if not d.is_dir():
        return 0
    files = list(d.glob("*.md"))
    if exclude_index:
        files = [f for f in files if f.name != "index.md"]
    return len(files)


def fact_counts(repo: Path) -> tuple[int, int]:
    """Return (curated_count, raw_count), excluding curated/index.md."""
    return _md_count(repo, "curated", exclude_index=True), _md_count(repo, "raw")


def secretary_behind(curated: int, raw: int) -> bool:
    """True when raw backlog is large relative to curated — secretary may be behind."""
    return bool(raw and (curated == 0 or raw > max(5, curated * 3)))


def kb_snapshot(repo: Path) -> dict:
    """A cheap inventory snapshot for operators (no agent calls)."""
    curated, raw = fact_counts(repo)
    contra_dir = repo / "contradictions"
    open_contra = 0
    if contra_dir.is_dir():
        open_contra = len([f for f in contra_dir.glob("*.md") if f.is_file()])
    return {
        "curated_facts": curated,
        "raw_backlog": raw,
        "open_contradictions": open_contra,
        "secretary_behind": secretary_behind(curated, raw),
        "stale_facts": len(stale_facts(repo)),
    }
