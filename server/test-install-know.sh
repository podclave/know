#!/usr/bin/env bash
# Regression test for install-know.sh's KB/remote logic (exercised via the
# KNOW_SETUP_TEST seam) across every path, against a local bare git repo as the remote.
# No systemd, no /opt or /etc, no network beyond the local bare repo. Run:
#   bash server/test-install-know.sh
set -u
INSTALL="${1:-$(cd "$(dirname "$0")" && pwd)/install-know.sh}"
[ -f "$INSTALL" ] || { echo "install script not found: $INSTALL"; exit 1; }
T="$(mktemp -d)"; REMOTE="$T/remote.git"
pass=0; fail=0
ok(){ echo "  PASS: $1"; pass=$((pass+1)); }
no(){ echo "  FAIL: $1"; fail=$((fail+1)); }
TYPE_DIRS="architecture conventions decisions gotchas runbooks reference"
# -b main: the installer seeds the KB on 'main' (install-know.sh), so the bare
# remote's default branch must be 'main' too — otherwise `git clone` (restore)
# checks out the remote's HEAD branch, which has no commits, on any box whose
# init.defaultBranch is not 'main' (e.g. CI runners defaulting to 'master').
git init --bare -q -b main "$REMOTE"

echo "== syntax =="
if bash -n "$INSTALL"; then echo "  syntax ok"; else echo "  SYNTAX ERROR"; exit 1; fi

echo "== fail-fast: no --remote and no --no-remote =="
out="$(KNOW_SETUP_TEST=1 KNOW_KB_REPO="$T/kbX" bash "$INSTALL" 2>&1)"; rc=$?
[ $rc -ne 0 ] && ok "exits nonzero" || no "should exit nonzero"
echo "$out" | grep -q "No KB remote configured" && ok "prints remote help" || no "missing help text"
[ ! -d "$T/kbX/.git" ] && ok "did NOT create a repo" || no "should not create a repo"

echo "== unreachable --remote, non-TTY: fail fast, NEVER hang on the deploy-key prompt =="
out="$(timeout 30 env KNOW_SETUP_TEST=1 KNOW_KB_REPO="$T/kbU" bash "$INSTALL" --remote "$T/nope.git" </dev/null 2>&1)"; rc=$?
[ $rc -ne 0 ] && [ $rc -ne 124 ] && ok "fails fast (rc=$rc; 124 would be a hang)" || no "should fail fast, got rc=$rc"
echo "$out" | grep -qiE "can't reach|--no-remote|deploy key" && ok "explains it + points at the deploy-key/--no-remote options" || no "no help text"

echo "== A: --no-remote (local-only) =="
KNOW_SETUP_TEST=1 KNOW_KB_REPO="$T/kbA" bash "$INSTALL" --no-remote >"$T/a.log" 2>&1; rc=$?
[ $rc -eq 0 ] && ok "exits 0" || { no "exit $rc"; cat "$T/a.log"; }
[ -d "$T/kbA/.git" ] && ok "created local repo" || no "no repo"
git -C "$T/kbA" remote | grep -qx mirror && no "should have NO mirror remote" || ok "no mirror remote"
for d in $TYPE_DIRS _inbox _superseded _contradictions _sources; do
  [ -d "$T/kbA/$d" ] && ok "seeded $d/" || no "missing $d/"
done
[ -f "$T/kbA/README.md" ] && ok "seeded README.md" || no "no README.md"
[ -f "$T/kbA/index.md" ] && ok "seeded index.md" || no "no index.md"
[ -f "$T/kbA/CLAUDE.md" ] && ok "seeded CLAUDE.md (from kb-template)" || no "no CLAUDE.md"

echo "== identity: KB repo has NO pinned local identity (so DIRECT human commits stay non-bot) =="
[ -z "$(git -C "$T/kbA" config --local user.name  2>/dev/null)" ] && ok "no local user.name pinned"  || no "user.name is pinned (would mis-author human edits as the bot)"
[ -z "$(git -C "$T/kbA" config --local user.email 2>/dev/null)" ] && ok "no local user.email pinned" || no "user.email is pinned"
# The SEED commit (made with a per-invocation -c) must still be authored by the bot:
SEED_AUTH="$(git -C "$T/kbA" log -1 --format='%an <%ae>')"
echo "$SEED_AUTH" | grep -q "capture@know.local" && ok "seed commit is bot-authored ($SEED_AUTH)" || no "seed not bot-authored: $SEED_AUTH"
# A DIRECT human commit carries the committer's OWN (non-bot) identity — the input to human-wins.
echo scratch > "$T/kbA/_inbox/floor-probe.md"; git -C "$T/kbA" add -A
git -C "$T/kbA" -c user.name=Alice -c user.email=alice@corp.example commit -q -m "human direct edit"
HUM_AUTH="$(git -C "$T/kbA" log -1 --format='%ae')"
[ "$HUM_AUTH" = "alice@corp.example" ] && ok "direct human commit keeps its own identity ($HUM_AUTH)" || no "human identity lost to a repo pin: $HUM_AUTH"

