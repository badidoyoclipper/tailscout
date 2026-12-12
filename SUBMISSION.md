# Superteam Earn submission — SUBMITTED 12 Dec 2026

Status: received ("Submission Received!"), editable until the deadline.
Listing: https://superteam.fun/earn/listing/long-tail-ai-agents-with-coingecko-data/
No separate entry URL is issued; the listing page shows "Edit Submission" when signed in as thebadidoyo@gmail.com. Team X handle entered: @badidoyo.

Track: **Long Tail: AI Agents with Coingecko Data** (CoinGecko × Superteam)
Deadline: **15 Dec 2026 23:59 UTC**

## Title

TailScout — an autonomous agent that scouts Solana's long tail, screens it
against hard safety gates, and refuses trades that don't check out

## Links (fill in before submitting)

- GitHub repo: https://github.com/badidoyoclipper/tailscout
- Demo video (2:21): https://youtu.be/g5lw0JV6Nxw
- Live Telegram bot: https://t.me/sibondet_bot
- Dashboard: https://badidoyoclipper.github.io/tailscout/dashboard/

## Description (paste-ready)

Solana mints thousands of new tokens a day, and most of them are traps.
TailScout is an autonomous due-diligence agent for that long tail, built
entirely on CoinGecko data.

It works in five stages. **SCOUT** pulls trending + newest Solana pools
from CoinGecko's onchain API and ranks candidates. **SCREEN** runs six
hard safety gates — mint and freeze authority proven directly from the
Solana mint account, liquidity floor, pool activity, pool age, and holder
concentration from CoinGecko's `top_holders`. Gates, not scores: one
failure fails everything. **MEMO** writes a due-diligence report where
every number is labelled with the endpoint it came from. **PRICE-CHECK**
guards the agent's own actions: before any trade, it compares the
executable Jupiter quote against CoinGecko's market price and returns
OK / WARN / **BLOCK** — the agent refuses its own trade when execution
would land too far from market. **PATROL** is the autonomous loop: every
2 hours, unattended, it scouts, screens the top candidates, remembers
every verdict, and flags what changed since the last run. A static
dashboard publishes the patrol's stats, latest run, every tracked token
with per-gate results, and full history with flagged verdict changes.

The design rule throughout: **every number carries its source, and if the
data isn't there, TailScout says so — it never estimates.** Endpoint
failures are reported as errors, never hidden or smoothed over.

It is live, not a mockup. The Telegram bot (@sibondet_bot) answers
`/scout`, `/screen`, `/memo` and `/pricecheck` as verdict cards. Real
verdicts from live patrol runs: Fartcoin PASS; OFFICIAL TRUMP FAIL
(holder concentration); Zcash on Solana FAIL — $3.0M of liquidity and
five gates passing, but its mint authority is still live; Ponke FAIL
(mint authority + holders). Price-check has BLOCKed real quotes at
+9.65% (53% price impact) and +4.20% above CoinGecko's market price.
On 12 Dec the patrol flagged four verdict changes between consecutive
runs. The gates bite on big names too, not just memecoins.

CoinGecko is not a garnish here — it is the data plane of every stage:
`trending_pools` and `new_pools` feed the scout and patrol, token pools
and OHLCV feed the screen and memo, `top_holders` powers the
concentration gate, and the market price is the ground truth the
price-check defends. The client is two-tier: it runs keyless on the free
GeckoTerminal public API, and switches to the Pro API (Analyst key,
higher limits, `top_holders`) with no code changes.

Built from scratch during the hackathon (started 8 Dec 2026). Python,
`requests` only. Clone, `pip install requests`, and
`python tailscout.py scout` works with no API key.

## How to try it (60 seconds)

1. Telegram: open @sibondet_bot, send `/screen` with any Solana token
   address — or `/scout` to see today's candidates.
2. Locally: `git clone https://github.com/badidoyoclipper/tailscout`, `pip install requests`,
   `python tailscout.py screen 2V1VcRwbu9qpdfApnZ8iMwX8dTjZJK8eRy55jR5Upump`
3. Dashboard: open the dashboard link above.

---

# Checklist for the author (not part of the submission text)

## 1. Push to GitHub

```bash
# create an empty PUBLIC repo named e.g. tailscout on github.com first
cd ~/workspace/longtail-agent   # (on the machine holding the repo)
git remote add origin https://github.com/<username>/tailscout.git
git push -u origin main        # check branch name with: git branch
```

Verified 12 Dec: full history secret-scanned (no API keys, no bot token,
no .env tracked); clean-clone rehearsal passed keyless (scout, screen,
dashboard all run; holder gate degrades to WATCH without a Pro key).

## 2. Enable GitHub Pages (dashboard)

Repo → Settings → Pages → Source: **Deploy from a branch** → Branch:
`main`, folder: `/ (root)` → Save. Dashboard then lives at
`https://<username>.github.io/tailscout/dashboard/`.

## 3. Upload the demo video

`demo/tailscout-demo.mp4` (2:21, 5.5 MB) → **YouTube, Loom or X** (the
listing names these three; Drive is not listed). Must be viewable by
anyone with the link — YouTube unlisted works. Paste the URL above and
into the submission.

## 4. Submit on Superteam Earn

- Paste title + description, fill the three links.
- Submit before **15 Dec 2026 23:59 UTC (16 Dec 06:59 WIB)** — aim for
  15 Dec evening WIB, not the last hour.

Authorization: 12 Dec 2026 the author handed full edit authority for this
submission to Muse ("semua kuserahkan padamu, kalau memang perlu ada yang
diedit, langsung lakukan saja, lalu kabari saya") — edits until the deadline
do not need per-edit approval; report after each change.
