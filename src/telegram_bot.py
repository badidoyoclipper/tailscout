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
import html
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
    "🐾 <b>TailScout</b> — Solana long-tail due diligence, powered by CoinGecko.\n"
    "\n"
    "🔎 /scout — fresh &amp; trending pool candidates\n"
    "🛡 /screen &lt;token&gt; — safety check: can the supply be inflated?\n"
    "    can holders be frozen? is there real liquidity?\n"
    "    → verdict 🟢 PASS · 🟡 WATCH · 🔴 FAIL\n"
    "📄 /memo &lt;token&gt; — full due-diligence memo (sent as a file)\n"
    "⚖️ /pricecheck &lt;token&gt; &lt;SOL&gt; — is this swap quote fair?\n"
    "    → verdict ✅ OK · ⚠️ WARN · 🛑 BLOCK\n"
    "\n"
    "Tap any token address to copy it, then run /screen on it."
)

STATUS_ICON = {"PASS": "✅", "WARN": "⚠️", "FAIL": "❌"}
VERDICT_BADGE = {
    "PASS": "🟢 <b>PASS</b>",
    "WATCH": "🟡 <b>WATCH</b>",
    "FAIL": "🔴 <b>FAIL</b>",
    "OK": "✅ <b>OK</b>",
    "WARN": "⚠️ <b>WARN</b>",
    "BLOCK": "🛑 <b>BLOCK</b>",
}
GATE_LABEL = {
    "mint_authority_revoked": "Mint authority",
    "freeze_authority_revoked": "Freeze authority",
    "liquidity_floor": "Liquidity",
    "holder_concentration": "Holder concentration",
    "pool_activity": "Pool activity",
    "token_age_sanity": "Pool age",
}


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


def _sources_block(sources: list[str]) -> str:
    """Technical provenance, tucked into a collapsed expandable quote."""
    if not sources:
        return ""
    body = "\n".join(html.escape(s) for s in dict.fromkeys(sources))
    return f'\n\n<blockquote expandable>🔍 Data sources\n{body}</blockquote>'


def format_scout_telegram(rows: list[dict], sources: list[str]) -> str:
    """Pretty scout brief for a phone screen (the CLI table is too wide)."""
    stamp = datetime.now(timezone.utc).strftime("%d %b %H:%M UTC")
    lines = [f"🔎 <b>Scout Brief</b> · {stamp}", ""]
    for i, r in enumerate(rows, 1):
        age = f"{r['age_hours']:.0f}h" if r["age_hours"] is not None else "?"
        badge = "🆕" if r["origin"] == "new" else "🔥"
        lines.append(
            f"{i}. {badge} <b>{html.escape(str(r['pool_name']))}</b>\n"
            f"💧 ${r['reserve_usd']:,.0f} · 📊 ${r['volume_h24']:,.0f} · "
            f"🔁 {r['txns_h24']:,} · 📈 {r['price_change_h24']:+.1f}% · ⏳ {age}\n"
            f"<code>{html.escape(str(r['base_token']))}</code>"
        )
    lines.append("")
    lines.append("Tap an address to copy it, then /screen it 👆")
    return "\n".join(lines) + _sources_block(sources)


def _gate_short(gate) -> str:
    """One human line per gate, numbers kept, jargon dropped."""
    detail = gate.detail or ""
    if gate.name == "mint_authority_revoked":
        return {"PASS": "Revoked — supply can't be inflated", "FAIL": "STILL ACTIVE — supply can be inflated!"}.get(gate.status, "Could not verify")
    if gate.name == "freeze_authority_revoked":
        return {"PASS": "Revoked — holders can't be frozen", "FAIL": "STILL ACTIVE — holders can be frozen!"}.get(gate.status, "Could not verify")
    if gate.name == "liquidity_floor":
        m = re.search(r"reserve \$([\d,]+) vs floor \$([\d,]+)", detail)
        return f"${m.group(1)} in the top pool (min ${m.group(2)})" if m else detail
    if gate.name == "pool_activity":
        m = re.search(r"transactions ([\d,]+).*unique traders ([\d,]+|\?)", detail)
        return f"{m.group(1)} trades in 24h · {m.group(2)} traders" if m else detail
    if gate.name == "token_age_sanity":
        m = re.search(r"([\d.]+) h old", detail)
        if m:
            return f"{float(m.group(1)):.0f} hours old"
        m = re.search(r"only (\d+) minutes old", detail)
        return f"Only {m.group(1)} minutes old — too fresh to judge" if m else detail
    if gate.name == "holder_concentration":
        m = re.search(r"top-10 .*?([\d.]+)% of supply \(cap ([\d.]+)%\)", detail)
        if m:
            return f"Top 10 hold {m.group(1)}% of supply (max {float(m.group(2)):.0f}%)"
        return "Could not verify right now" if gate.status == "WARN" else detail
    return detail


