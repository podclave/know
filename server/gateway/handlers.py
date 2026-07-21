"""Keyless dispatch target for the daemon. No agent, no key."""
import os
import subprocess
import threading
from pathlib import Path

import config
import kb_stats
import layout
import secretary
from fts import FtsIndex
from store import GitStore

EMPTY_NOTE = ("The brain is empty — nothing has been captured yet. "
              "Save durable facts with `know save`.")


class Handlers:
    def __init__(self, repo: Path):
        self.repo = Path(repo)
        self._write_lock = threading.Lock()
        # `ensure_layout` (which `git init`s if needed) must run before the
        # FtsIndex is constructed: FtsIndex.__init__ mkdir's the parent of
        # its db path, and since config.index_db() lives under repo/.git,
        # that would otherwise pre-create `.git` as a plain directory and
        # make GitStore.ensure_layout() skip `git init` on a fresh repo.
        self.store = GitStore(self.repo)
        self.store.ensure_layout()
        self.index = FtsIndex(config.index_db(self.repo))
        self.store.index = self.index
        if not config.index_db(self.repo).exists():
            try:
                self.index.rebuild(self.repo)
            except Exception:
                pass

    def _disputed(self) -> set[str]:
        out = set()
        for rec in secretary.contradiction_records(self.repo):
            t = rec.get("target")
            if t:
                out.add(t)
        return out

    def search(self, query: str, limit: int = 8) -> dict:
        curated, raw = kb_stats.fact_counts(self.repo)
        has_sources = len(layout.source_files(self.repo)) > 0
        empty = curated == 0 and raw == 0 and not has_sources
        hits = [] if empty else self.index.search(query, limit=limit, disputed=self._disputed())
        source_hits = [] if empty else self.index.search_sources(query, limit=3)
        return {"query": query, "hits": hits, "source_hits": source_hits, "curated": curated, "raw": raw,
                "root": str(self.repo),  # so a caller can open the right file, not guess the KB root
                "empty": empty, "secretary_behind": kb_stats.secretary_behind(curated, raw),
                "note": EMPTY_NOTE if empty else ""}

    def save(self, title, body, type=None, tags=None, source=None, user="anonymous") -> dict:
        with self._write_lock:
            res = self.store.save(title, body, type=type, tags=tags, source=source, attribution=user)
        self._trigger_curation()
        return res

    def file(self, title, body, kind="doc", source="pasted", id=None,
             date=None, user="anonymous") -> dict:
        with self._write_lock:
            return self.store.file_source(title, body, kind=kind, source=source,
                                          id=id, date=date, attribution=user)

    def list(self, filt=None) -> dict:
        return self.store.list(filt)

    def supersede(self, fact_id, by=None, user="anonymous") -> dict:
        with self._write_lock:
            return self.store.supersede(fact_id, by=by, attribution=user)

    def contradictions(self) -> dict:
        return {"records": secretary.contradiction_records(self.repo)}

    def resolve(self, ident, decision, correction=None, note=None, user="anonymous") -> dict:
        with self._write_lock:
            return secretary.resolve_contradiction(self.repo, ident, decision,
                                                    text=correction, note=note, actor=user)

    def _trigger_curation(self) -> None:
        if os.environ.get("KNOW_NO_SYSTEMD") == "1":
            return
        try:
            subprocess.run(["systemctl", "start", "--no-block", "know-secretary.service"],
                           check=False, capture_output=True, timeout=5)
        except Exception:
            pass
