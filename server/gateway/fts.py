"""SQLite FTS5 index over concept docs. A derived cache — rebuildable from the repo."""
import sqlite3
from pathlib import Path

import layout
import store

_SCHEMA = (
    "CREATE VIRTUAL TABLE IF NOT EXISTS concepts USING fts5("
    "path UNINDEXED, title, type UNINDEXED, tags, body);"
)

_SOURCES_SCHEMA = (
    "CREATE VIRTUAL TABLE IF NOT EXISTS sources USING fts5("
    "path UNINDEXED, title, kind UNINDEXED, source UNINDEXED, date UNINDEXED, body);"
)


class FtsIndex:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    def _conn(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.db_path)
        con.execute(_SCHEMA)
        con.execute(_SOURCES_SCHEMA)
        return con

    def _row(self, repo: Path, path: Path):
        meta, body = store.parse_md(path.read_text())
        rel = str(path.relative_to(repo))
        tags = " ".join(meta.get("tags") or []) if isinstance(meta.get("tags"), list) else str(meta.get("tags") or "")
        return (rel, meta.get("title") or path.stem, meta.get("type") or "", tags, body)

    def _source_row(self, repo: Path, path: Path):
        meta, body = store.parse_md(path.read_text())
        rel = str(path.relative_to(repo))
        kind = meta.get("kind") or meta.get("type") or ""
        return (rel, meta.get("title") or path.stem, str(kind),
                str(meta.get("source") or ""), str(meta.get("date") or ""), body)

    def rebuild(self, repo: Path) -> int:
        con = self._conn()
        try:
            con.execute("DELETE FROM concepts;")
            paths = list(layout.concept_files(repo))
            inbox = Path(repo) / layout.INBOX
            if inbox.is_dir():
                paths += sorted(inbox.glob("*.md"))
            rows = [self._row(repo, p) for p in paths]
            con.executemany("INSERT INTO concepts(path,title,type,tags,body) VALUES (?,?,?,?,?);", rows)
            con.execute("DELETE FROM sources;")
            srows = [self._source_row(repo, p) for p in layout.source_files(repo)]
            con.executemany(
                "INSERT INTO sources(path,title,kind,source,date,body) VALUES (?,?,?,?,?,?);",
                srows)
            con.commit()
            return len(rows)
        finally:
            con.close()

    def upsert(self, repo: Path, rel_path: str) -> None:
        con = self._conn()
        try:
            con.execute("DELETE FROM concepts WHERE path = ?;", (rel_path,))
            p = repo / rel_path
            if p.exists():
                con.execute("INSERT INTO concepts(path,title,type,tags,body) VALUES (?,?,?,?,?);",
                            self._row(repo, p))
            con.commit()
        finally:
            con.close()

    def delete(self, rel_path: str) -> None:
        con = self._conn()
        try:
            con.execute("DELETE FROM concepts WHERE path = ?;", (rel_path,))
            con.commit()
        finally:
            con.close()

    def search(self, query: str, limit: int = 8, disputed: set[str] | None = None) -> list[dict]:
        disputed = disputed or set()
        con = self._conn()
        try:
            # OR the terms (not FTS5's implicit AND) and let bm25 rank: a doc matching
            # most terms surfaces even when one query word is absent — forgiving recall
            # over exact-match. bm25 (IDF-weighted) still floats the best matches first.
            tokens = [t.replace('"', '') for t in query.split()]
            match = " OR ".join(f'"{t}"' for t in tokens if t)
            if not match:
                return []
            cur = con.execute(
                "SELECT path, title, type, bm25(concepts) AS score, "
                "snippet(concepts, 4, '[', ']', '…', 12) AS snip "
                "FROM concepts WHERE concepts MATCH ? ORDER BY score LIMIT ?;",
                (match, limit),
            )
            out = []
            for path, title, type_, score, snip in cur.fetchall():
                out.append({"path": path, "title": title, "type": type_,
                            "score": float(score), "snippet": snip,
                            "disputed": path in disputed})
            return out
        except sqlite3.OperationalError:
            return []
        finally:
            con.close()

    def upsert_source(self, repo: Path, rel_path: str) -> None:
        con = self._conn()
        try:
            con.execute("DELETE FROM sources WHERE path = ?;", (rel_path,))
            p = repo / rel_path
            if p.exists():
                con.execute(
                    "INSERT INTO sources(path,title,kind,source,date,body) VALUES (?,?,?,?,?,?);",
                    self._source_row(repo, p))
            con.commit()
        finally:
            con.close()

    def search_sources(self, query: str, limit: int = 3) -> list[dict]:
        con = self._conn()
        try:
            tokens = [t.replace('"', '') for t in query.split()]
            match = " OR ".join(f'"{t}"' for t in tokens if t)
            if not match:
                return []
            # body is column index 5 in the sources table (see _SOURCES_SCHEMA)
            cur = con.execute(
                "SELECT path, title, kind, source, date, bm25(sources) AS score, "
                "snippet(sources, 5, '[', ']', '…', 12) AS snip "
                "FROM sources WHERE sources MATCH ? ORDER BY score LIMIT ?;",
                (match, limit),
            )
            out = []
            for path, title, kind, source, date, score, snip in cur.fetchall():
                out.append({"path": path, "title": title, "kind": kind,
                            "source": source, "date": date,
                            "score": float(score), "snippet": snip})
            return out
        except sqlite3.OperationalError:
            return []
        finally:
            con.close()
