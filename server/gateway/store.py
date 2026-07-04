"""Git-markdown store — the truth (spec §4). One fact per file, append-only raw/,
secretary-owned curated/+INDEX, never-rm _superseded/. All writes scrubbed for
secrets and committed through the env-pinned wrapper (spec §7.2) so the secretary's
classifier can tell capture/secretary commits from human ones.

Layout:
  raw/<slug>-<hex>.md   append-only capture (minimal frontmatter)
  curated/<slug>.md     secretary-promoted, polished
  _superseded/...       retired facts (moved, never deleted)
  INDEX                 secretary-maintained map of the curated set
  CLAUDE.md             the curation methodology (read by the secretary agent)

Methods are sync (git is blocking); the FastAPI handler runs them off the event
loop via asyncio.to_thread.
"""
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

from config import CAPTURE_IDENTITY, MIRROR_REMOTE, teammate_identity
from scrub import scrub, scrubbed

RAW = "raw"
CURATED = "curated"
SUPERSEDED = "_superseded"
CONTRADICTIONS = "contradictions"
SUBDIRS = (RAW, CURATED, SUPERSEDED, CONTRADICTIONS)


# --- low-level helpers -------------------------------------------------------
def _git(repo: Path, *args, identity=None, check=True) -> subprocess.CompletedProcess:
    cmd = ["git", "-C", str(repo)]
    if identity:
        name, email = identity
        # per-invocation identity — NEVER written to a clonable gitconfig (spec §7.2)
        cmd += ["-c", f"user.name={name}", "-c", f"user.email={email}"]
    cmd += [str(a) for a in args]
    return subprocess.run(cmd, capture_output=True, text=True, check=check)


def commit(repo: Path, message: str, identity, paths=None) -> str | None:
    """Stage and commit under `identity`. Returns the new HEAD sha, or None if there
    was nothing to commit (idempotent re-saves don't error).

    `paths=None` (default) stages everything (`git add -A`) — safe only for callers
    that hold `secretary_lock` (resolve_contradiction, confirm), since that lock is
    mutually exclusive with a running curation pass, so there's no other in-flight
    writer whose uncommitted working-tree state `-A` could sweep in.

    `save`/`supersede` run WITHOUT that lock (capture must stay always-accept, never
    blocked on curation activity), so a curation pass's agent could have an
    as-yet-unreverted forbidden write sitting in the tree (enforce_whitelist only
    runs after the agent returns). Those callers must pass `paths` explicitly: a
    non-empty list stages exactly those paths (`git add --`); an empty list adds
    nothing further (e.g. supersede's `git mv` already staged the rename) — either
    way, a commit here can never contain more than what the caller itself wrote."""
    if paths is None:
        _git(repo, "add", "-A")
    elif paths:
        _git(repo, "add", "--", *paths)
    if _git(repo, "diff", "--cached", "--quiet", check=False).returncode == 0:
        return None
    _git(repo, "commit", "-m", message, identity=identity)
    return _git(repo, "rev-parse", "HEAD").stdout.strip()


def push_mirror(repo: Path) -> None:
    """Best-effort push to the private mirror; a missing/unreachable mirror never
    fails a save (the local repo is the truth, the mirror is a backup)."""
    remotes = _git(repo, "remote", check=False).stdout.split()
    if MIRROR_REMOTE not in remotes:
        return
    _git(repo, "push", MIRROR_REMOTE, "HEAD", check=False)


