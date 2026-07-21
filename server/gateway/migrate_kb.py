#!/usr/bin/env python3
"""Migrate an OLD know KB (flat `raw/ curated/ contradictions/`) into the NEW
dir-per-type layout of an installed brain.

Run with the gateway venv's python so `yaml` is importable, e.g.:

    /opt/know/.venv/bin/python /path/to/know/server/gateway/migrate_kb.py \
        --old git@github.com:acme/old-brain.git            # or a local clone path
        [--target /root/<name>-kb]                          # default: reads /etc/know/config
        [--dry-run]

Old -> new mapping:
  raw/*.md                 -> _inbox/                (re-curated by the secretary)
  curated/*.md             -> <type-dir>/           (by `type:` frontmatter; unknown -> reference/)
  curated/index.md         -> dropped               (README.md / index.md are regenerated)
  contradictions/*.md      -> _contradictions/
  contradictions/resolved/ -> _contradictions/resolved/
  _superseded/*            -> _superseded/           (preserve retired history)
  CLAUDE.md, other root    -> dropped               (target keeps its new methodology)

The target's new CLAUDE.md / README.md / index.md are preserved. Nothing is pushed:
after reviewing, wire the remote and force-push yourself.
"""
import argparse
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import layout
import store
from config import CAPTURE_IDENTITY


def place_for(rel_parts, meta):
    """New-layout dest (relative path str) for an old-KB file, or None to skip."""
    top = rel_parts[0]
    name = rel_parts[-1]
    if name == ".gitkeep":
        return None
    if top == "raw":
        return f"{layout.INBOX}/{name}"
    if top == "curated":
        if name == "index.md":
            return None
        return f"{layout.type_dir(meta.get('type'))}/{name}"
    if top == "contradictions":
        if len(rel_parts) >= 2 and rel_parts[1] == "resolved":
            return f"{layout.CONTRA_RESOLVED}/{name}"
        return f"{layout.CONTRA}/{name}"
    if top == "_superseded":
        return f"{layout.SUPERSEDED}/{name}"
    return None  # CLAUDE.md, README.md, index.md, anything else at root


def plan(old_root, target_root):
    """List of (src_rel, dest_rel_or_None, action) where action ∈ move|collision|skip."""
    old_root, target_root = Path(old_root), Path(target_root)
    rows = []
    for p in sorted(old_root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(old_root)
        if ".git" in rel.parts:
            continue
        meta = {}
        if p.suffix == ".md":
            try:
                meta, _ = store.parse_md(p.read_text())
            except Exception:
                meta = {}
        dest = place_for(rel.parts, meta)
        if dest is None:
            rows.append((str(rel), None, "skip"))
        else:
            action = "collision" if (target_root / dest).exists() else "move"
            rows.append((str(rel), dest, action))
    return rows


def apply_plan(old_root, target_root, rows):
    old_root, target_root = Path(old_root), Path(target_root)
    moved = 0
    for src, dest, action in rows:
        if action != "move":
            continue
        d = target_root / dest
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(old_root / src, d)
        moved += 1
    return moved


_LINK_RE = re.compile(r"\]\(([^)\s]+)\)")


def rewrite_links(target_root, rows):
    """Old curated facts cross-linked each other by bare filename (flat curated/).
    After the move into type-dirs, fix those links to the targets' new relative paths."""
    target_root = Path(target_root)
    curated_new = {
        Path(src).name: Path(dest).parent.name
        for src, dest, act in rows
        if act == "move" and src.startswith("curated/")
    }
    changed = 0
    for src, dest, act in rows:
        if act != "move" or not src.startswith("curated/"):
            continue
        f = target_root / dest
        src_dir = Path(dest).parent.name
        text = f.read_text()

        def repl(m):
            raw = m.group(1)
            path, frag = (raw.split("#", 1) + [""])[:2]
            frag = "#" + frag if "#" in raw else ""
            if "/" in path or path not in curated_new:
                return m.group(0)
            tdir = curated_new[path]
            newpath = path if tdir == src_dir else f"../{tdir}/{path}"
            return f"]({newpath}{frag})"

        new = _LINK_RE.sub(repl, text)
        if new != text:
            f.write_text(new)
            changed += 1
    return changed


def _installed_kb():
    try:
        for line in open("/etc/know/config"):
            if line.startswith("KNOW_KB_REPO="):
                return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return None


def _resolve_old(old, tmp):
    """A local directory is used in place; anything else is treated as a git URL
    and shallow-cloned into tmp."""
    if Path(old).is_dir():
        return old
    dest = str(Path(tmp) / "old-kb")
    subprocess.run(["git", "clone", "--depth", "1", old, dest], check=True)
    return dest


def main(argv=None):
    ap = argparse.ArgumentParser(description="Migrate an old know KB into the new dir-per-type layout.")
    ap.add_argument("--old", required=True, help="old KB: a local clone path OR a git clone URL")
    ap.add_argument("--target", help="new KB path (default: KNOW_KB_REPO from /etc/know/config)")
    ap.add_argument("--dry-run", action="store_true", help="print the plan; write nothing")
    a = ap.parse_args(argv)

    target = a.target or _installed_kb()
    if not target:
        ap.error("no --target and could not read KNOW_KB_REPO from /etc/know/config")
    if not (Path(target) / ".git").is_dir():
        ap.error(f"target {target} is not a git repo — run install-know.sh first")

    with tempfile.TemporaryDirectory() as tmp:
        old = _resolve_old(a.old, tmp)
        rows = plan(old, target)
        moves = [r for r in rows if r[2] == "move"]
        collisions = [r for r in rows if r[2] == "collision"]
        skips = [r for r in rows if r[2] == "skip"]

        print(f"\nMigration plan: {old}  ->  {target}\n")
        for src, dest, _ in moves:
            print(f"  move       {src}  ->  {dest}")
        for src, dest, _ in collisions:
            print(f"  COLLISION  {src}  ->  {dest}  (dest exists — SKIPPED)")
        for src, _, _ in skips:
            print(f"  skip       {src}")
        print(f"\n  {len(moves)} to move, {len(collisions)} collisions (skipped), {len(skips)} skipped.\n")

        if a.dry_run:
            print("--dry-run: nothing written.")
            return 0
        if not moves:
            print("Nothing to migrate.")
            return 0

        n = apply_plan(old, target, rows)
        relinked = rewrite_links(target, rows)
        sha = store.commit(target, "migrate: import old brain into dir-per-type layout", CAPTURE_IDENTITY)
        print(f"Migrated {n} files ({relinked} had cross-links rewritten); committed {sha}.\n")
        print("Next steps:")
        print(f"  1. Review:        git -C {target} show --stat HEAD   |   ls {target}")
        print(f"  2. Curate:        systemctl start know-secretary.service   (dedupes _inbox, regenerates maps)")
        print(f"  3. Back up over the old repo (one-time force-push):")
        print(f"       git -C {target} remote add mirror <old-repo-url>")
        print(f"       git -C {target} push --force mirror HEAD")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
