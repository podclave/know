"""Secret-redaction backstop — canonical patterns for the gateway (vendored, standalone).

Defense-in-depth on a SHARED git repo: one leaked credential is everyone's
problem. Runs on every fact body BEFORE it is committed (mandatory), behind
the LLM "no secrets" instruction the secretary/capture prompts carry.
Specific patterns first, broad ones last.

The install copies only server/gateway/*.py to ~/know-gateway — this module
must not depend on client-plugin/ or any path outside the deploy dir.
Server-side only — the client plugin never scrubs; saves are scrubbed here regardless of client.
"""
import math
import re
from collections import Counter

SCRUB = [
    (re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----', re.S), '[REDACTED-PRIVATE-KEY]'),
    (re.compile(r'sk-(?:ant-)?[A-Za-z0-9_-]{12,}'), '[REDACTED]'),          # OpenAI / Anthropic
    (re.compile(r'gh[posru]_[A-Za-z0-9]{20,}'), '[REDACTED]'),              # GitHub (ghp_/gho_/ghs_/ghr_/ghu_)
    (re.compile(r'xox[baprs]-[A-Za-z0-9-]{10,}'), '[REDACTED]'),            # Slack
    (re.compile(r'eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}'), '[REDACTED-JWT]'),  # JWT
    (re.compile(r'\b([a-zA-Z][a-zA-Z0-9+.-]*://[^/\s:@]+:)[^/\s:@]+(@)'), r'\1[REDACTED]\2'),  # scheme://user:PASS@host
    (re.compile(r'AKIA[0-9A-Z]{16}'), '[REDACTED]'),                        # AWS access key id
    (re.compile(r'([A-Za-z0-9_-]*(?:SECRET|TOKEN|PASSWORD|API_KEY|APIKEY)[A-Za-z0-9_-]*[=:]\s*)[^\s"]+', re.I), r'\1[REDACTED]'),
    (re.compile(r'\b[0-9a-f]{32,}\b'), '[REDACTED]'),                       # generic long hex
]

# Conservative entropy backstop for secrets that match no known shape: a single
# base64-ish token (≥28 chars, all three character classes, high Shannon entropy).
# English words and CamelCase identifiers score well under 4.5 bits/char; random
# tokens score near log2(64)=6. False negatives are fine (patterns above catch the
# common shapes); false positives on prose are not.
_ENTROPY_RE = re.compile(
    r'\b(?=[A-Za-z0-9+/=]*[a-z])(?=[A-Za-z0-9+/=]*[A-Z])(?=[A-Za-z0-9+/=]*[0-9])'
    r'[A-Za-z0-9+/=]{28,}\b')
_ENTROPY_MIN_BITS = 4.5


def _shannon(s: str) -> float:
    n = len(s)
    return -sum(c / n * math.log2(c / n) for c in Counter(s).values())


def scrubbed(s: str) -> tuple[str, int]:
    """Scrub + report how many replacements were made (for write-path logging)."""
    n = 0
    for rx, rep in SCRUB:
        s, k = rx.subn(rep, s)
        n += k
    def _maybe(m):
        nonlocal n
        if _shannon(m.group(0)) >= _ENTROPY_MIN_BITS:
            n += 1
            return '[REDACTED-HIGH-ENTROPY]'
        return m.group(0)
    s = _ENTROPY_RE.sub(_maybe, s)
    return s, n


def scrub(s: str) -> str:
    return scrubbed(s)[0]
