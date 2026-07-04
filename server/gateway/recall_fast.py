"""Deterministic fast-path recall — keyword scoring over the curated OKF bundle.

Most recall queries name the thing they want ("what database do we use"); those
should not cost an agent run. Score query tokens against each concept doc's
frontmatter + body; a STRONG hit returns the docs verbatim (they are written to be
self-contained — the CALLING model synthesizes). WEAK hits become candidate hints
for the agent path; NONE falls through untouched. DISPUTED + staleness flags are
computed here deterministically, never left to a model."""
from pathlib import Path
import re

from kb_stats import fact_age_days, stale_days

_STOP = {"the", "and", "for", "with", "that", "this", "from", "what", "how", "why",
         "where", "when", "who", "our", "are", "does", "did", "can", "could",
         "should", "would", "about", "know", "team", "have", "has", "was", "you",
         "use", "uses", "using", "any", "all", "get", "want", "need", "tell"}


def _tokens(query: str) -> list:
    return [t for t in re.findall(r"[a-z0-9]+", query.lower())
            if len(t) > 2 and t not in _STOP]


def _words(s: str) -> set:
    return set(re.findall(r"[a-z0-9]+", s.lower()))


def _doc_score(tokens: list, meta: dict, body: str) -> tuple[int, float]:
    """(weighted score, coverage). Per token: title hit=3, tag/description hit=2,
    body hit=1 — whole-word membership, not substring, so 'api' never matches
    'rapid'. Coverage = fraction of query tokens present anywhere in the doc."""
    title = _words(str(meta.get("title", "")))
    desc = _words(str(meta.get("description", "")))
    tags = _words(" ".join(str(t) for t in (meta.get("tags") or [])))
    b = _words(body)
    score = covered = 0
    for t in tokens:
        w = 3 if t in title else 2 if (t in tags or t in desc) else 1 if t in b else 0
        score += w
        covered += bool(w)
    return score, (covered / len(tokens) if tokens else 0.0)


def _open_dispute_targets(repo: Path) -> set:
    from store import parse_md
    d = repo / "contradictions"
    out = set()
    if d.is_dir():
        for f in d.glob("*.md"):
            meta, _ = parse_md(f.read_text())
            tgt = str(meta.get("target", "")).strip()
            if tgt:
                out.add(tgt if tgt.endswith(".md") else f"{tgt}.md")
    return out


def _render_doc(f: Path, meta: dict, body: str, disputed: set, threshold: int) -> str:
    bits = [str(meta.get("type", "Fact"))]
    authors = meta.get("authors") or ([meta.get("author")] if meta.get("author") else [])
    if authors:
        bits.append("by " + ", ".join(str(a) for a in authors))
    ts = str(meta.get("timestamp", ""))[:10]
    if ts:
        bits.append(f"saved {ts}")
    age = fact_age_days(meta)
    if age is not None and age > threshold:
        bits.append(f"{age} days old — may be stale, worth re-confirming")
    head = f"### {meta.get('title', f.stem)}  ({'; '.join(bits)})"
    warn = ("**DISPUTED — an open contradiction targets this fact; "
            "get it resolved before relying on it.**\n" if f.name in disputed else "")
    return f"{head}\n{warn}{body.strip()}"


def fast_recall(repo: Path, query: str) -> tuple:
    from store import parse_md
    repo = Path(repo)
    toks = _tokens(query)
    d = repo / "curated"
    if not toks or not d.is_dir():
        return None, "none"
    scored = []
    for f in sorted(d.glob("*.md")):
        if f.name == "index.md":
            continue
        meta, body = parse_md(f.read_text())
        s, cov = _doc_score(toks, meta, body)
        if s:
            scored.append((s, cov, f, meta, body))
    if not scored:
        return None, "none"
    scored.sort(key=lambda x: (-x[0], x[2].name))
    top_score, top_cov = scored[0][0], scored[0][1]
    # strong = the top doc covers most of the query AND matched on identity
    # fields (title/tags/description), not just a body word.
    strong = top_cov >= 0.6 and top_score >= 3
    picks = ([x for x in scored[:5] if x[1] >= 0.5] or scored[:1]) if strong else scored[:3]
    disputed = _open_dispute_targets(repo)
    threshold = stale_days()
    text = "\n\n".join(_render_doc(f, m, b, disputed, threshold)
                       for _s, _c, f, m, b in picks)
    return text, ("strong" if strong else "weak")