def format_screen_telegram(result) -> str:
    """Pretty SCREEN verdict from the structured ScreenResult."""
    passed = sum(1 for g in result.gates if g.status == "PASS")
    lines = [
        f"🛡 <b>{html.escape(str(result.name))} ({html.escape(str(result.symbol))})</b>",
        f"<code>{html.escape(str(result.address))}</code>",
        "",
        f"Verdict: {VERDICT_BADGE.get(result.verdict, result.verdict)} — {passed}/{len(result.gates)} checks passed",
        "",
    ]
    for g in result.gates:
        label = GATE_LABEL.get(g.name, g.name)
        lines.append(f"{STATUS_ICON.get(g.status, '•')} <b>{label}</b> — {html.escape(_gate_short(g))}")
    return "\n".join(lines) + _sources_block([g.source for g in result.gates])


def format_patrol_telegram(report) -> str:
    """Pretty PATROL brief: every top candidate, already screened."""
    stamp = datetime.now(timezone.utc).strftime("%d %b %H:%M UTC")
    lines = [
        f"🌅 <b>Patrol Brief</b> · {stamp}",
        f"Scouted {report.candidates_seen} candidates — top {len(report.screened)} screened automatically.",
        "",
    ]
    for i, e in enumerate(report.screened, 1):
        badge = VERDICT_BADGE.get(e.verdict, f"<b>{html.escape(e.verdict)}</b>")
        marker = ""
        if e.change == "new":
            marker = " 🆕"
        elif e.change:
            marker = f" 🔁 {html.escape(e.change)}"
        lines.append(
            f"{i}. <b>{html.escape(str(e.name))} ({html.escape(str(e.symbol))})</b>{marker}\n"
            f"Verdict: {badge} · 💧 ${e.reserve_usd:,.0f}"
        )
        if e.verdict == "ERROR":
            lines.append(f"⚠️ Screen error: {html.escape(e.error[:120])}")
        else:
            failed = [GATE_LABEL.get(n, n) for n, s in e.gates.items() if s == "FAIL"]
            warned = [GATE_LABEL.get(n, n) for n, s in e.gates.items() if s == "WARN"]
            if failed:
                lines.append(f"❌ Failed: {', '.join(failed)}")
            if warned:
                lines.append(f"⚠️ Warned: {', '.join(warned)}")
        lines.append(f"<code>{html.escape(str(e.address))}</code>")
    lines.append("")
    lines.append("Full check on any of them: /screen &lt;address&gt;")
    return "\n".join(lines) + _sources_block(report.sources)