echo "== B: fresh (empty) remote -> seed + push (--remote) =="
KNOW_SETUP_TEST=1 KNOW_KB_REPO="$T/kbB" bash "$INSTALL" --remote "$REMOTE" >"$T/b.log" 2>&1; rc=$?
[ $rc -eq 0 ] && ok "exits 0" || { no "exit $rc"; cat "$T/b.log"; }
git -C "$T/kbB" remote get-url mirror 2>/dev/null | grep -q "remote.git" && ok "wired mirror remote" || no "no mirror remote"
[ -n "$(git ls-remote "$REMOTE" 2>/dev/null)" ] && ok "pushed: remote now has commits" || no "remote still empty"
for d in $TYPE_DIRS _inbox _superseded _contradictions _sources; do
  [ -d "$T/kbB/$d" ] && ok "B: seeded $d/" || no "B: missing $d/"
done

# seed a distinctive fact into the remote (via B) so restore is observable — a real
# concept doc in a type-dir (curated), not the old flat curated/ layout.
printf -- '---\ntype: Decision\ntitle: Restore Canary\n---\nthis fact must survive a restore.\n' > "$T/kbB/decisions/restore-canary.md"
git -C "$T/kbB" add -A
git -C "$T/kbB" -c user.name=t -c user.email=t@t commit -q -m "add restore canary"
git -C "$T/kbB" push -q mirror HEAD
B_COUNT="$(git -C "$T/kbB" rev-list --count HEAD)"

echo "== C: existing (non-empty) remote -> RESTORE onto a fresh box =="
KNOW_SETUP_TEST=1 KNOW_KB_REPO="$T/kbC" bash "$INSTALL" --remote "$REMOTE" >"$T/c.log" 2>&1; rc=$?
[ $rc -eq 0 ] && ok "exits 0" || { no "exit $rc"; cat "$T/c.log"; }
[ -f "$T/kbC/decisions/restore-canary.md" ] && ok "RESTORED the canary fact" || no "canary missing after restore"
[ "$(git -C "$T/kbC" rev-list --count HEAD 2>/dev/null)" = "$B_COUNT" ] && ok "history matches B ($B_COUNT commits)" || no "history mismatch"
grep -qi "restoring KB from remote" "$T/c.log" && ok "took the restore path (not seed)" || no "did not log restore"
[ -z "$(git -C "$T/kbC" config --local user.email 2>/dev/null)" ] && ok "restore left no repo-local identity pin" || no "restore pinned a repo-local identity"
for d in $TYPE_DIRS _inbox _superseded _contradictions _sources; do
  [ -d "$T/kbC/$d" ] && ok "C: self-healed $d/" || no "C: missing $d/ after restore"
done

echo "== D: add a remote to an existing local-only brain (seeds it) =="
git init --bare -q -b main "$T/remote2.git"
KNOW_SETUP_TEST=1 KNOW_KB_REPO="$T/kbA" bash "$INSTALL" --remote "$T/remote2.git" >"$T/d.log" 2>&1; rc=$?
[ $rc -eq 0 ] && ok "exits 0" || { no "exit $rc"; cat "$T/d.log"; }
[ -n "$(git ls-remote "$T/remote2.git" 2>/dev/null)" ] && ok "seeded the newly-added remote from local" || no "remote2 still empty"

echo "== re-run on existing KB (reuse, no flags) =="
KNOW_SETUP_TEST=1 KNOW_KB_REPO="$T/kbB" bash "$INSTALL" >"$T/r.log" 2>&1; rc=$?
[ $rc -eq 0 ] && ok "re-run exits 0 (adopts existing mirror)" || { no "exit $rc"; cat "$T/r.log"; }
grep -qi "reusing" "$T/r.log" && ok "reused existing KB" || no "did not reuse"

echo ""; echo "RESULT: $pass passed, $fail failed"
rm -rf "$T"
[ $fail -eq 0 ]
