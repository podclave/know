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


def topics_summary(repo: Path, name: str = "know", max_chars: int = 1500) -> str:
    """One screen of 'what this brain covers' — deterministic, cheap, honest.
    Injected as ambient session context, so it must stay compact and skimmable."""
    from store import parse_md
    repo = Path(repo)
    curated, raw = fact_counts(repo)
    if curated == 0 and raw == 0:
        return f"The team brain '{name}' is empty — nothing has been saved yet."
    groups: dict[str, list] = {}
    tag_counts: dict[str, int] = {}
    d = repo / "curated"
    if d.is_dir():
        for f in sorted(d.glob("*.md")):
            if f.name == "index.md":
                continue
            meta, _ = parse_md(f.read_text())
            groups.setdefault(str(meta.get("type") or "Fact"), []).append(
                str(meta.get("title") or f.stem))
            for t in (meta.get("tags") or []):
                tag_counts[str(t)] = tag_counts.get(str(t), 0) + 1
    snap = kb_snapshot(repo)
    lines = [f"Team brain '{name}': {curated} curated fact(s)"
             + (f", {raw} awaiting curation" if raw else "") + "."]
    for typ in sorted(groups):
        titles = groups[typ]
        shown = "; ".join(titles[:6]) + (" …" if len(titles) > 6 else "")
        lines.append(f"- {typ} ({len(titles)}): {shown}")
    if tag_counts:
        top = sorted(tag_counts, key=lambda k: (-tag_counts[k], k))[:8]
        lines.append("Top tags: " + ", ".join(top))
    if snap["open_contradictions"]:
        lines.append(f"{snap['open_contradictions']} open dispute(s) — "
                     "list them with the `contradictions` tool.")
    if snap.get("stale_facts"):
        lines.append(f"{snap['stale_facts']} fact(s) past the staleness threshold — "
                     "`/know:review` walks through re-confirming them.")
    text = "\n".join(lines)
    return text if len(text) <= max_chars else text[: max_chars - 2] + " …"
