"""TailScout CLI.

Usage:
    python -m src.cli scout [--limit N]
    python -m src.cli screen <token_address>
    python -m src.cli memo <token_address> [--out FILE]
    python -m src.cli pricecheck <token_address> <amount_sol> [--threshold PCT]
"""

from __future__ import annotations

import argparse
import sys

from .coingecko_client import CoinGeckoError
from .envload import load_dotenv

load_dotenv()

from .memo import build_memo
from .patrol import format_patrol, run_patrol
from .pricecheck import run_pricecheck
from .scout import run_scout
from .screen import format_screen, run_screen
from .solana_rpc import SolanaRPCError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tailscout", description="TailScout — Solana long-tail scout & due-diligence agent (CoinGecko data)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_scout = sub.add_parser("scout", help="list new & trending Solana pool candidates")
    p_scout.add_argument("--limit", type=int, default=15)

    p_screen = sub.add_parser("screen", help="run the hard-gate screen on a token")
    p_screen.add_argument("address")

    p_memo = sub.add_parser("memo", help="write a due-diligence memo (markdown) for a token")
    p_memo.add_argument("address")
    p_memo.add_argument("--out", help="also save the memo to this file")

    p_pc = sub.add_parser("pricecheck", help="compare a Jupiter quote against the CoinGecko market price")
    p_pc.add_argument("address")
    p_pc.add_argument("amount", type=float, help="amount of SOL to spend")
    p_pc.add_argument("--threshold", type=float, default=None, help="allowed gap %% (default 2)")

    p_patrol = sub.add_parser("patrol", help="autonomous loop: scout + screen the top candidates + diff vs remembered verdicts")
    p_patrol.add_argument("--limit", type=int, default=15, help="scout candidates to consider")
    p_patrol.add_argument("--screen-top", type=int, default=5, help="how many top candidates to screen")

    sub.add_parser("dashboard", help="regenerate the static dashboard (dashboard/index.html) from patrol state + history")

    args = parser.parse_args(argv)

    try:
        if args.command == "scout":
            print(run_scout(limit=args.limit))
        elif args.command == "screen":
            print(format_screen(run_screen(args.address)))
        elif args.command == "memo":
            memo = build_memo(args.address)
            print(memo)
            if args.out:
                with open(args.out, "w", encoding="utf-8") as fh:
                    fh.write(memo + "\n")
                print(f"\n[memo saved to {args.out}]", file=sys.stderr)
        elif args.command == "pricecheck":
            print(run_pricecheck(args.address, args.amount, args.threshold))
        elif args.command == "patrol":
            print(format_patrol(run_patrol(scout_limit=args.limit, screen_top=args.screen_top)))
        elif args.command == "dashboard":
            from .dashboard import build_dashboard

            print(f"dashboard written to {build_dashboard()}")
    except (CoinGeckoError, SolanaRPCError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
