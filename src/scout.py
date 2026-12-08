"""SCOUT stage — surface new & trending Solana pools worth screening.

Pulls GeckoTerminal trending pools and newest pools on Solana, dedupes
by base token, and prints a compact candidate table. Every column is a
CoinGecko/GeckoTerminal field; the source endpoint is printed in the
header so the numbers are traceable.
"""

from __future__ import annotations

from datetime import datetime, timezone

from .coingecko_client import CoinGeckoClient


def _f(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _age_hours(iso_ts: str | None) -> float | None:
    if not iso_ts:
        return None
    try:
        created = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (datetime.now(timezone.utc) - created).total_seconds() / 3600.0


def _pool_row(pool: dict, origin: str) -> dict:
    attrs = pool["attributes"]
    base_rel = pool.get("relationships", {}).get("base_token", {}).get("data", {})
    tx = attrs.get("transactions", {}).get("h24", {})
    return {
        "origin": origin,
        "pool_name": attrs.get("name", "?"),
        "pool_address": attrs.get("address"),
        "base_token": (base_rel.get("id") or "").replace("solana_", ""),
        "reserve_usd": _f(attrs.get("reserve_in_usd")),
        "fdv_usd": _f(attrs.get("fdv_usd")),
        "volume_h24": _f(attrs.get("volume_usd", {}).get("h24")),
        "txns_h24": int(tx.get("buys", 0)) + int(tx.get("sells", 0)),
        "price_change_h24": _f(attrs.get("price_change_percentage", {}).get("h24")),
        "age_hours": _age_hours(attrs.get("pool_created_at")),
    }


def collect_candidates(client: CoinGeckoClient, limit: int = 15) -> tuple[list[dict], list[str]]:
    """Return (candidate rows, source labels used)."""
    sources: list[str] = []
    seen_tokens: set[str] = set()
    rows: list[dict] = []

    for fetcher, origin in ((client.trending_pools, "trending"), (client.new_pools, "new")):
        payload, label = fetcher()
        sources.append(label)
        for pool in payload.get("data", []):
            row = _pool_row(pool, origin)
            if not row["base_token"] or row["base_token"] in seen_tokens:
                continue
            seen_tokens.add(row["base_token"])
            rows.append(row)

    # Most liquid first — a scout cares about pools that can actually be traded.
    rows.sort(key=lambda r: r["reserve_usd"], reverse=True)
    return rows[:limit], sources


def format_scout(rows: list[dict], sources: list[str]) -> str:
    lines = ["=== TailScout — SCOUT (Solana) ===", "Sources:"]
    lines += [f"  - {s}" for s in sources]
    lines.append("")
    header = f"{'#':>2}  {'Pool':<22} {'Reserve $':>12} {'FDV $':>12} {'Vol 24h $':>12} {'Txns24h':>8} {'Chg24h%':>8} {'Age h':>7}  Origin"
    lines.append(header)
    lines.append("-" * len(header))
    for i, r in enumerate(rows, 1):
        age = f"{r['age_hours']:.1f}" if r["age_hours"] is not None else "?"
        lines.append(
            f"{i:>2}  {r['pool_name'][:22]:<22} {r['reserve_usd']:>12,.0f} {r['fdv_usd']:>12,.0f} "
            f"{r['volume_h24']:>12,.0f} {r['txns_h24']:>8,} {r['price_change_h24']:>8.1f} {age:>7}  {r['origin']}"
        )
        lines.append(f"      token: {r['base_token']}")
    lines.append("")
    lines.append("Next: run `screen <token>` on any candidate for the hard-gate check.")
    return "\n".join(lines)


def run_scout(limit: int = 15) -> str:
    client = CoinGeckoClient()
    rows, sources = collect_candidates(client, limit=limit)
    return format_scout(rows, sources)
