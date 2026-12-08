"""TailScout Telegram front-end.

A thin chat surface over the exact same stage functions the CLI uses —
``run_scout`` / ``run_screen`` / ``build_memo`` / ``run_pricecheck`` —
so the bot can never report a number the CLI would not. Implemented
with plain ``requests`` long-polling: no extra dependency beyond what
TailScout already requires, and no webhook/public port to expose.

Commands:
    /start, /help            command list
    /scout [limit]           new & trending Solana pool candidates (compact)
    /screen <address>        hard-gate screen (PASS / WATCH / FAIL)
    /memo <address>          due-diligence memo, sent as a .md document
    /pricecheck <address> <sol_amount>   Jupiter quote vs CoinGecko (OK/WARN/BLOCK)

Scheduled brief (cron-friendly, sends once and exits):
    python tailscout_bot.py --brief <chat_id> [--limit N]

Configuration (.env):
    TELEGRAM_BOT_TOKEN          required (from @BotFather; never commit it)
    TELEGRAM_ALLOWED_CHAT_IDS   optional comma-separated allowlist; when
                                set, other chats are refused
    TELEGRAM_COOLDOWN_SECONDS   per-chat cooldown for heavy commands (default 5)
"""

from __future__ import annotations

import argparse
import io
import os
import re
import sys
import time
from datetime import datetime, timezone

import requests

from .envload import load_dotenv

TELEGRAM_API = "https://api.telegram.org"
MAX_MESSAGE_CHARS = 3900  # Telegram hard limit is 4096; leave headroom
ADDRESS_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")

HELP_TEXT = (
    "TailScout — Solana long-tail due diligence, powered by CoinGecko data.\n"
    "\n"
    "/scout [limit] — new & trending pool candidates\n"
    "/screen <token_address> — hard-gate screen: authorities, liquidity,\n"
    "    holder concentration, pool activity & age → PASS / WATCH / FAIL\n"
    "/memo <token_address> — full due-diligence memo (sent as a .md file)\n"
    "/pricecheck <token_address> <sol_amount> — check a Jupiter quote\n"
    "    against the CoinGecko market price → OK / WARN / BLOCK\n"
    "/help — this list\n"
    "\n"
    "Every number is labelled with the endpoint it came from."
)


# --------------------------------------------------------------------------
# Pure helpers (unit-testable without any network)
# --------------------------------------------------------------------------

def is_valid_address(text: str) -> bool:
    return bool(ADDRESS_RE.match(text or ""))


def split_message(text: str, limit: int = MAX_MESSAGE_CHARS) -> list[str]:
    """Split text into <=limit chunks on line boundaries where possible."""
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    current = ""
    for line in text.splitlines():
        while len(line) > limit:  # a single over-long line: hard-split it
            if current:
                chunks.append(current)
                current = ""
            chunks.append(line[:limit])
            line = line[limit:]
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) > limit:
            chunks.append(current)
            current = line
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def parse_command(text: str) -> tuple[str, list[str]]:
    """'/screen@TailScoutBot <addr> extra' -> ('screen', ['<addr>', 'extra'])."""
    parts = (text or "").strip().split()
    if not parts:
        return "", []
    command = parts[0].lstrip("/").split("@", 1)[0].lower()
    return command, parts[1:]


def format_scout_telegram(rows: list[dict], sources: list[str]) -> str:
    """Compact scout table for a phone screen (the CLI table is too wide)."""
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines = [f"TailScout — SCOUT brief ({stamp})", ""]
    for i, r in enumerate(rows, 1):
        age = f"{r['age_hours']:.1f}h" if r["age_hours"] is not None else "?"
        lines.append(
            f"{i}. {r['pool_name']} [{r['origin']}]\n"
            f"   reserve ${r['reserve_usd']:,.0f} · vol24h ${r['volume_h24']:,.0f} · "
            f"txns {r['txns_h24']:,} · chg {r['price_change_h24']:+.1f}% · age {age}\n"
            f"   token: {r['base_token']}"
        )
    lines.append("")
    lines.append("Screen one: /screen <token_address>")
    lines.append("Sources:")
    lines += [f"  - {s}" for s in sources]
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Telegram API client (requests only)
# --------------------------------------------------------------------------

