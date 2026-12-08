"""Minimal .env loader (no external deps).

Reads KEY=VALUE lines from a .env file in the project root (or the current
working directory) and sets them in os.environ without overriding variables
that are already set. Called once at CLI startup so a judge can simply copy
.env.example to .env, paste their CoinGecko API key, and run.
"""

from __future__ import annotations

import os
from pathlib import Path


def load_dotenv() -> None:
    candidates = [Path.cwd() / ".env", Path(__file__).resolve().parent.parent / ".env"]
    for path in candidates:
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value
        return
