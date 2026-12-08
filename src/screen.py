"""SCREEN stage — hard gates for a Solana token, meme-gate style.

Every gate is decided by one named data point, and the report prints
the value *and* the endpoint it came from:

  1. mint_authority_revoked    Solana RPC getAccountInfo (mintAuthority)
  2. freeze_authority_revoked  Solana RPC getAccountInfo (freezeAuthority)
  3. liquidity_floor           GeckoTerminal token pools (top reserve_in_usd)
  4. holder_concentration      Solana RPC getTokenLargestAccounts vs supply
                               (CoinGecko Pro top_holders when a key is set)
  5. pool_activity             GeckoTerminal token pools (h24 transactions)
  6. token_age_sanity          GeckoTerminal token pools (pool_created_at)

Gate results: PASS / WARN / FAIL. Overall verdict: FAIL if any gate
fails, WATCH if any gate warns, else PASS. Thresholds are defaults from
real memecoin screening practice and are overridable via env vars
(TAILSCOUT_MIN_LIQUIDITY_USD, TAILSCOUT_MAX_TOP10_PCT,
TAILSCOUT_MIN_TXNS_H24, TAILSCOUT_MIN_AGE_HOURS).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .coingecko_client import CoinGeckoClient
from .solana_rpc import SolanaRPC


def _f(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return default


@dataclass
class Gate:
    name: str
    status: str  # PASS | WARN | FAIL
    detail: str
    source: str


@dataclass
class ScreenResult:
    address: str
    name: str = "?"
    symbol: str = "?"
    gates: list[Gate] = field(default_factory=list)

    @property
    def verdict(self) -> str:
        if any(g.status == "FAIL" for g in self.gates):
            return "FAIL"
        if any(g.status == "WARN" for g in self.gates):
            return "WATCH"
        return "PASS"


def run_screen(address: str) -> ScreenResult:
    cg = CoinGeckoClient()
    rpc = SolanaRPC()
    result = ScreenResult(address=address)

    min_liq = _env_float("TAILSCOUT_MIN_LIQUIDITY_USD", 10_000)
    max_top10 = _env_float("TAILSCOUT_MAX_TOP10_PCT", 50.0)
    min_txns = int(_env_float("TAILSCOUT_MIN_TXNS_H24", 100))
    min_age_h = _env_float("TAILSCOUT_MIN_AGE_HOURS", 1.0)

    # --- token identity (for the header) -------------------------------
    token_payload, _ = cg.token(address)
    tattrs = token_payload["data"]["attributes"]
    result.name = tattrs.get("name", "?")
    result.symbol = tattrs.get("symbol", "?")

    # --- gates 1 & 2: authorities, straight from the mint account -----
    # If the RPC is unreachable the gates report WARN ("could not verify")
    # instead of crashing the whole screen — an outage is not evidence
    # about the token, and the report must say so honestly.
    mint = None
    mint_src = "Solana RPC getAccountInfo"
    try:
        mint, mint_src = rpc.mint_info(address)
    except Exception as exc:  # SolanaRPCError or transport errors
        for name in ("mint_authority_revoked", "freeze_authority_revoked"):
            result.gates.append(
                Gate(name, "WARN", f"could not verify — Solana RPC unavailable ({exc})", mint_src)
            )
    if mint is not None:
        ma = mint["mint_authority"]
        result.gates.append(
            Gate(
                "mint_authority_revoked",
                "PASS" if ma is None else "FAIL",
                "mintAuthority is null (revoked — no new supply can be minted)"
                if ma is None
                else f"mintAuthority STILL LIVE: {ma} (supply can be inflated)",
                mint_src,
            )
        )
        fa = mint["freeze_authority"]
        result.gates.append(
            Gate(
                "freeze_authority_revoked",
                "PASS" if fa is None else "FAIL",
                "freezeAuthority is null (revoked — holder accounts cannot be frozen)"
                if fa is None
                else f"freezeAuthority STILL LIVE: {fa} (holder accounts can be frozen)",
                mint_src,
            )
        )

    # --- gates 3, 5, 6: top pool liquidity / activity / age ------------
    pools_payload, pools_src = cg.token_pools(address)
    pools = pools_payload.get("data", [])
    if not pools:
        for name in ("liquidity_floor", "pool_activity", "token_age_sanity"):
            result.gates.append(Gate(name, "FAIL", "no pools found for this token", pools_src))
    else:
        top = pools[0]["attributes"]
        reserve = _f(top.get("reserve_in_usd"))
        result.gates.append(
            Gate(
                "liquidity_floor",
                "PASS" if reserve >= min_liq else "FAIL",
                f"top pool ({top.get('name')}) reserve ${reserve:,.0f} vs floor ${min_liq:,.0f}",
                pools_src,
            )
        )
        tx = top.get("transactions", {}).get("h24", {})
        txns = int(tx.get("buys", 0)) + int(tx.get("sells", 0))
        result.gates.append(
            Gate(
                "pool_activity",
                "PASS" if txns >= min_txns else "FAIL",
                f"top pool h24 transactions {txns:,} (buys {tx.get('buys', 0)}, sells {tx.get('sells', 0)}) "
                f"vs minimum {min_txns:,}; unique traders {tx.get('unique_traders', '?')}",
                pools_src,
            )
        )
        created_raw = top.get("pool_created_at")
        age_h = None
        if created_raw:
            try:
                created = datetime.fromisoformat(created_raw.replace("Z", "+00:00"))
                age_h = (datetime.now(timezone.utc) - created).total_seconds() / 3600.0
            except ValueError:
                age_h = None
        if age_h is None:
            result.gates.append(
                Gate("token_age_sanity", "FAIL", "pool_created_at missing/unparseable", pools_src)
            )
        elif age_h < 10 / 60:
            result.gates.append(
                Gate(
                    "token_age_sanity",
                    "FAIL",
                    f"top pool created {created_raw} — only {age_h * 60:.0f} minutes old, too fresh to judge",
                    pools_src,
                )
            )
        elif age_h < min_age_h:
            result.gates.append(
                Gate(
                    "token_age_sanity",
                    "WARN",
                    f"top pool created {created_raw} — {age_h:.2f} h old, below the {min_age_h:.0f} h comfort line",
                    pools_src,
                )
            )
        else:
            result.gates.append(
                Gate(
                    "token_age_sanity",
                    "PASS",
                    f"top pool created {created_raw} — {age_h:.1f} h old",
                    pools_src,
                )
            )

    # --- gate 4: holder concentration ----------------------------------
    holders_payload, holders_src = cg.top_holders(address)
    if holders_payload is not None:
        # CoinGecko Pro shape: data.attributes.holders with percentage fields.
        holders = holders_payload.get("data", {}).get("attributes", {}).get("holders", [])
        top10_pct = sum(_f(h.get("percentage")) for h in holders[:10]) * (
            100.0 if holders and _f(holders[0].get("percentage")) <= 1.0 else 1.0
        )
        detail = f"top-10 holders control {top10_pct:.1f}% of supply (cap {max_top10:.0f}%)"
        result.gates.append(
            Gate(
                "holder_concentration",
                "PASS" if top10_pct <= max_top10 else "FAIL",
                detail,
                holders_src,
            )
        )
    else:
        try:
            accounts, rpc_src = rpc.largest_accounts(address)
        except Exception as exc:  # RPC rate-limited / unreachable
            result.gates.append(
                Gate(
                    "holder_concentration",
                    "WARN",
                    f"could not verify — largest-accounts lookup failed ({exc}); "
                    "set SOLANA_RPC_URL to a dedicated endpoint for reliable holder data",
                    "Solana RPC getTokenLargestAccounts",
                )
            )
            accounts = None
        supply = mint["supply_raw"] if mint else 0
        if accounts is None:
            pass  # WARN gate already appended above
        elif mint is None:
            result.gates.append(
                Gate(
                    "holder_concentration",
                    "WARN",
                    "could not verify — mint account (supply) unreachable via Solana RPC",
                    rpc_src,
                )
            )
        elif supply <= 0 or not accounts:
            result.gates.append(
                Gate("holder_concentration", "FAIL", "supply or largest-accounts data unavailable", rpc_src)
            )
        else:
            top10_raw = sum(a["amount_raw"] for a in accounts[:10])
            top1_raw = accounts[0]["amount_raw"]
            top10_pct = top10_raw / supply * 100
            top1_pct = top1_raw / supply * 100
            result.gates.append(
                Gate(
                    "holder_concentration",
                    "PASS" if top10_pct <= max_top10 else "FAIL",
                    f"top-10 token accounts hold {top10_pct:.1f}% of supply (cap {max_top10:.0f}%); "
                    f"largest single account {top1_pct:.1f}% (often the pool vault / launchpad curve — "
                    f"read together with the liquidity gates)",
                    f"{rpc_src} + supply from {mint_src}",
                )
            )

    return result


def format_screen(result: ScreenResult) -> str:
    lines = [
        f"=== TailScout — SCREEN {result.name} ({result.symbol}) ===",
        f"Token: {result.address}",
        "",
    ]
    for g in result.gates:
        lines.append(f"[{g.status:<4}] {g.name}")
        lines.append(f"       {g.detail}")
        lines.append(f"       source: {g.source}")
    lines.append("")
    lines.append(f"VERDICT: {result.verdict}")
    return "\n".join(lines)