def format_pricecheck_telegram(raw: str) -> str:
    """Pretty PRICE-CHECK card, parsed from the CLI text (single source)."""
    def grab(pattern: str, default: str = "?") -> str:
        m = re.search(pattern, raw)
        return m.group(1) if m else default

    symbol = grab(r"PRICE-CHECK (.+?) ===")
    verdict = grab(r"VERDICT: (\w+)")
    lines = [
        f"⚖️ <b>Price Check — {html.escape(symbol)}</b>",
        "",
        f"💲 Market price (CoinGecko): <b>${grab(r'CoinGecko market price\s+:\s+\$([\d,.]+)')}</b>",
        f"🪐 This quote would pay: <b>${grab(r'Jupiter implied price\s+:\s+\$([\d,.]+)')}</b>",
        f"📈 Difference: <b>{grab(r'Gap vs CoinGecko\s+:\s+([+-][\d.]+%)')}</b>",
        f"🎯 You'd receive: <b>{grab(r'Tokens received\s+:\s+([\d,.]+)')}</b> {html.escape(symbol)}",
        f"💥 Price impact: {grab(r'Jupiter price impact\s+:\s+([\d.]+%)')}",
        "",
        f"Verdict: {VERDICT_BADGE.get(verdict, verdict)}"
        + {"OK": " — the quote is in line with the market price.",
           "WARN": " — the quote drifts from the market price. Review before signing.",
           "BLOCK": " — do NOT execute at this quote."}.get(verdict, ""),
    ]
    sources = re.findall(r"\(source: (.+)\)[ \t]*$", raw, flags=re.M)
    return "\n".join(lines) + _sources_block(sources)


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

    def send_message(self, chat_id, text: str, parse_mode: str | None = None) -> None:
        for chunk in split_message(text):
            params: dict = {"chat_id": chat_id, "text": chunk, "disable_web_page_preview": True}
            if parse_mode:
                params["parse_mode"] = parse_mode
            self.call("sendMessage", **params)

    def send_html(self, chat_id, text: str) -> None:
        self.send_message(chat_id, text, parse_mode="HTML")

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
            from .screen import run_screen

            return lambda address: format_screen_telegram(run_screen(address))
        if name == "memo":
            from .memo import build_memo

            return build_memo
        if name == "pricecheck":
            from .pricecheck import run_pricecheck

            return lambda address, amount: format_pricecheck_telegram(run_pricecheck(address, amount))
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
        print(f"[tailscout-bot] chat {chat_id} command /{command}", file=sys.stderr)
        try:
            if command in ("start", "help"):
                self.client.send_html(chat_id, HELP_TEXT)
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
                self.client.send_html(chat_id, self._stage("scout")(limit))
            elif command == "screen":
                if len(args) != 1 or not is_valid_address(args[0]):
                    self.client.send_message(chat_id, "Usage: /screen <token_address> (a Solana address, 32-44 base58 chars)")
                    return
                if not self._cooldown_ok(chat_id):
                    self.client.send_message(chat_id, "One moment — commands are rate-limited per chat.")
                    return
                self.client.send_html(chat_id, self._stage("screen")(args[0]))
            elif command == "memo":
                if len(args) != 1 or not is_valid_address(args[0]):
                    self.client.send_message(chat_id, "Usage: /memo <token_address> (a Solana address, 32-44 base58 chars)")
                    return
                if not self._cooldown_ok(chat_id):
                    self.client.send_message(chat_id, "One moment — commands are rate-limited per chat.")
                    return
                memo = self._stage("memo")(args[0])
                verdict = next((ln.strip() for ln in memo.splitlines() if "Verdict" in ln or "VERDICT" in ln), "")
                self.client.send_html(
                    chat_id,
                    f"📄 <b>Due-diligence memo ready</b>\n<code>{html.escape(args[0])}</code>"
                    + (f"\n{html.escape(verdict)}" if verdict else ""),
                )
                filename = f"tailscout-memo-{args[0][:8]}.md"
                try:
                    self.client.send_document(chat_id, filename, memo, caption="📄 TailScout memo — full report with data sources")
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
                self.client.send_html(chat_id, self._stage("pricecheck")(args[0], amount))
            else:
                self.client.send_html(chat_id, "Unknown command.\n\n" + HELP_TEXT)
        except Exception as exc:  # CoinGecko/RPC/Jupiter errors surface honestly
            self.client.send_message(chat_id, f"TailScout error: {exc}")


# --------------------------------------------------------------------------
# Brief mode + polling loop
# --------------------------------------------------------------------------

def run_brief(client: TelegramClient, chat_id, limit: int = 15, screen_top: int = 5) -> str:
    """Run one PATROL (scout + auto-screen top candidates) and send the brief."""
    from .patrol import run_patrol

    report = run_patrol(scout_limit=limit, screen_top=screen_top)
    text = format_patrol_telegram(report)
    client.send_html(chat_id, text)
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
                try:
                    bot.handle(message)
                except Exception as exc:
                    # One bad message (e.g. a send timeout) must not kill
                    # polling for everyone else; log and keep going.
                    print(f"[tailscout-bot] handle error: {exc}; continuing", file=sys.stderr)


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
    parser.add_argument("--brief", metavar="CHAT_ID", help="run one patrol and send its brief to this chat, then exit")
    parser.add_argument("--patrol", action="store_true", help="run one patrol, record state/history and print the report (no Telegram send, no token needed)")
    parser.add_argument("--limit", type=int, default=15, help="scout limit for patrol/brief (default 15)")
    parser.add_argument("--screen-top", type=int, default=5, help="candidates screened per patrol (default 5)")
    args = parser.parse_args(argv)

    if args.patrol:
        from .patrol import format_patrol, run_patrol

        print(format_patrol(run_patrol(scout_limit=args.limit, screen_top=args.screen_top)))
        return 0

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
        run_brief(client, args.brief, limit=max(1, min(25, args.limit)), screen_top=max(1, min(10, args.screen_top)))
        print(f"[tailscout-bot] brief sent to chat {args.brief}")
        return 0
    me = None
    for attempt in range(5):
        try:
            me = client.call("getMe")
            break
        except Exception as exc:
            # Startup handshake to Telegram can time out on a slow egress;
            # retry with backoff instead of dying on the first attempt.
            print(f"[tailscout-bot] getMe failed (attempt {attempt + 1}/5): {exc}; retrying", file=sys.stderr)
            time.sleep(5 * (attempt + 1))
    if me is None:
        print("error: could not reach Telegram after 5 attempts", file=sys.stderr)
        return 1
    print(f"[tailscout-bot] polling as @{me.get('username', '?')} — Ctrl-C to stop")
    poll_forever(client, Bot(client))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