class TelegramClient:
    def __init__(self, token: str, session: requests.Session | None = None):
        if not token:
            raise ValueError("TELEGRAM_BOT_TOKEN is not set")
        self._base = f"{TELEGRAM_API}/bot{token}"
        self._session = session or requests.Session()

    def call(self, method: str, **params) -> dict:
        resp = self._session.post(f"{self._base}/{method}", json=params, timeout=60)
        resp.raise_for_status()
        payload = resp.json()
        if not payload.get("ok"):
            raise RuntimeError(f"Telegram {method} failed: {payload.get('description', payload)}")
        return payload["result"]

    def get_updates(self, offset: int | None, timeout_s: int = 50) -> list[dict]:
        params: dict = {"timeout": timeout_s, "allowed_updates": ["message"]}
        if offset is not None:
            params["offset"] = offset
        resp = self._session.get(f"{self._base}/getUpdates", params=params, timeout=timeout_s + 15)
        resp.raise_for_status()
        payload = resp.json()
        if not payload.get("ok"):
            raise RuntimeError(f"Telegram getUpdates failed: {payload.get('description', payload)}")
        return payload["result"]

    def send_message(self, chat_id, text: str) -> None:
        for chunk in split_message(text):
            self.call("sendMessage", chat_id=chat_id, text=chunk, disable_web_page_preview=True)

    def send_document(self, chat_id, filename: str, content: str, caption: str = "") -> None:
        buf = io.BytesIO(content.encode("utf-8"))
        resp = self._session.post(
            f"{self._base}/sendDocument",
            data={"chat_id": str(chat_id), "caption": caption[:1000]},
            files={"document": (filename, buf, "text/markdown")},
            timeout=60,
        )
        resp.raise_for_status()
        payload = resp.json()
        if not payload.get("ok"):
            raise RuntimeError(f"Telegram sendDocument failed: {payload.get('description', payload)}")


# --------------------------------------------------------------------------
# Command handling
# --------------------------------------------------------------------------

class Bot:
    """Dispatch logic, separated from transport so tests can fake both."""

    def __init__(self, client: TelegramClient, stages: dict | None = None):
        self.client = client
        self._stages = stages  # injectable for tests; None -> real stages
        self._last_run: dict[str, float] = {}
        allowed = os.getenv("TELEGRAM_ALLOWED_CHAT_IDS", "").strip()
        self.allowed_chat_ids = {c.strip() for c in allowed.split(",") if c.strip()} or None
        try:
            self.cooldown_s = float(os.getenv("TELEGRAM_COOLDOWN_SECONDS", "5"))
        except ValueError:
            self.cooldown_s = 5.0

    # -- stage accessors (lazy imports keep --help/test startup light) --
    def _stage(self, name: str):
        if self._stages is not None:
            return self._stages[name]
        if name == "scout":
            from .scout import collect_candidates
            from .coingecko_client import CoinGeckoClient

            def _scout(limit: int) -> str:
                rows, sources = collect_candidates(CoinGeckoClient(), limit=limit)
                return format_scout_telegram(rows, sources)

            return _scout
        if name == "screen":
            from .screen import format_screen, run_screen

            return lambda address: format_screen(run_screen(address))
        if name == "memo":
            from .memo import build_memo

            return build_memo
        if name == "pricecheck":
            from .pricecheck import run_pricecheck

            return run_pricecheck
        raise KeyError(name)

    def _cooldown_ok(self, chat_id) -> bool:
        now = time.monotonic()
        last = self._last_run.get(str(chat_id), 0.0)
        if now - last < self.cooldown_s:
            return False
        self._last_run[str(chat_id)] = now
        return True

    # -- main entry ------------------------------------------------------
    def handle(self, message: dict) -> None:
        chat_id = message.get("chat", {}).get("id")
        text = message.get("text") or ""
        if chat_id is None or not text.startswith("/"):
            return
        if self.allowed_chat_ids is not None and str(chat_id) not in self.allowed_chat_ids:
            self.client.send_message(chat_id, "This TailScout bot is restricted to its operator's chats.")
            return

        command, args = parse_command(text)
        try:
            if command in ("start", "help"):
                self.client.send_message(chat_id, HELP_TEXT)
            elif command == "scout":
                if not self._cooldown_ok(chat_id):
                    self.client.send_message(chat_id, "One moment — commands are rate-limited per chat.")
                    return
                limit = 10
                if args:
                    try:
                        limit = max(1, min(25, int(args[0])))
                    except ValueError:
                        self.client.send_message(chat_id, "Usage: /scout [limit 1-25]")
                        return
                self.client.send_message(chat_id, self._stage("scout")(limit))
            elif command == "screen":
                if len(args) != 1 or not is_valid_address(args[0]):
                    self.client.send_message(chat_id, "Usage: /screen <token_address> (a Solana address, 32-44 base58 chars)")
                    return
                if not self._cooldown_ok(chat_id):
                    self.client.send_message(chat_id, "One moment — commands are rate-limited per chat.")
                    return
                self.client.send_message(chat_id, self._stage("screen")(args[0]))
            elif command == "memo":
                if len(args) != 1 or not is_valid_address(args[0]):
                    self.client.send_message(chat_id, "Usage: /memo <token_address> (a Solana address, 32-44 base58 chars)")
                    return
                if not self._cooldown_ok(chat_id):
                    self.client.send_message(chat_id, "One moment — commands are rate-limited per chat.")
                    return
                memo = self._stage("memo")(args[0])
                verdict = next((ln.strip() for ln in memo.splitlines() if "Verdict" in ln or "VERDICT" in ln), "")
                filename = f"tailscout-memo-{args[0][:8]}.md"
                try:
                    self.client.send_document(chat_id, filename, memo, caption=f"TailScout memo — {args[0]} {verdict}".strip())
                except Exception:
                    # Document upload failed (size/network): fall back to chunks.
                    self.client.send_message(chat_id, memo)
            elif command == "pricecheck":
                if len(args) != 2 or not is_valid_address(args[0]):
                    self.client.send_message(chat_id, "Usage: /pricecheck <token_address> <sol_amount>")
                    return
                try:
                    amount = float(args[1])
                    if amount <= 0:
                        raise ValueError
                except ValueError:
                    self.client.send_message(chat_id, "Usage: /pricecheck <token_address> <sol_amount> — amount must be a positive number.")
                    return
                if not self._cooldown_ok(chat_id):
                    self.client.send_message(chat_id, "One moment — commands are rate-limited per chat.")
                    return
                self.client.send_message(chat_id, self._stage("pricecheck")(args[0], amount))
            else:
                self.client.send_message(chat_id, "Unknown command.\n\n" + HELP_TEXT)
        except Exception as exc:  # CoinGecko/RPC/Jupiter errors surface honestly
            self.client.send_message(chat_id, f"TailScout error: {exc}")


