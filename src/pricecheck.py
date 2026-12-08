"""PRICE-CHECK action — guard a swap before it happens.

Compares the price a Jupiter quote would actually execute at against
CoinGecko's market price for the same token:

  * Jupiter quote (SOL -> token, ExactIn): implied price per token in SOL,
    converted to USD with the live SOL/USD price.
  * CoinGecko market price: GeckoTerminal token endpoint (price_usd).

Verdict: OK when |gap| <= threshold (default 2%), WARN up to 2x the
threshold, BLOCK beyond it — plus Jupiter's own priceImpactPct is
reported and can trigger a BLOCK on its own. This is the "agent acts,
and checks its own action against grounded data" piece of TailScout.
"""

from __future__ import annotations

import os

import requests

from .coingecko_client import CoinGeckoClient

JUPITER_QUOTE_API = "https://lite-api.jup.ag/swap/v1/quote"
WSOL = "So11111111111111111111111111111111111111112"
SOL_DECIMALS = 9


def _jupiter_quote(input_mint: str, output_mint: str, amount_raw: int, slippage_bps: int = 50) -> dict:
    resp = requests.get(
        JUPITER_QUOTE_API,
        params={
            "inputMint": input_mint,
            "outputMint": output_mint,
            "amount": amount_raw,
            "slippageBps": slippage_bps,
        },
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()


def run_pricecheck(address: str, amount_sol: float, threshold_pct: float | None = None) -> str:
    if threshold_pct is None:
        threshold_pct = float(os.getenv("TAILSCOUT_PRICECHECK_THRESHOLD_PCT", "2.0"))
    cg = CoinGeckoClient()

    # CoinGecko reference prices.
    market_price, market_src = cg.token_price_usd(address)
    token_payload, _ = cg.token(address)
    tattrs = token_payload["data"]["attributes"]
    decimals = int(tattrs.get("decimals", 0))
    symbol = tattrs.get("symbol", "?")
    sol_price, sol_src = cg.token_price_usd(WSOL)

    # Jupiter quote: spend `amount_sol` SOL buying the token.
    amount_raw = int(amount_sol * 10**SOL_DECIMALS)
    quote = _jupiter_quote(WSOL, address, amount_raw)
    out_raw = int(quote["outAmount"])
    tokens_received = out_raw / (10**decimals)
    implied_price_usd = (amount_sol * sol_price) / tokens_received if tokens_received else 0.0
    impact = float(quote.get("priceImpactPct", 0)) * 100

    gap_pct = (implied_price_usd / market_price - 1) * 100 if market_price else 0.0
    if abs(gap_pct) > threshold_pct * 2 or impact > 5.0:
        verdict = "BLOCK"
    elif abs(gap_pct) > threshold_pct:
        verdict = "WARN"
    else:
        verdict = "OK"

    lines = [
        f"=== TailScout — PRICE-CHECK {symbol} ===",
        f"Token: {address}",
        f"Trade: buy with {amount_sol} SOL via Jupiter (ExactIn, 50 bps slippage)",
        "",
        f"CoinGecko market price : ${market_price:,.8f}  (source: {market_src})",
        f"SOL/USD reference      : ${sol_price:,.2f}  (source: {sol_src})",
        f"Jupiter implied price  : ${implied_price_usd:,.8f}  (source: Jupiter quote API {JUPITER_QUOTE_API})",
        f"Tokens received        : {tokens_received:,.4f} {symbol}",
        f"Jupiter price impact   : {impact:.3f}%",
        f"Gap vs CoinGecko       : {gap_pct:+.2f}%  (threshold ±{threshold_pct:.1f}%, block beyond ±{threshold_pct * 2:.1f}%)",
        "",
        f"VERDICT: {verdict}"
        + (
            " — execution price is in line with the CoinGecko market price."
            if verdict == "OK"
            else " — execution price deviates from the CoinGecko market price; review before signing."
            if verdict == "WARN"
            else " — DO NOT execute at this quote; price deviates too far from the CoinGecko market price."
        ),
    ]
    return "\n".join(lines)
