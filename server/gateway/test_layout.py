# server/gateway/test_layout.py
from pathlib import Path
import layout

def test_type_dir_maps_known_and_falls_back():
    assert layout.type_dir("Decision") == "decisions"
    assert layout.type_dir("Architecture") == "architecture"
    assert layout.type_dir("Fact") == "reference"
    assert layout.type_dir(None) == "reference"
    assert layout.type_dir("Nonsense") == "reference"

def test_concept_files_excludes_internal_and_reserved(tmp_path: Path):
    (tmp_path / "decisions").mkdir()
    (tmp_path / "_inbox").mkdir()
    (tmp_path / ".git").mkdir()
    (tmp_path / "decisions" / "a.md").write_text("---\ntype: Decision\n---\nx")
    (tmp_path / "README.md").write_text("map")
    (tmp_path / "index.md").write_text("map")
    (tmp_path / "_inbox" / "b.md").write_text("---\n---\nraw")
    (tmp_path / ".git" / "c.md").write_text("junk")
    found = {p.name for p in layout.concept_files(tmp_path)}
    assert found == {"a.md"}

def test_concept_files_excludes_root_level_docs(tmp_path: Path):
    # root-level markdown (e.g. the methodology file) is never a concept — concepts
    # live inside a type-dir, so deterministic finalization never mangles CLAUDE.md.
    (tmp_path / "decisions").mkdir()
    (tmp_path / "decisions" / "a.md").write_text("---\ntype: Decision\n---\nx")
    (tmp_path / "CLAUDE.md").write_text("# methodology")
    (tmp_path / "notes.md").write_text("loose root note")
    found = {p.name for p in layout.concept_files(tmp_path)}
    assert found == {"a.md"}
    assert not layout.is_concept(tmp_path / "CLAUDE.md", tmp_path)


def test_concept_files_keeps_underscore_prefixed_filename(tmp_path):
    (tmp_path / "decisions").mkdir()
    (tmp_path / "decisions" / "_draft.md").write_text("---\ntype: Decision\n---\nx")
    (tmp_path / "_inbox").mkdir()
    (tmp_path / "_inbox" / "_raw.md").write_text("---\n---\nr")
    found = {str(p.relative_to(tmp_path)) for p in layout.concept_files(tmp_path)}
    assert "decisions/_draft.md" in found      # underscore filename under a real type-dir: kept
    assert "_inbox/_raw.md" not in found        # still excluded: it's under an internal dir


def test_source_files_finds_sources(tmp_path):
    (tmp_path / "_sources").mkdir()
    (tmp_path / "_sources" / "meeting-notes-x.md").write_text("---\ntype: Source\n---\nbody")
    (tmp_path / "decisions").mkdir()
    (tmp_path / "decisions" / "d.md").write_text("---\ntype: Decision\n---\nbody")
    assert [p.name for p in layout.source_files(tmp_path)] == ["meeting-notes-x.md"]

def test_sources_are_not_concepts(tmp_path):
    p = tmp_path / "_sources" / "meeting-notes-x.md"
    p.parent.mkdir(); p.write_text("x")
    assert layout.is_concept(p, tmp_path) is False

def test_source_files_absent_dir_is_empty(tmp_path):
    assert layout.source_files(tmp_path) == []
