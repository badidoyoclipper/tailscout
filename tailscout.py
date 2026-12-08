#!/usr/bin/env python3
"""TailScout entrypoint — thin shim over src.cli.

    python tailscout.py scout
    python tailscout.py screen <token_address>
    python tailscout.py memo <token_address>
    python tailscout.py pricecheck <token_address> <amount_sol>
"""

from src.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
