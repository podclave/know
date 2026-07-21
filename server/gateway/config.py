"""Shared config + reserved bot identities. On-box, keyless-daemon model."""
import os
from pathlib import Path

GUARD_ENV = "KNOW_AGENT"  # recursion guard, set on server-side agent runs

KB_REPO = Path(os.environ.get("KNOW_KB_REPO", "/root/know-kb"))
SOCKET_PATH = Path(os.environ.get("KNOW_SOCKET", "/run/know/know.sock"))
INDEX_DB = Path(os.environ.get("KNOW_INDEX_DB", str(KB_REPO / ".git" / "know" / "index.db")))
NAME = os.environ.get("KNOW_NAME", "know").strip() or "know"

# The two reserved bot identities: the bot/human classifier trusts ONLY these
# exact emails (spec §7.2). Committed per-invocation via `git -c user.email=…`,
# never a clonable gitconfig — a human commit is anything NOT in BOT_EMAILS.
CAPTURE_IDENTITY = ("know-capture", "capture@know.local")
SECRETARY_IDENTITY = ("know-secretary", "secretary@know.local")
BOT_EMAILS = {CAPTURE_IDENTITY[1], SECRETARY_IDENTITY[1]}
MIRROR_REMOTE = "mirror"

_DEFAULT_MODEL = "claude-haiku-4-5-20251001"


def index_db(repo) -> Path:
    """The FTS index path for a given KB repo (a derived cache under .git)."""
    return Path(repo) / ".git" / "know" / "index.db"


def model_id() -> str:
    return os.environ.get("KNOW_MODEL", "").strip() or _DEFAULT_MODEL


def resolve_user(cli_user: str | None = None) -> str:
    if cli_user:
        return cli_user.strip()
    env = os.environ.get("KNOW_USER", "").strip()
    if env:
        return env
    path = os.environ.get("KNOW_USER_FILE", "").strip()
    if path:
        try:
            v = Path(os.path.expandvars(path)).read_text().strip()
            if v:
                return v
        except OSError:
            pass
    return os.environ.get("USER", "").strip() or "anonymous"
