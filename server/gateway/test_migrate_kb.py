from pathlib import Path

import layout
import migrate_kb
import store


def _old_kb(root: Path):
    (root / "raw").mkdir(parents=True)
    (root / "curated").mkdir()
    (root / "contradictions" / "resolved").mkdir(parents=True)
    (root / "_superseded").mkdir()
    (root / "raw" / "r.md").write_text(store.render_md({"title": "Raw one"}, "a raw capture"))
    (root / "curated" / "d.md").write_text(store.render_md({"type": "Decision", "title": "Dec"}, "b"))
    (root / "curated" / "u.md").write_text(store.render_md({"title": "No type"}, "b"))  # -> reference
    (root / "curated" / "index.md").write_text("# old map")
    (root / "contradictions" / "c.md").write_text("---\n---\ndispute")
    (root / "contradictions" / "resolved" / "cr.md").write_text("---\n---\nresolved")
    (root / "_superseded" / "s.md").write_text(store.render_md({"title": "retired"}, "x"))
    (root / "CLAUDE.md").write_text("old methodology")


def test_plan_maps_every_old_location(tmp_path):
    old = tmp_path / "old"
    _old_kb(old)
    target = tmp_path / "kb"
    store.GitStore(target).ensure_layout()
    dests = {src: dest for src, dest, _ in migrate_kb.plan(old, target)}
    assert dests["raw/r.md"] == "_inbox/r.md"
    assert dests["curated/d.md"] == "decisions/d.md"
    assert dests["curated/u.md"] == "reference/u.md"           # unknown/missing type -> reference
    assert dests["curated/index.md"] is None                    # old map dropped
    assert dests["contradictions/c.md"] == "_contradictions/c.md"
    assert dests["contradictions/resolved/cr.md"] == "_contradictions/resolved/cr.md"
    assert dests["_superseded/s.md"] == "_superseded/s.md"
    assert dests["CLAUDE.md"] is None                           # target keeps its new methodology


def test_apply_places_files(tmp_path):
    old = tmp_path / "old"
    _old_kb(old)
    target = tmp_path / "kb"
    store.GitStore(target).ensure_layout()
    rows = migrate_kb.plan(old, target)
    assert migrate_kb.apply_plan(old, target, rows) == 6   # r, d, u, c, cr, s (index.md + CLAUDE.md skipped)
    assert (target / "decisions" / "d.md").exists()
    assert (target / "reference" / "u.md").exists()
    assert (target / "_inbox" / "r.md").exists()
    assert (target / "_contradictions" / "resolved" / "cr.md").exists()
    assert not any("# old map" in p.read_text() for p in target.rglob("*.md"))  # old index dropped
