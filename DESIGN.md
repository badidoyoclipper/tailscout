# TailScout — Design

## Problem

Solana's long tail mints thousands of tokens a day. A human (or an agent
about to trade) cannot manually verify each one: Is the mint authority
still live? Can holders be frozen? Is there real liquidity, real
activity, or three wallets holding 90%? Existing dashboards show some of
this, but an *agent* needs it as a decision: pass/fail, with receipts.

TailScout turns CoinGecko's onchain data into that decision, in four
stages, and refuses to print a number it cannot source.

## Architecture

```
                ┌────────────────────────────┐
                │  CoinGecko onchain API     │
                │  free: GeckoTerminal       │
                │  pro:  pro-api + API key   │
                └─────────────▲──────────────┘
                              │  (payload, source_label)
   ┌──────────┐   ┌───────────┴───┐   ┌──────────────┐   ┌──────────────┐
   │  SCOUT   │──▶│    SCREEN     │──▶│     MEMO     │   │ PRICE-CHECK  │
   │ trending │   │  hard gates   │   │  diligence   │   │ Jupiter quote│
   │ + new    │   │  PASS/WATCH/  │   │  memo (md)   │   │ vs CG price  │
   │ pools    │   │  FAIL         │   │              │   │ OK/WARN/BLOCK│
   └──────────┘   └───────▲───────┘   └──────▲───────┘   └──────────────┘
                          │                  │
                ┌─────────┴──────────────────┴───┐
                │  Solana JSON-RPC               │
                │  getAccountInfo (authorities,  │
                │  extensions) ·                 │
                │  getTokenLargestAccounts       │
                └────────────────────────────────┘
```

Key design decisions:

1. **One client, two tiers.** All CoinGecko access goes through
   `CoinGeckoClient`. Free GeckoTerminal and Pro/Analyst expose the same
   endpoint shapes, so the tier switch is a base-URL + header change in
   exactly one place. The project demos today with zero keys and gets
   strictly better (rate limits, `top_holders`, megafilter) when the
   hackathon Analyst key lands.
2. **Traceability as a type.** Every client/RPC method returns
   `(payload, source_label)`. Formatters are forced to carry the label
   into the output. "Grounded in data" is enforced structurally, not by
   author discipline.
3. **Authorities are proven on-chain, not inferred.** Price APIs don't
   prove revocation; the Solana mint account does. SCREEN reads
   `mintAuthority`/`freezeAuthority` via `getAccountInfo` (jsonParsed).
4. **Gates, not scores.** A single blended score hides the one fatal
   flaw. Each gate is independent, prints its value + threshold +
   source, and the verdict is FAIL if *any* gate fails — the way a
   human screener actually works.
5. **The agent checks its own action.** PRICE-CHECK closes the loop:
   before a swap is signed, the executable Jupiter price is compared
   with CoinGecko's market price and can be BLOCKed. Monitoring →
   decision → guarded action.

## Pipeline stages

| Stage | Inputs | Outputs | Failure behaviour |
|---|---|---|---|
| SCOUT | trending_pools, new_pools | ranked candidate table | endpoint error → explicit error, no partial table |
| SCREEN | token pools, mint account, largest accounts (or Pro top_holders) | per-gate PASS/WARN/FAIL + verdict | missing pools → gates FAIL with reason (never silently PASS) |
| MEMO | token, pools, OHLCV, info, holders, mint account, SCREEN | markdown memo, every figure sourced | unavailable sections say "unavailable", never estimated |
| PRICE-CHECK | Jupiter quote, CG token price, CG SOL price | OK/WARN/BLOCK + gap % | quote/price fetch error → error out, no verdict |

## Judging-criteria mapping

| Criterion | How TailScout answers it |
|---|---|
| **Usefulness** | Screens the exact risk checks a Solana long-tail trader runs daily; output is a decision (PASS/WATCH/FAIL, BLOCK) not a data dump. |
| **CoinGecko data at work** | Every stage is driven by CoinGecko/GeckoTerminal endpoints: discovery, price, FDV, liquidity, volume, OHLCV, categories, holders. The Pro upgrade path is built in. |
| **Execution** | Runs end-to-end today on free public endpoints: `pip install requests`, four CLI commands, real outputs in `examples/`. A judge can reproduce from this README alone. |
| **Solana integration** | Mint-account forensics + holder concentration via Solana RPC; swap guarding against real Jupiter quotes on Solana mainnet. |
| **Design & demo** | CLI output is the demo surface for v1; Telegram front-end + dashboard are the roadmap items below; 3-minute demo script follows SCOUT → SCREEN → MEMO → PRICE-CHECK on one live token. |
| **Track lens: acts reliably on its own, answers grounded in data** | `(payload, source_label)` everywhere; PRICE-CHECK is an autonomous guard with an explicit BLOCK state. |

## Threshold defaults (SCREEN)

| Gate | Default | Rationale |
|---|---|---|
| liquidity floor | $10,000 top-pool reserve | below this, exit slippage is punitive for any size |
| holder concentration | top-10 accounts ≤ 50% of supply | above this, a handful of wallets *is* the market |
| pool activity | ≥ 100 txns / 24h in top pool | filters dead/painted pools |
| pool age | FAIL < 10 min, WARN < 1 h | the first minutes of a pool are unjudgeable |
| authorities | must be null | a live mint or freeze authority is disqualifying, full stop |

All thresholds are env-overridable (see `.env.example`).

## Build roadmap to 15 Dec 2026

- **8 Dec (done):** v1 scaffold + working core — client (free⇄Pro), RPC
  helpers, all four stages, CLI, real end-to-end demo in `examples/`.
- **8 Dec (done, ahead of plan):** Telegram front-end live (@sibondet_bot,
  bot commands + patrol brief); Analyst key claimed and active —
  `top_holders` + higher rate limits on. PATROL loop added: scout +
  auto-screen top 5 every 2 h (systemd timer), verdict memory in
  `data/patrol_state.json`, change detection between runs. First live
  patrol: Fartcoin PASS, TRUMP FAIL (holders), ZEC FAIL (live mint
  authority), CATE PASS, AVA FAIL (holders); a real PRICE-CHECK BLOCK
  captured (SANTAHAT, +9.65% gap, 53% impact) — both in `examples/`.
- **11–12 Dec:** static dashboard (GitHub Pages) rendering the latest
  scout table + screen verdicts; polish memo formatting.
- **13 Dec:** record the ≤3-minute demo video (one live token through
  all four stages, ending on a PRICE-CHECK BLOCK example).
- **14 Dec:** README screenshots/GIFs, final end-to-end rehearsal from a
  clean clone.
- **15 Dec:** submit on Superteam Earn before 23:59 UTC.

## Known limitations (v1)

- Free GeckoTerminal tier is rate-limited (~30 calls/min/IP) and has no
  `top_holders`; holder concentration on the free tier uses Solana RPC
  largest accounts, where the largest account is often the pool vault —
  the memo says this explicitly next to the figure.
- Public Solana RPC is rate-limited; production use should set
  `SOLANA_RPC_URL` to a dedicated endpoint.
- PRICE-CHECK guards the *quote*, not execution: quotes move, and the
  check should be re-run at signing time (by design — it is cheap).
