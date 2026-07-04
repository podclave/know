"""whatsnew/recent over a real tmp git repo — store commits, no agent."""
from pathlib import Path

from activity import recent_concepts, whatsnew
from config import SECRETARY_IDENTITY
from store import GitStore, commit


def _kb(tmp_path) -> Path:
    repo = tmp_path / "kb"
    GitStore(repo).ensure_layout()
    commit(repo, "init", SECRETARY_IDENTITY)
    return repo


def test_whatsnew_reports_new_curated_facts(tmp_path):
    repo = _kb(tmp_path)
    (repo / "curated" / "database.md").write_text("---\ntype: Fact\ntitle: DB\n---\npg\n")
    commit(repo, "secretary: add db", SECRETARY_IDENTITY)
    out = whatsnew(repo, days=7)
    assert "database.md" in out and "the secretary" in out
    assert "New facts" in out


def test_whatsnew_quiet_period(tmp_path):
    repo = _kb(tmp_path)
    assert "No changes" in whatsnew(repo, days=1)


def test_recent_concepts_newest_first_no_index(tmp_path):
    repo = _kb(tmp_path)
    (repo / "curated" / "a.md").write_text("---\ntitle: A\n---\na\n")
    (repo / "curated" / "index.md").write_text("# idx\n")
    commit(repo, "secretary: a", SECRETARY_IDENTITY)
    (repo / "curated" / "b.md").write_text("---\ntitle: B\n---\nb\n")
    commit(repo, "secretary: b", SECRETARY_IDENTITY)
    names = [n for n, _d in recent_concepts(repo, 5)]
    assert names[0] == "b.md" and "index.md" not in names
