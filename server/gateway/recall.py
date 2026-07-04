"""Recall — a cheap-tier `claude` agent over the KB repo (spec §5).

The lookup any Claude would do over a project, relocated server-side: run a read-only
agent (Read/Grep/Glob) over the repo via the Claude Agent SDK (see agent.py), curated/
first and raw/ on a miss, and return relevant content. The §5.5 anti-silent-rot
observables (curated-K vs raw-M counts, empty-brain honesty, auth-invalid loud message)
are computed deterministically here — never left to the cheap model.
"""
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import config
from agent import RECALL_BUDGET_USD, collect
from config import KB_REPO, recall_model_id
from kb_stats import fact_counts, secretary_behind
from recall_fast import fast_recall

RECALL_PROMPT = """Your ONLY job is to answer a recall query over this team knowledge base by \
searching the files in this repository. Do NOT take any other action.

The knowledge base layout:
- curated/ — the polished, deduped facts (an OKF bundle; curated/index.md maps it and \
concepts cross-link each other). SEARCH HERE FIRST.
- raw/ — append-only raw captures. Fall through to here only if curated/ doesn't answer it.
- _superseded/ — retired facts. IGNORE these; they are outdated.
- contradictions/ — OPEN, UNRESOLVED disputes (top-level *.md; ignore contradictions/resolved/).

Each fact file has YAML frontmatter (type/title/description/tags/timestamp) and a body. \
Use Grep and Read to find facts relevant to the query. Return the relevant fact \
content concisely, in your own words where helpful, and cite the fact titles.

Honesty rules (critical):
- If you find clearly relevant facts, return them.
- If you find nothing relevant, say so plainly: "No relevant facts found in the \
knowledge base." Do NOT invent or infer facts that aren't written down.
- If you find only loosely related material, return it but flag it as a partial / \
low-confidence match. Never present a guess as an established team fact.
- DISPUTES: check contradictions/ for an OPEN record on whatever your answer is about. \
If one exists, you MUST prominently warn at the top that the fact is DISPUTED and \
unresolved (summarize both sides) — never give a confident single answer when the brain \
itself flags a pending conflict on it.
- When you cite a fact, include its title AND its timestamp; explicitly flag any fact \
older than a year as possibly stale.

QUERY: {query}"""


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _spend_path():
    return config.STATE_DIR / "recall-spend.json"


def _agent_recalls_today() -> int:
    try:
        d = json.loads(_spend_path().read_text())
    except (OSError, ValueError):
        return 0
    return int(d.get("count", 0)) if d.get("date") == _today() else 0


def _note_agent_recall() -> None:
    try:
        config.STATE_DIR.mkdir(parents=True, exist_ok=True)
        _spend_path().write_text(json.dumps(
            {"date": _today(), "count": _agent_recalls_today() + 1}))
    except OSError:
        pass


def _check_spend_cap() -> None:
    """Bound the blast radius of a leaked URL: agent-backed recalls cost real money;
    the deterministic fast path stays unlimited. KNOW_RECALL_DAILY_CAP=0 disables."""
    try:
        cap = int(os.environ.get("KNOW_RECALL_DAILY_CAP", "") or 200)
    except ValueError:
        cap = 200
    if cap > 0 and _agent_recalls_today() >= cap:
        raise RuntimeError(
            f"recall agent budget exhausted — {cap} agent-backed lookups today "
            f"(KNOW_RECALL_DAILY_CAP). Deterministic recall still works: query with "
            f"the fact's own words (titles/tags). Cap resets at midnight UTC.")


def _log_recall(query: str, path: str, strength: str, chars: int, cost=None) -> None:
    """Append-only recall telemetry (STATE_DIR/recall-log.jsonl) — the raw material
    for eval_recall.py and for judging the fast path's hit rate. Best-effort."""
    try:
        config.STATE_DIR.mkdir(parents=True, exist_ok=True)
        with open(config.STATE_DIR / "recall-log.jsonl", "a") as f:
            f.write(json.dumps({"ts": round(time.time()), "query": query[:200],
                                "path": path, "strength": strength, "chars": chars,
                                "cost_usd": cost}) + "\n")
    except OSError:
        pass


async def recall(query: str, repo: Path | None = None, model: str | None = None,
                 timeout: int = 120) -> str:
    repo = Path(repo or KB_REPO)
    curated, raw = fact_counts(repo)
    # Empty brain: an honest "nothing saved", explicitly NOT a failed lookup (§5.5).
    if curated == 0 and raw == 0:
        return ("(The team knowledge base is empty — nothing has been saved yet. "
                "This is an empty brain, not a failed lookup. If you just learned "
                "something durable, consider calling `save`.)")
    # Tiered dispatch: a deterministic keyword scan of curated/ first. A strong hit
    # (the top doc covers most of the query on identity fields) answers instantly —
    # no agent run. A weak hit still runs the agent, but rides along as a pre-scan
    # hint so the agent reads those candidates first instead of searching blind.
    rendered, strength = fast_recall(repo, query)
    if strength == "strong":
        text = rendered
        path, cost = "fast", None
    else:
        _check_spend_cap()
        model = model or recall_model_id()
        hint = ""
        if strength == "weak" and rendered:
            hint = ("\n\nKeyword pre-scan candidates (from a deterministic scan of "
                    "curated/ — READ these files first and verify/expand before "
                    "searching further):\n" + rendered)
        res = await collect(RECALL_PROMPT.format(query=query) + hint, cwd=repo,
                            model=model, allowed_tools=["Read", "Grep", "Glob"],
                            write=False, max_turns=20, budget=RECALL_BUDGET_USD,
                            timeout=timeout)
        if res.is_error:
            # Distinct, loud auth message (§5.5) vs a generic agent failure.
            if re.search(r"auth|credential|api[\s_-]?key|401|unauthor|invalid x-api|forbidden",
                         res.error, re.I):
                raise RuntimeError("brain auth invalid — the box's Claude auth is "
                                   "missing/expired/over-quota; recall is down until "
                                   "`claude` works on the box again")
            raise RuntimeError(f"recall agent failed: {res.error[:300]}")
        _note_agent_recall()
        text = res.text or "(No relevant facts found in the knowledge base.)"
        path, cost = "agent", res.cost_usd
    # §5.5 count signal: a curated hit can still be incomplete if raw >> curated.
    if secretary_behind(curated, raw):
        text += (f"\n\n— recall signal: {curated} curated fact(s) vs ~{raw} raw "
                 f"candidate(s). If this looks thin, the secretary may be behind; "
                 f"more unorganized facts may exist in raw/.")
    _log_recall(query, path, strength, len(text), cost)
    return text