def _slug(title: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return s[:48].strip("-") or "fact"


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# OKF-recommended fields first (type required; resource omitted — know facts are
# rarely resource-bound), then know extension keys (OKF allows + preserves these).
_FM_ORDER = ("type", "title", "description", "resource", "tags", "timestamp",
             "author", "authors", "surface", "source", "sources", "rejected_claims", "id")


def render_md(meta: dict, body: str) -> str:
    """Emit an OKF concept doc: a YAML frontmatter block + markdown body. Ordered,
    block-style YAML (matches the OKF reference bundles) so any OKF tool can parse it."""
    fm = {}
    for k in _FM_ORDER:
        v = meta.get(k)
        if v not in (None, "", []):
            fm[k] = v
    for k, v in meta.items():  # preserve any extra producer keys (OKF extensions)
        if k not in fm and v not in (None, "", []):
            fm[k] = v
    block = yaml.safe_dump(fm, sort_keys=False, allow_unicode=True,
                           default_flow_style=False).strip()
    return f"---\n{block}\n---\n\n{body.strip()}\n"


def parse_md(text: str):
    """Return (meta dict, body str). Tolerant of files with no frontmatter and of
    malformed YAML (returns {} meta rather than raising)."""
    if not text.startswith("---"):
        return {}, text
    rest = text[3:].lstrip("\n")
    end = rest.find("\n---")
    if end == -1:
        return {}, text
    block, body = rest[:end], rest[end + 4:].lstrip("\n")
    try:
        meta = yaml.safe_load(block) or {}
    except yaml.YAMLError:
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    return meta, body


# --- the store ----------------------------------------------------------------
class GitStore:
    def __init__(self, repo: Path):
        self.repo = Path(repo)

    def ensure_layout(self):
        """Create the repo skeleton if missing (init handled by the installer in
        production; this keeps tests + first-boot self-heal simple)."""
        if not (self.repo / ".git").exists():
            self.repo.mkdir(parents=True, exist_ok=True)
            _git(self.repo, "init", "-q")
        for d in SUBDIRS:
            p = self.repo / d
            p.mkdir(parents=True, exist_ok=True)
            keep = p / ".gitkeep"
            if not any(p.iterdir()):
                keep.write_text("")

    def _find(self, fact_id: str):
        """Locate the file whose frontmatter id == fact_id, in raw/ or curated/."""
        for sub in (CURATED, RAW):
            d = self.repo / sub
            if not d.is_dir():
                continue
            for f in sorted(d.glob("*.md")):
                meta, _ = parse_md(f.read_text())
                if meta.get("id") == fact_id:
                    return f, meta
        return None, None

    def _similar_titles(self, title: str, limit: int = 3) -> list:
        """Jaccard over title tokens vs existing curated+raw titles — a cheap
        save-time duplicate heads-up. The secretary still dedupes for real; this
        just lets the saver course-correct in the moment."""
        toks = {t for t in re.findall(r"[a-z0-9]+", title.lower()) if len(t) > 3}
        if not toks:
            return []
        out = []
        for sub in (CURATED, RAW):
            d = self.repo / sub
            if not d.is_dir():
                continue
            for f in sorted(d.glob("*.md")):
                if f.name == "index.md":
                    continue
                meta, _ = parse_md(f.read_text())
                t2 = str(meta.get("title", ""))
                toks2 = {t for t in re.findall(r"[a-z0-9]+", t2.lower()) if len(t) > 3}
                if not toks2:
                    continue
                j = len(toks & toks2) / len(toks | toks2)
                if j >= 0.5:
                    out.append(t2)
        return out[:limit]

    # --- write tools ---------------------------------------------------------
    def save(self, title, body, type=None, tags=None, source=None,
             attribution="unknown", surface="mcp") -> dict:
        self.ensure_layout()
        title, n_t = scrubbed(title.strip())
        body, n_b = scrubbed(body.strip())
        if n_t + n_b:
            print(f'[know] scrubbed {n_t + n_b} secret-shaped token(s) from "{title}"',
                  file=sys.stderr)
        if not body:
            raise ValueError("empty fact body")
        dupes = self._similar_titles(title)
        fid = os.urandom(4).hex()
        # `type` is OKF's one required field; default to Fact for cheap always-accept
        # capture (the secretary refines it during curation).
        meta = {"type": (type or "Fact").strip() or "Fact", "title": title,
                "tags": [scrub(t) for t in (tags or [])], "timestamp": _now_iso(),
                "author": attribution, "surface": surface,
                "source": scrub(source) if source else None, "id": fid}
        rel = f"{RAW}/{_slug(title)}-{fid}.md"
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render_md(meta, body))
        msg = f"capture: {title} [{attribution}/{surface}]"
        commit(self.repo, msg, CAPTURE_IDENTITY, paths=[rel])
        push_mirror(self.repo)
        return {"status": "saved", "id": fid, "title": title, "path": rel,
                "possible_duplicates": dupes}

    def list(self, filt: str | None = None) -> dict:
        from kb_stats import fact_age_days, stale_days
        self.ensure_layout()
        out = []
        for sub in (CURATED, RAW):
            d = self.repo / sub
            if not d.is_dir():
                continue
            for f in sorted(d.glob("*.md")):
                if f.name == "index.md":  # OKF reserved file, not a concept
                    continue
                meta, _ = parse_md(f.read_text())
                title = meta.get("title", f.stem)
                tags = meta.get("tags") or []
                if filt:
                    hay = (title + " " + " ".join(map(str, tags))).lower()
                    if filt.lower() not in hay:
                        continue
                age = fact_age_days(meta) if sub == CURATED else None
                out.append({"id": meta.get("id", ""), "title": title,
                            "status": sub, "type": meta.get("type", "Fact"),
                            "tags": tags, "age_days": age,
                            "stale": bool(age is not None and age > stale_days())})
        return {"count": len(out), "facts": out}

    def supersede(self, fact_id, by=None, attribution="unknown") -> dict:
        self.ensure_layout()
        f, meta = self._find(fact_id)
        if not f:
            raise ValueError(f"no fact with id {fact_id}")
        dest_dir = self.repo / SUPERSEDED
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / f.name
        # never rm — git mv preserves history
        _git(self.repo, "mv", str(f.relative_to(self.repo)),
             str(dest.relative_to(self.repo)), check=False)
        if not dest.exists():  # not tracked yet (uncommitted) — plain move
            f.rename(dest)
        note = f"superseded by {by}" if by else "superseded"
        msg = f"capture: {note}: {meta.get('title', fact_id)} [{attribution}]"
        commit(self.repo, msg, CAPTURE_IDENTITY, paths=[])
        push_mirror(self.repo)
        return {"status": "superseded", "id": fact_id, "by": by,
                "title": meta.get("title", fact_id)}

    def _find_curated(self, ident: str):
        """Curated fact by frontmatter id, filename stem, or exact title (ci)."""
        want = (ident or "").strip().lower()
        d = self.repo / CURATED
        if not want or not d.is_dir():
            return None, None
        for f in sorted(d.glob("*.md")):
            if f.name == "index.md":
                continue
            meta, _ = parse_md(f.read_text())
            if want in (str(meta.get("id", "")).lower(), f.stem.lower(),
                        str(meta.get("title", "")).strip().lower()):
                return f, meta
        return None, None

    def confirm(self, ident: str, attribution: str = "unknown") -> dict:
        """Human says 'still true': re-stamp freshness and commit as the teammate,
        so the confirmation itself is attributed and human-protected. Holds the
        secretary flock (like resolve_contradiction) so this can never interleave
        with a running curation pass — returns {'status': 'busy'} on contention,
        with NO file write, instead of racing curated/."""
        from secretary import SecretaryBusy, secretary_lock
        self.ensure_layout()
        try:
            with secretary_lock(self.repo):
                f, meta = self._find_curated(ident)
                if not f:
                    raise ValueError(f"no curated fact matching '{ident}' — find one with `list`")
                _, body = parse_md(f.read_text())
                meta["timestamp"] = _now_iso()
                f.write_text(render_md(meta, body))
                title = meta.get("title", f.stem)
                commit(self.repo, f"confirm: {title} [{attribution}]", teammate_identity(attribution))
                push_mirror(self.repo)
                return {"status": "confirmed", "title": title, "path": f.name}
        except SecretaryBusy:
            return {"status": "busy"}
