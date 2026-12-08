"""Minimal Solana JSON-RPC helpers (stdlib + requests only).

TailScout uses Solana RPC for the two things an off-chain price API
cannot prove:

* the mint account itself — ``mintAuthority`` / ``freezeAuthority``
  (revoked or still live is *the* core meme-gate check), and
* the largest token accounts — holder concentration, computed against
  the mint's total supply.

Default endpoint is the public mainnet RPC; override with
``SOLANA_RPC_URL`` (e.g. a Helius/QuickNode URL) for production use.
Every helper returns ``(data, source_label)`` for traceability.
"""

from __future__ import annotations

import os
import time
from typing import Any, Optional

import requests

DEFAULT_RPC = "https://api.mainnet-beta.solana.com"


class SolanaRPCError(RuntimeError):
    pass


class SolanaRPC:
    def __init__(self, url: Optional[str] = None, timeout: int = 45) -> None:
        self.url = url or os.getenv("SOLANA_RPC_URL", DEFAULT_RPC)
        self.timeout = timeout
        self._id = 0

    def _call(self, method: str, params: list, max_retries: int = 4) -> tuple[Any, str]:
        label = f"Solana RPC {method} ({self.url})"
        last_exc: Exception | None = None
        for attempt in range(max_retries):
            self._id += 1
            try:
                resp = requests.post(
                    self.url,
                    json={"jsonrpc": "2.0", "id": self._id, "method": method, "params": params},
                    timeout=self.timeout,
                )
                if resp.status_code in (429, 500, 502, 503, 504):
                    last_exc = SolanaRPCError(f"HTTP {resp.status_code}")
                else:
                    resp.raise_for_status()
                    body = resp.json()
                    if "error" in body:
                        raise SolanaRPCError(f"{label} error: {body['error']}")
                    return body.get("result"), label
            except (requests.RequestException, ValueError) as exc:
                last_exc = exc
            if attempt < max_retries - 1:
                time.sleep(2 ** attempt * 2)  # 2s, 4s, 8s — public RPC 429s are common
        raise SolanaRPCError(f"{label} failed after {max_retries} tries: {last_exc}")

    def mint_info(self, mint_address: str) -> tuple[dict, str]:
        """Parsed mint account: authorities, supply, decimals, extensions."""
        result, label = self._call(
            "getAccountInfo", [mint_address, {"encoding": "jsonParsed"}]
        )
        value = (result or {}).get("value")
        if not value:
            raise SolanaRPCError(f"mint account not found: {mint_address}")
        parsed = value["data"]["parsed"]
        if parsed.get("type") != "mint":
            raise SolanaRPCError(f"account {mint_address} is not a mint (type={parsed.get('type')})")
        info = parsed["info"]
        return {
            "mint_authority": info.get("mintAuthority"),
            "freeze_authority": info.get("freezeAuthority"),
            "supply_raw": int(info.get("supply", 0)),
            "decimals": int(info.get("decimals", 0)),
            "extensions": [e.get("extension") for e in info.get("extensions", [])],
            "program": value.get("owner"),
        }, label

    def largest_accounts(self, mint_address: str) -> tuple[list[dict], str]:
        """Top-20 token accounts by balance (raw amounts)."""
        result, label = self._call("getTokenLargestAccounts", [mint_address])
        accounts = []
        for entry in (result or {}).get("value", []):
            accounts.append(
                {
                    "address": entry["address"],
                    "amount_raw": int(entry["amount"]),
                    "ui_amount": float(entry.get("uiAmount") or 0),
                }
            )
        return accounts, label