# --------------------------------------------------------------------------
# Brief mode + polling loop
# --------------------------------------------------------------------------

def run_brief(client: TelegramClient, chat_id, limit: int = 10) -> str:
    """Build one scout brief, append the top candidate's screen verdict, send it."""
    from .coingecko_client import CoinGeckoClient
    from .scout import collect_candidates
    from .screen import run_screen

    rows, sources = collect_candidates(CoinGeckoClient(), limit=limit)
    text = format_scout_telegram(rows, sources)
    if rows:
        top = rows[0]
        try:
            result = run_screen(top["base_token"])
            gates = " · ".join(f"{g.name.split('_')[0]}:{g.status}" for g in result.gates)
            text += (
                f"\n\nTop candidate screen — {result.name} ({result.symbol}): "
                f"VERDICT {result.verdict}\n{gates}\n"
                f"Full screen: /screen {top['base_token']}"
            )
        except Exception as exc:
            text += f"\n\nTop candidate screen unavailable: {exc}"
    client.send_message(chat_id, text)
    return text


def poll_forever(client: TelegramClient, bot: Bot) -> None:
    offset: int | None = None
    while True:
        try:
            updates = client.get_updates(offset)
        except Exception as exc:
            print(f"[tailscout-bot] getUpdates error: {exc}; retrying in 5s", file=sys.stderr)
            time.sleep(5)
            continue
        for update in updates:
            offset = update["update_id"] + 1
            message = update.get("message")
            if message:
                bot.handle(message)


def _surrogate_token() -> str:
    """Fetch the hsurr: surrogate for the registered TailScout bot connection.

    The real BotFather token lives in Muse's Secure Vault connection
    ``custom.telegram-bot-tailscout`` and is never on disk. The surrogate
    is placed in the /bot<token>/ path RAW (URL-quoting its colon breaks
    the swap) and Muse's egress swaps in the real token on requests to
    api.telegram.org. Returns "" when no connection is available.
    """
    try:
        sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
        from dynamic_credentials import dynamic_credential_entry

        entry = dynamic_credential_entry("custom.telegram-bot-tailscout", "access_token")
        return str(entry["surrogate"]).strip()
    except Exception:
        return ""


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(prog="tailscout-bot", description="TailScout Telegram front-end")
    parser.add_argument("--brief", metavar="CHAT_ID", help="send one scheduled scout brief to this chat and exit")
    parser.add_argument("--limit", type=int, default=10, help="scout limit for --brief (default 10)")
    args = parser.parse_args(argv)

    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        token = _surrogate_token()
        if token:
            print("[tailscout-bot] using the registered Secure Vault bot connection", file=sys.stderr)
    if not token:
        print("error: TELEGRAM_BOT_TOKEN is not set (add it to .env — never commit it)", file=sys.stderr)
        return 1
    client = TelegramClient(token)
    if args.brief:
        run_brief(client, args.brief, limit=max(1, min(25, args.limit)))
        print(f"[tailscout-bot] brief sent to chat {args.brief}")
        return 0
    me = client.call("getMe")
    print(f"[tailscout-bot] polling as @{me.get('username', '?')} — Ctrl-C to stop")
    poll_forever(client, Bot(client))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
