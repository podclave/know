"""KB inventory helpers."""
import kb_stats, layout, store


def test_fact_counts_and_snapshot(tmp_path):
    s = store.GitStore(tmp_path); s.ensure_layout()
    (tmp_path / "decisions" / "d1.md").write_text(store.render_md({"type":"Decision","title":"D1"}, "x"))
    (tmp_path / "_inbox" / "r1.md").write_text(store.render_md({"title":"R1"}, "y"))
    (tmp_path / "_contradictions").mkdir(exist_ok=True)
    (tmp_path / "_contradictions" / "c1.md").write_text("---\n---\ndispute")
    curated, raw = kb_stats.fact_counts(tmp_path)
    assert (curated, raw) == (1, 1)
    snap = kb_stats.kb_snapshot(tmp_path)
    assert snap["curated_facts"] == 1 and snap["raw_backlog"] == 1
    assert snap["open_contradictions"] == 1


def test_secretary_behind_heuristic():
    assert kb_stats.secretary_behind(1, 0) is False
    assert kb_stats.secretary_behind(1, 8) is True
    assert kb_stats.secretary_behind(0, 3) is True


def test_kb_snapshot_open_contradictions(tmp_path):
    s = store.GitStore(tmp_path); s.ensure_layout()
    (tmp_path / "_contradictions" / "dispute.md").write_text("open\n")
    resolved = tmp_path / "_contradictions" / "resolved"
    resolved.mkdir()
    (resolved / "old.md").write_text("closed\n")
    snap = kb_stats.kb_snapshot(tmp_path)
    assert snap["open_contradictions"] == 1
