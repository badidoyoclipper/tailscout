"""CoinGecko / GeckoTerminal API client.

TailScout talks to CoinGecko's onchain data through two interchangeable
front doors that expose the *same* endpoint shapes:

* FREE (default, no key): GeckoTerminal public API
  ``https://api.geckoterminal.com/api/v2`` — CoinGecko's onchain API.
* PRO / Analyst (optional): set ``COINGECKO_API_KEY`` and the client
  switches to ``https://pro-api.coingecko.com/api/v3/onchain`` and sends
  the ``x-cg-pro-api-key`` header. Nothing else in the codebase changes:
  every method returns ``(payload, source_label)`` where the label names
  the exact endpoint a figure came from, so output stays traceable
  (the hackathon judging criterion "grounded in data").

Free-tier notes: GeckoTerminal allows ~30 calls/minute per IP and
responses can be slow through a proxy, so we use a 45 s timeout and
exponential backoff on 429 / 5xx / network errors.
"""

from __future__ import annotations

import os
import time
from typing import Any, Optional

import requests

FREE_BASE = "https://api.geckoterminal.com/api/v2"
PRO_BASE = "https://pro-api.coingecko.com/api/v3/onchain"

NETWORK = "solana"


class CoinGeckoError(RuntimeError):
    """Raised when an endpoint cannot be fetched after retries."""


class CoinGeckoClient:
    def __init__(
        self,
        api_key: Optional[str] = None,
        timeout: int = 60,
        max_retries: int = 4,
    ) -> None:
        self.api_key = api_key if api_key is not None else os.getenv("COINGECKO_API_KEY", "")
        self.timeout = timeout
        self.max_retries = max_retries
        self.session = requests.Session()
        if self.api_key:
            self.base = PRO_BASE
            self.session.headers.update({"x-cg-pro-api-key": self.api_key})
            self.tier = "CoinGecko Pro API (Analyst key)"
        else:
            self.base = FREE_BASE
            self.tier = "GeckoTerminal public API (CoinGecko onchain, free)"
        self.session.headers.update({"Accept": "application/json"})

    # ------------------------------------------------------------------
    # low-level GET with retry/backoff. Returns (json, source_label).
    # ------------------------------------------------------------------
    def _get(self, path: str, params: Optional[dict] = None) -> tuple[Any, str]:
        url = f"{self.base}{path}"
        label = f"{self.tier}: GET {path}"
        last_exc: Optional[Exception] = None
        for attempt in range(self.max_retries):
            try:
                resp = self.session.get(url, params=params, timeout=self.timeout)
                if resp.status_code == 200:
                    return resp.json(), label
                if resp.status_code == 404:
                    raise CoinGeckoError(f"404 Not Found: {label}")
                if resp.status_code in (429, 500, 502, 503, 504):
                    last_exc = CoinGeckoError(f"HTTP {resp.status_code}: {label}")
                else:
                    raise CoinGeckoError(f"HTTP {resp.status_code}: {label}")
            except (requests.Timeout, requests.ConnectionError) as exc:
                last_exc = exc
            if attempt < self.max_retries - 1:
                time.sleep(2 ** attempt * 2)  # 2s, 4s
        raise CoinGeckoError(f"failed after {self.max_retries} tries: {label} ({last_exc})")

    # ------------------------------------------------------------------
    # Endpoint wrappers. Each returns (payload, source_label).
    # ------------------------------------------------------------------
    def trending_pools(self, network: str = NETWORK, page: int = 1):
        return self._get(f"/networks/{network}/trending_pools", {"page": page})

    def new_pools(self, network: str = NETWORK, page: int = 1):
        return self._get(f"/networks/{network}/new_pools", {"page": page})

    def token(self, address: str, network: str = NETWORK):
        """Core token stats: price, FDV, market cap, total reserve, 24h volume."""
        return self._get(f"/networks/{network}/tokens/{address}")

    def token_info(self, address: str, network: str = NETWORK):
        """Extended token info: description, links, gt_score, categories."""
        return self._get(f"/networks/{network}/tokens/{address}/info")

    def token_pools(self, address: str, network: str = NETWORK, page: int = 1):
        """Pools for a token, sorted by reserve (liquidity) descending.

        Note: the free GeckoTerminal tier rejects the ``sort`` query param
        on this endpoint (HTTP 400), so sorting is done client-side.
        """
        payload, label = self._get(
            f"/networks/{network}/tokens/{address}/pools", {"page": page}
        )
        pools = payload.get("data", [])
        pools.sort(
            key=lambda p: float(p.get("attributes", {}).get("reserve_in_usd") or 0),
            reverse=True,
        )
        payload["data"] = pools
        return payload, label

    def pool_ohlcv(
        self,
        pool_address: str,
        timeframe: str = "day",
        aggregate: int = 1,
        limit: int = 7,
        network: str = NETWORK,
    ):
        """OHLCV candles for a pool (used for the memo's price-history section)."""
        return self._get(
            f"/networks/{network}/pools/{pool_address}/ohlcv/{timeframe}",
            {"aggregate": aggregate, "limit": limit},
        )

    def top_holders(self, address: str, network: str = NETWORK):
        """Top holders — CoinGecko Pro/Analyst only.

        Returns (payload, label) or (None, reason) on the free tier so
        callers can fall back to Solana RPC largest-accounts data.
        """
        if not self.api_key:
            return None, "top_holders requires a CoinGecko Pro/Analyst key (not set)"
        try:
            return self._get(f"/networks/{network}/tokens/{address}/top_holders")
        except CoinGeckoError as exc:
            return None, str(exc)

    def token_price_usd(self, address: str, network: str = NETWORK) -> tuple[float, str]:
        payload, label = self.token(address, network)
        attrs = payload["data"]["attributes"]
        return float(attrs["price_usd"]), label
