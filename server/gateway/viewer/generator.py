"""Render the curated OKF bundle as a single self-contained interactive graph (HTML).

Adapted from the OKF reference visualizer
(github.com/GoogleCloudPlatform/knowledge-catalog, okf/src/enrichment_agent/viewer,
Apache-2.0 — see NOTICE). Changes: parse frontmatter with know's own `store.parse_md`
(no enrichment_agent dependency), use know's concept-type palette, and return the HTML
as a string for on-demand serving rather than writing a file. The bundled viz.html /
viz.css / viz.js are the upstream assets, vendored verbatim.
"""
from __future__ import annotations

import html as _html
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from store import parse_md

_DIR = Path(__file__).parent
_INDEX_NAME = "index.md"
_LINK_RE = re.compile(r"\]\(([^)\s]+\.md)(?:#[A-Za-z0-9_\-]*)?\)")

# know concept types -> node colors (unknown types fall back to slate).
_TYPE_PALETTE = {
    "Fact": "#3b82f6",
    "Decision": "#8b5cf6",
    "Convention": "#10b981",
    "Gotcha": "#ef4444",
    "Runbook": "#f59e0b",
    "Architecture": "#06b6d4",
    "Reference": "#64748b",
}
_DEFAULT_NODE_COLOR = "#94a3b8"


@dataclass
class Concept:
    id: str
    type: str
    title: str
    description: str
    resource: str
    tags: list[str]
    body: str
    links_to: list[str] = field(default_factory=list)

    def to_node(self) -> dict[str, Any]:
        return {"data": {
            "id": self.id, "label": self.title or self.id, "type": self.type,
            "description": self.description, "resource": self.resource, "tags": self.tags,
            "color": _TYPE_PALETTE.get(self.type, _DEFAULT_NODE_COLOR),
            "size": 30 + min(60, len(self.body) // 200)}}


def _extract_links(body: str, doc_dir: Path, bundle_root: Path) -> list[str]:
    out, seen = [], set()
    root = bundle_root.resolve()
    for m in _LINK_RE.finditer(body):
        target = m.group(1)
        if "://" in target or target.startswith("/"):
            continue
        try:
            resolved = (doc_dir / target).resolve().relative_to(root)
        except ValueError:
            continue
        rel = resolved.as_posix()
        if rel.endswith(".md"):
            rel = rel[:-3]
        if rel and rel not in seen:
            seen.add(rel)
            out.append(rel)
    return out


def _walk_concepts(bundle_root: Path) -> list[Concept]:
    concepts = []
    for md_path in sorted(bundle_root.rglob("*.md")):
        if md_path.name == _INDEX_NAME:
            continue
        rel = md_path.relative_to(bundle_root).with_suffix("")
        fm, body = parse_md(md_path.read_text(encoding="utf-8"))
        fm = fm or {}
        tags = fm.get("tags") or []
        if not isinstance(tags, list):
            tags = [str(tags)]
        concepts.append(Concept(
            id="/".join(rel.parts), type=str(fm.get("type") or "Unknown"),
            title=str(fm.get("title") or "/".join(rel.parts)),
            description=str(fm.get("description") or ""),
            resource=str(fm.get("resource") or ""),
            tags=[str(t) for t in tags], body=body or "",
            links_to=_extract_links(body or "", md_path.parent, bundle_root)))
    return concepts


def _build_graph(concepts: list[Concept]) -> dict[str, Any]:
    ids = {c.id for c in concepts}
    edges, seen = [], set()
    for c in concepts:
        for target in c.links_to:
            if target == c.id or target not in ids or (c.id, target) in seen:
                continue
            seen.add((c.id, target))
            edges.append({"data": {"id": f"{c.id}__{target}", "source": c.id, "target": target}})
    return {"nodes": [c.to_node() for c in concepts], "edges": edges,
            "bodies": {c.id: c.body for c in concepts},
            "types": sorted({c.type for c in concepts}), "palette": _TYPE_PALETTE}


def _status_panel(status: dict) -> str:
    """A self-contained fixed footer: open disputes, recent changes, stale count.
    Server-rendered, inline CSS, no JS — keeps the viewer's no-backend property."""
    disputes = [_html.escape(str(d)) for d in (status.get("open_contradictions") or [])]
    recent = [(_html.escape(str(n)), _html.escape(str(w)))
              for n, w in (status.get("recent") or [])]
    stale = int(status.get("stale") or 0)
    drows = "".join(f"<li>{d}</li>" for d in disputes) or "<li>none</li>"
    rrows = "".join(f"<li>{n} <small>({w})</small></li>" for n, w in recent) or "<li>none</li>"
    return (
        '<div id="know-status">'
        f'<details><summary>{len(disputes)} open dispute(s)</summary><ul>{drows}</ul></details>'
        f'<details><summary>recent changes</summary><ul>{rrows}</ul></details>'
        f'<span>{stale} stale fact(s)</span>'
        '</div>'
        '<style>#know-status{position:fixed;bottom:0;left:0;right:0;display:flex;'
        'gap:1.5em;align-items:flex-end;padding:.45em .9em;font:12px system-ui;'
        'background:rgba(15,23,42,.92);color:#e2e8f0;z-index:50}'
        '#know-status ul{margin:.3em 0 0;padding-left:1.2em;max-height:30vh;overflow:auto}'
        '#know-status details{cursor:pointer}#know-status summary{outline:none}</style>'
    )


def generate_html(bundle_root: Path, bundle_name: str = "know", status: dict | None = None) -> str:
    """Walk the OKF bundle at `bundle_root` and return a single self-contained HTML
    visualization (no backend; cytoscape + marked load from CDN in the browser).
    If `status` is given, a server-rendered no-JS status strip (open disputes, recent
    changes, stale count) is inserted just before </body>."""
    bundle_root = Path(bundle_root)
    concepts = _walk_concepts(bundle_root) if bundle_root.is_dir() else []
    graph = _build_graph(concepts)
    template = (_DIR / "templates" / "viz.html").read_text(encoding="utf-8")
    css = (_DIR / "static" / "viz.css").read_text(encoding="utf-8")
    js = (_DIR / "static" / "viz.js").read_text(encoding="utf-8")
    html_out = (template
                .replace("/*__VIZ_CSS__*/", css)
                .replace("/*__VIZ_JS__*/", js)
                .replace("__BUNDLE_NAME__", json.dumps(bundle_name))
                .replace("__BUNDLE_DATA__", json.dumps(graph)))
    if status:
        html_out = html_out.replace("</body>", _status_panel(status) + "</body>", 1)
    return html_out
