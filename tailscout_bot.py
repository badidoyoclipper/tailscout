#!/usr/bin/env python3
"""TailScout Telegram bot entrypoint — thin shim over src.telegram_bot.

    python tailscout_bot.py                 # long-polling bot
    python tailscout_bot.py --brief <chat_id>   # one scheduled scout brief
"""

from src.telegram_bot import main

if __name__ == "__main__":
    raise SystemExit(main())
