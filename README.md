# TailScout

**A Solana long-tail token due-diligence + new-pool scout agent, powered by CoinGecko data.**

TailScout watches the long tail of Solana markets — the thousands of new pools that appear every day — screens them against hard safety gates, writes a due-diligence memo for any token where **every number is traceable to the endpoint it came from**, and guards swaps by checking a Jupiter quote against CoinGecko's market price before any trade is signed.


**Live:** [dashboard](https://badidoyoclipper.github.io/tailscout/dashboard/) · [Telegram bot @sibondet_bot](https://t.me/sibondet_bot) · [demo video (2:21)](https://youtu.be/g5lw0JV6Nxw)

Built for the Superteam Earn **"Long Tail: AI Agents with Coingecko Data"** track (CoinGecko × Superteam hackathon).

> Real outputs from live runs are in [`examples/`](examples/): a PASS screen, a FAIL screen (Zcash, mint authority live), a memo, a price-check, a price-check **BLOCK**, and a patrol report — all generated against live mainnet data.

## What it does

| Stage | Command | What happens |
|---|---|---|
| **SCOUT** | `tailscout scout` | Fetches trending + newest Solana pools from CoinGecko's onchain API, dedupes by token, ranks candidates by liquidity. |
| **SCREEN** | `tailscout screen <address>` | Hard gates: mint authority revoked? freeze authority revoked? liquidity floor? holder concentration cap? minimum pool activity? pool age sanity? Each gate prints PASS/WARN/FAIL, the value, and the endpoint it came from. |
| **MEMO** | `tailscout memo <address>` | A markdown due-diligence memo: market snapshot, 7-day price history (pool OHLCV), price action & flow, liquidity breakdown, top holders, security flags (authorities, Token-2022 extensions), category comparables + trending-cohort medians, and the SCREEN verdict. Every figure is labelled with its source endpoint. |
| **PRICE-CHECK** | `tailscout pricecheck <address> <sol_amount>` | Compares a live Jupiter swap quote against CoinGecko's market price and returns OK / WARN / **BLOCK** when the execution price deviates beyond a threshold — an agent checking its own action against grounded data before funds move. |
| **PATROL** | `tailscout patrol` | The autonomous loop: SCOUT + SCREEN run on the top candidates *without being asked*, every verdict is remembered in `data/patrol_state.json`, and the report flags what is new or changed since the last run. Runs on a 2-hour systemd timer in the author's deployment. |

Real verdicts from live patrol runs: Fartcoin **PASS** — and OFFICIAL TRUMP **FAIL** (holder concentration), Zcash **FAIL** (mint authority still live despite $3.0M liquidity — see `examples/demo_screen_fail.txt`), Ponke **FAIL** (mint authority + holder concentration), and price-check **BLOCK**s at +9.65% (53% price impact) and +4.20% off market (see `examples/demo_pricecheck_block.txt`). The gates bite on big names too, not just on memecoins. On 12 Dec the patrol flagged four verdict changes (WATCH → PASS) between consecutive runs — the change detection doing its job.

## Screenshots

From the demo video, rendered from live 12 Dec 2026 data (patrol verdicts,
a hard-gate FAIL, and a price-check BLOCK):

![Patrol — autonomous verdicts with change detection](examples/screenshot_patrol.png)
![Screen — Zcash FAILs on live mint authority despite $3.0M liquidity](examples/screenshot_screen_fail.png)
![Price-check — BLOCK at +4.20% above CoinGecko market price](examples/screenshot_pricecheck_block.png)

## Setup

Requirements: Python 3.10+ and `requests`. No API key is needed to run — TailScout starts on the free GeckoTerminal public API (CoinGecko's onchain API).

```bash
git clone <this-repo> && cd longtail-agent
python3 -m venv .venv && source .venv/bin/activate   # optional
pip install requests

# optional configuration (thresholds, API key, RPC) — see .env.example
cp .env.example .env
```

Run it:

```bash
python tailscout.py scout
python tailscout.py screen 2V1VcRwbu9qpdfApnZ8iMwX8dTjZJK8eRy55jR5Upump
python tailscout.py memo 2V1VcRwbu9qpdfApnZ8iMwX8dTjZJK8eRy55jR5Upump --out memo.md
python tailscout.py pricecheck 2V1VcRwbu9qpdfApnZ8iMwX8dTjZJK8eRy55jR5Upump 0.5
python tailscout.py patrol            # autonomous: scout + screen top 5 + diff vs last run
python tailscout.py dashboard         # regenerate dashboard/index.html (also auto-run after patrol)
```

(Equivalently: `python -m src.cli …`.)

### Upgrading to a CoinGecko Analyst/Pro key

Set `COINGECKO_API_KEY` in `.env` (or the environment). The client then switches to `https://pro-api.coingecko.com/api/v3/onchain` with the `x-cg-pro-api-key` header — higher rate limits and the onchain `top_holders` endpoint — with **no code changes anywhere else**, because both tiers expose the same endpoint shapes and every module goes through `src/coingecko_client.py`.

## Telegram front-end

The same four stages are available in a Telegram bot — a dedicated bot
created for TailScout via @BotFather (live as **@sibondet_bot**). The
token is supplied either via `.env` as `TELEGRAM_BOT_TOKEN` or, in the
author's deployment, from a Secure Vault connection at startup — it is
never committed and never written to disk:

```
/scout [limit]                      new & trending pool candidates (compact)
/screen <token_address>             hard-gate screen → PASS / WATCH / FAIL
/memo <token_address>               due-diligence memo, sent as a .md document
/pricecheck <token_address> <sol>   Jupiter quote vs CoinGecko → OK / WARN / BLOCK
```

```bash
python tailscout_bot.py                    # long-polling bot (requests only)
python tailscout_bot.py --brief <chat_id>  # one scheduled scout brief, then exit
```

The brief is a full PATROL run — the top candidates arrive already
screened, with verdict badges and 🆕/🔁 change markers against the
remembered state — so a scheduled push is a set of decisions, not just a
list. An optional
`TELEGRAM_ALLOWED_CHAT_IDS` allowlist restricts the bot to the operator's
chats, and heavy commands are rate-limited per chat. The bot calls the
same stage functions as the CLI (`run_scout` / `run_screen` /
`build_memo` / `run_pricecheck`), so chat output can never diverge from
CLI output.

## How CoinGecko API is used

CoinGecko data is the core of every stage — via the GeckoTerminal public API (free tier of CoinGecko's onchain API) today, and the CoinGecko Pro/Analyst onchain API when a key is provided:

- `GET /networks/solana/trending_pools` and `GET /networks/solana/new_pools` — SCOUT candidate discovery.
- `GET /networks/solana/tokens/{address}` — price, FDV, market cap, total liquidity, 24h volume, supply (MEMO snapshot, PRICE-CHECK reference price, SOL/USD reference).
- `GET /networks/solana/tokens/{address}/pools` — top-pool liquidity, transaction counts, pool creation time (SCREEN gates, MEMO liquidity & flow).
- `GET /networks/solana/pools/{pool}/ohlcv/day` — 7 daily candles for the MEMO price-history section.
- `GET /networks/solana/tokens/{address}/info` — CoinGecko categories and GT score (MEMO comparables).
- `GET /networks/solana/tokens/{address}/top_holders` — holder distribution (Pro/Analyst tier; free tier falls back to Solana RPC largest accounts, labelled as such).

**Grounding rule:** no number appears in any output without the endpoint that produced it printed next to it. If an endpoint returns nothing, the output says so instead of estimating.

## How Solana is used

- **Mint-account forensics via Solana JSON-RPC** (`getAccountInfo`, jsonParsed): `mintAuthority` and `freezeAuthority` are read directly from the mint account — the only place revocation can actually be proven. Token-2022 extensions (permanent delegate, transfer-fee config, …) are flagged from the same account.
- **Holder concentration via Solana JSON-RPC** (`getTokenLargestAccounts` + mint supply) on the free tier.
- **Swap guarding via Jupiter on Solana**: PRICE-CHECK requests a real Jupiter quote (SOL → token) — the same quote a Solana trader or agent would sign — and validates it against CoinGecko's market price before execution.
- All screening targets are Solana mainnet tokens and pools; pool/token addresses throughout are Solana addresses.

## Built during the hackathon (from 1 Dec 2026)

This is a **new, standalone project**, started **8 December 2026** inside the hackathon build window (1–15 Dec 2026). It is not a reskin of any existing project: the codebase, gates, memo format and price-check guard were designed and written for this track. It draws on the author's day-to-day experience screening Solana memecoins — the gate list mirrors the checks a human screener runs before touching a long-tail token — but all code here is new. See [`DESIGN.md`](DESIGN.md) for the architecture and the build roadmap to the 15 Dec deadline.

## Project layout

```
tailscout.py            entrypoint shim
tailscout_bot.py        Telegram bot entrypoint shim
src/
  telegram_bot.py       Telegram front-end (commands + scheduled brief)
  coingecko_client.py   CoinGecko/GeckoTerminal client (free ⇄ Pro switch)
  solana_rpc.py         Solana JSON-RPC helpers (mint info, largest accounts)
  scout.py              SCOUT stage
  screen.py             SCREEN stage (hard gates)
  memo.py               MEMO stage (due-diligence memo)
  pricecheck.py         PRICE-CHECK stage (Jupiter vs CoinGecko)
  patrol.py             PATROL loop (scout + auto-screen + verdict memory)
  cli.py                argparse CLI
examples/               real outputs from a live run
```

## Roadmap (to 15 Dec)

- ~~Telegram front-end~~ — done 8 Dec: live as @sibondet_bot, plus PATROL briefs.
- ~~Autonomous patrol~~ — done 8 Dec: 2-hour timer, verdict memory, change detection.
- ~~Analyst-key pass~~ — done 8 Dec: `top_holders` live via the Pro client.
- ~~Static dashboard~~ — done 12 Dec: `dashboard/index.html`, one self-contained file (no JS, no external requests) rendering patrol stats, the latest patrol, every tracked token with per-gate dots, and full run history with flagged verdict changes. Regenerated automatically after every patrol run; host it anywhere static (GitHub Pages-ready).
- ~~Demo video~~ — done 12 Dec: 2:21, narrated, captions burned in, built from that morning's live patrol + fresh SCREEN PASS/FAIL + a fresh PRICE-CHECK BLOCK (+4.20%). Render script and captured outputs in `demo/`.

## License

MIT.
