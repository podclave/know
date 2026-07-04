"""Shared configuration + the reserved bot git identities.

The two reserved identities (spec §7.2) are the linchpin of human-edit awareness:
capture + the secretary commit through a wrapper that passes these via per-invocation
`-c user.email`/`-c user.name` (NEVER a clonable gitconfig). The secretary's classifier
(secretary.py) treats ONLY these two exact email strings as bot and fails HUMAN on
everything else — so a human running claude on the box, or a clone that copied a
gitconfig, can never be auto-classed as bot and clobbered.
"""
import os
import re
from pathlib import Path

# Recursion guard: set on the env of every server-side agent invocation so a nested
# hook/agent that checks it bails instead of recursing (belt-and-suspenders; with the
# SDK + setting_sources=None no user hooks load, but kept cheap + explicit).
GUARD_ENV = "KNOW_AGENT"

# The KB data repo (git repo of one-fact-per-file markdown = the truth). Fixed location —
# one brain per host (the installer puts it here); not configurable.
KB_REPO = (Path.home() / "know-kb")

# Teammate-facing secret that lives in the MCP URL path (the credential).
SECRET = os.environ.get("KNOW_SECRET", "").strip()

# Optional READ-ONLY secret, valid for /viewer/ only — share the graph without
# sharing write access to the brain. Empty = viewer rides the main secret.
VIEWER_SECRET = os.environ.get("KNOW_VIEWER_SECRET", "").strip()

# Human-readable brain name (set by the installer's --name; shown in healthz/wake/viewer).
NAME = os.environ.get("KNOW_NAME", "know").strip() or "know"

# The brain's public base URL (scheme://host, no path), set by the installer (= the Sprite's
# public URL). Used to build the viewer URL the `viewer` tool returns. If unset, the tool
# falls back to the scheme://host the client dialed.
PUBLIC_URL = os.environ.get("KNOW_PUBLIC_URL", "").strip().rstrip("/")

# Reserved bot identities — (name, email). The email is what the classifier keys on.
CAPTURE_IDENTITY = ("know-capture", "capture@know.local")
SECRETARY_IDENTITY = ("know-secretary", "secretary@know.local")
BOT_EMAILS = {CAPTURE_IDENTITY[1], SECRETARY_IDENTITY[1]}

# Git remote name for the optional backup/restore remote (best-effort push/pull). Constant.
MIRROR_REMOTE = "mirror"

# The Anthropic model the recall/secretary agents run on. The installer pins a concrete
# dated id into the service env (KNOW_MODEL); absent, fall back to the build-time default.
# No evergreen alias — dated ids retire on Anthropic's clock; re-run install to re-pin.
_DEFAULT_MODEL = "claude-haiku-4-5-20251001"


def model_id() -> str:
    """Resolve the pinned model id: KNOW_MODEL env (installer-set) > the build-time default."""
    return os.environ.get("KNOW_MODEL", "").strip() or _DEFAULT_MODEL


def recall_model_id() -> str:
    """Recall is user-facing latency; allow a separate pin (KNOW_RECALL_MODEL)."""
    return os.environ.get("KNOW_RECALL_MODEL", "").strip() or model_id()


def secretary_model_id() -> str:
    """Curation is background batch; allow a separate pin (KNOW_SECRETARY_MODEL)."""
    return os.environ.get("KNOW_SECRETARY_MODEL", "").strip() or model_id()


def pinned_model_ids() -> set:
    """Every distinct model id the brain runs, deduped (env-driven: KNOW_MODEL /
    KNOW_RECALL_MODEL / KNOW_SECRETARY_MODEL, falling back to the build-time
    default). boot_check.py does NOT loop over these to verify resolution — it has
    no model-resolution gate at all (the API-key REST auth/model check it would have
    used was deliberately dropped pre-branch; the install-time save+recall smoke
    test is the real auth+model check). This function exists purely so callers that
    need the full set of pinned ids (e.g. install/status tooling) don't have to
    re-derive it."""
    return {model_id(), recall_model_id(), secretary_model_id()}


# Gateway state dir (secret, telemetry, spend counters). Overridable for tests.
STATE_DIR = Path(os.environ.get("KNOW_STATE_DIR", "") or (Path.home() / ".know"))


def teammate_identity(actor: str):
    """A NON-bot git identity for a conversational write (resolve/confirm). Committing
    under this — never CAPTURE_IDENTITY — is what makes the action ride 'human always
    wins': the classifier reads the commit as human and protects the file."""
    name = (actor or "unknown").strip() or "unknown"
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "unknown"
    return (name, f"{slug}@teammate.know.local")
