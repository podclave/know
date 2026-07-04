#!/usr/bin/env python3
"""Recall eval harness — score the deterministic fast path against a seed set.

Usage:
  .venv/bin/python eval_recall.py <kb-repo> <seed.jsonl> [--live]

Seed lines: {"query": "...", "expect": ["substring", ...]} — expect=[] means the
query SHOULD find nothing (honesty check). The fast path is free; --live also runs
the full agent-backed recall() for fast-path misses (costs real money, needs Claude
auth on the box). Informational only (§13.5): results are a report, never a trigger.
"""
import asyncio
import json
import sys
from pathlib import Path

from recall_fast import fast_recall


def evaluate(repo: Path, cases: list) -> dict:
    rows = []
    for c in cases:
        text, strength = fast_recall(Path(repo), c["query"])
        expect = c.get("expect") or []
        if expect:
            ok = strength == "strong" and bool(text) and all(
                e.lower() in text.lower() for e in expect)
        else:
            ok = strength == "none"
        rows.append({"query": c["query"], "ok": bool(ok), "strength": strength})
    return {"total": len(rows), "ok": sum(r["ok"] for r in rows), "rows": rows}


def main(argv: list) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    repo, seed = Path(argv[0]), Path(argv[1])
    live = "--live" in argv[2:]
    cases = [json.loads(ln) for ln in seed.read_text().splitlines() if ln.strip()]
    report = evaluate(repo, cases)
    if live:
        from recall import recall
        for row, case in zip(report["rows"], cases):
            if not row["ok"] and case.get("expect"):
                text = asyncio.run(recall(case["query"], repo=repo))
                row["live_ok"] = all(e.lower() in text.lower() for e in case["expect"])
        report["live_ok"] = sum(1 for r in report["rows"] if r.get("live_ok"))
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
