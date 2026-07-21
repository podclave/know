"""Oneshot entrypoint for the systemd secretary unit. The ONLY keyed process."""
import json
import os
import sys

import config
import secretary


def main(argv=None) -> int:
    if not os.environ.get("ANTHROPIC_API_KEY", "").strip():
        print("secretary: ANTHROPIC_API_KEY is not set (expected from "
              "EnvironmentFile=/etc/know/know.env)", file=sys.stderr)
        return 2
    res = secretary.run_pass(config.KB_REPO)
    print(json.dumps(res, default=str))
    return 0 if res.get("status") in {"committed", "noop", "skipped", "deferred"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
