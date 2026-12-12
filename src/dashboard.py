"""Static dashboard generator.

Renders ``dashboard/index.html`` — a single self-contained file (inline
CSS, no JavaScript, no external requests) from the patrol state and
history, so it can be hosted anywhere static files live (GitHub Pages,
IPFS, a plain file open). Regenerated automatically after every patrol
run; also available as ``tailscout.py dashboard``.

Everything shown comes from ``data/patrol_state.json`` and
``data/patrol_history.jsonl`` — the dashboard invents no numbers.
Token names/symbols are attacker-controlled strings, so all of them go
through html.escape before they touch the page.
"""

from __future__ import annotations

import html
import json
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STATE_PATH = PROJECT_ROOT / "data" / "patrol_state.json"
DEFAULT_HISTORY_PATH = PROJECT_ROOT / "data" / "patrol_history.jsonl"
DEFAULT_OUT_PATH = PROJECT_ROOT / "dashboard" / "index.html"

GATES = [
    ("mint_authority_revoked", "Mint"),
    ("freeze_authority_revoked", "Freeze"),
    ("liquidity_floor", "Liquidity"),
    ("pool_activity", "Activity"),
    ("token_age_sanity", "Age"),
    ("holder_concentration", "Holders"),
]

CSS = """
*{box-sizing:border-box;margin:0;padding:0}
body{background:#0b0f14;color:#e8eef2;font:16px/1.55 -apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif}
.wrap{max-width:1080px;margin:0 auto;padding:0 24px 64px}
.topbar{height:6px;background:#2ecc71}
header{padding:56px 0 8px}
h1{font-size:56px;letter-spacing:-1px}
.tag{color:#8a97a5;font-size:20px;margin-top:6px}
.tag b{color:#2ecc71}
.meta{color:#8a97a5;font-size:14px;margin-top:14px}
h2{font-size:26px;margin:48px 0 6px}
.sub{color:#8a97a5;margin-bottom:18px}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:14px;margin-top:28px}
.stat{background:#121922;border:1px solid #2a3644;border-radius:16px;padding:18px}
.stat .n{font-size:36px;font-weight:700}
.stat .l{color:#8a97a5;font-size:13px;text-transform:uppercase;letter-spacing:.08em;margin-top:2px}
.panel{background:#121922;border:1px solid #2a3644;border-radius:16px;padding:8px 22px}
table{width:100%;border-collapse:collapse}
th{color:#8a97a5;font-size:12px;text-transform:uppercase;letter-spacing:.08em;text-align:left;padding:14px 10px 10px}
td{padding:13px 10px;border-top:1px solid #1d2733;vertical-align:middle}
.name{font-weight:700}
.sym{color:#8a97a5;font-weight:400}
.addr{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:13px}
a{color:#3498db;text-decoration:none}
a:hover{text-decoration:underline}
.badge{display:inline-block;padding:3px 14px;border-radius:999px;font-weight:700;font-size:13px;color:#0a0e12}
.PASS{background:#2ecc71}.FAIL{background:#e74c3c}.WATCH{background:#f1c40f}.ERROR{background:#8a97a5}
.change{color:#f1c40f;font-size:14px}
.failed{color:#e74c3c;font-size:14px}
.dots{white-space:nowrap}
.dot{display:inline-block;width:12px;height:12px;border-radius:50%;margin-right:5px;vertical-align:middle}
.dPASS{background:#2ecc71}.dFAIL{background:#e74c3c}.dWATCH{background:#f1c40f}.dERROR{background:#8a97a5}
.gatelegend{color:#8a97a5;font-size:13px;margin-top:10px}
.run{padding:16px 0;border-top:1px solid #1d2733}
.run:first-child{border-top:none}
.run .when{font-weight:700}
.run .seen{color:#8a97a5;font-size:14px}
.chips{margin-top:10px;display:flex;flex-wrap:wrap;gap:8px}
.chip{background:#0b0f14;border:1px solid #2a3644;border-radius:999px;padding:5px 6px 5px 14px;font-size:14px}
.chip .badge{margin-left:8px}
.chip .change{margin-left:8px}
.stages{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:14px}
.stage{background:#121922;border:1px solid #2a3644;border-radius:16px;padding:18px}
.stage h3{color:#2ecc71;font-size:15px;letter-spacing:.06em;margin-bottom:8px}
.stage p{color:#c6d0da;font-size:14px}
footer{color:#8a97a5;font-size:14px;margin-top:56px;border-top:1px solid #1d2733;padding-top:22px}
code{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:13px;background:#121922;padding:2px 7px;border-radius:6px}
@media(max-width:720px){h1{font-size:40px}.hideS{display:none}}
"""


def _esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def _money(value: float | None) -> str:
    if value is None:
        return "—"
    return f"${value:,.0f}"


def _when(iso: str) -> str:
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return dt.strftime("%d %b %Y · %H:%M UTC")
    except ValueError:
        return iso


def _badge(verdict: str) -> str:
    v = verdict if verdict in ("PASS", "FAIL", "WATCH", "ERROR") else "ERROR"
    return f'<span class="badge {v}">{_esc(verdict)}</span>'


def _dots(gates: dict) -> str:
    out = []
    for key, label in GATES:
        status = gates.get(key, "ERROR")
        cls = status if status in ("PASS", "FAIL", "WATCH") else "ERROR"
        out.append(f'<span class="dot d{cls}" title="{_esc(label)}: {_esc(status)}"></span>')
    return f'<span class="dots">{"".join(out)}</span>'


def _failed_gates(gates: dict) -> str:
    labels = [label for key, label in GATES if gates.get(key) == "FAIL"]
    watch = [label for key, label in GATES if gates.get(key) == "WATCH"]
    parts = []
    if labels:
        parts.append(f'<span class="failed">failed: {_esc(", ".join(labels).lower())}</span>')
    if watch:
        parts.append(f'<span class="change">watch: {_esc(", ".join(watch).lower())}</span>')
    return " · ".join(parts)


def load_inputs(state_path: Path, history_path: Path) -> tuple[dict, list[dict]]:
    state = {}
    if state_path.exists():
        state = json.loads(state_path.read_text(encoding="utf-8"))
    history = []
    if history_path.exists():
        for line in history_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                history.append(json.loads(line))
    return state, history


def render_dashboard(state: dict, history: list[dict]) -> str:
    generated = datetime.now(timezone.utc).strftime("%d %b %Y · %H:%M UTC")
    verdicts = [t.get("verdict", "ERROR") for t in state.values()]
    counts = {v: verdicts.count(v) for v in ("PASS", "WATCH", "FAIL")}
    changes_total = sum(
        1
        for run in history
        for entry in run.get("screened", [])
        if entry.get("change")
    )

    # Latest patrol table (newest run, joined with remembered state).
    latest_rows = ""
    if history:
        latest = history[-1]
        for entry in latest.get("screened", []):
            token = state.get(entry.get("address", ""), {})
            change = entry.get("change", "")
            change_html = ""
            if change == "new":
                change_html = '<span class="change">new</span>'
            elif change:
                change_html = f'<span class="change">{_esc(change.replace("verdict: ", ""))}</span>'
            latest_rows += (
                "<tr>"
                f'<td><span class="name">{_esc(token.get("name", entry.get("symbol", "?")))}</span> '
                f'<span class="sym">({_esc(entry.get("symbol", ""))})</span></td>'
                f"<td>{_badge(entry.get('verdict', 'ERROR'))}</td>"
                f"<td>{_money(token.get('reserve_usd'))}</td>"
                f'<td class="hideS">{_failed_gates(token.get("gates", {}))}</td>'
                f"<td>{change_html}</td>"
                "</tr>"
            )
        latest_when = _when(latest.get("run_at", ""))
        latest_seen = latest.get("candidates_seen", "?")
    else:
        latest_when, latest_seen = "—", "?"

    # Every tracked token, newest activity first.
    tracked_rows = ""
    for address, token in sorted(
        state.items(), key=lambda kv: kv[1].get("last_seen", ""), reverse=True
    ):
        short = f"{address[:4]}…{address[-4:]}"
        tracked_rows += (
            "<tr>"
            f'<td><span class="name">{_esc(token.get("name", "?"))}</span> '
            f'<span class="sym">({_esc(token.get("symbol", ""))})</span><br>'
            f'<a class="addr" href="https://solscan.io/token/{_esc(address)}">{_esc(short)}</a></td>'
            f"<td>{_badge(token.get('verdict', 'ERROR'))}</td>"
            f"<td>{_dots(token.get('gates', {}))}</td>"
            f"<td>{_money(token.get('reserve_usd'))}</td>"
            f'<td class="hideS">{_when(token.get("first_seen", ""))}</td>'
            f'<td class="hideS">{_when(token.get("last_seen", ""))}</td>'
            "</tr>"
        )

    # Patrol history, newest first.
    runs_html = ""
    for run in reversed(history):
        chips = ""
        for entry in run.get("screened", []):
            change = entry.get("change", "")
            change_html = ""
            if change == "new":
                change_html = '<span class="change">new</span>'
            elif change:
                change_html = f'<span class="change">{_esc(change.replace("verdict: ", ""))}</span>'
            chips += (
                f'<span class="chip">{_esc(entry.get("symbol", "?"))}'
                f"{_badge(entry.get('verdict', 'ERROR'))}{change_html}</span>"
            )
        runs_html += (
            '<div class="run">'
            f'<span class="when">{_when(run.get("run_at", ""))}</span> '
            f'<span class="seen">· {run.get("candidates_seen", "?")} candidates scouted, '
            f'top {len(run.get("screened", []))} screened</span>'
            f'<div class="chips">{chips}</div></div>'
        )

    gate_legend = " · ".join(label for _, label in GATES)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>TailScout — patrol dashboard</title>
<meta name="description" content="TailScout: autonomous due diligence for Solana's long tail, grounded in CoinGecko data. Live patrol verdicts, hard-gate screens, verdict-change detection.">
<style>{CSS}</style>
</head>
<body>
<div class="topbar"></div>
<div class="wrap">
<header>
<h1>TailScout</h1>
<p class="tag">Autonomous due diligence for Solana's long tail — <b>powered by CoinGecko data</b></p>
<p class="meta">Patrol runs every 2 hours: scout trending + newest pools, screen the top candidates
against six hard gates, remember every verdict, flag every change.
Dashboard regenerated {generated}.</p>
</header>

<div class="stats">
<div class="stat"><div class="n">{len(history)}</div><div class="l">Patrol runs</div></div>
<div class="stat"><div class="n">{len(state)}</div><div class="l">Tokens tracked</div></div>
<div class="stat"><div class="n" style="color:#2ecc71">{counts["PASS"]}</div><div class="l">Pass</div></div>
<div class="stat"><div class="n" style="color:#f1c40f">{counts["WATCH"]}</div><div class="l">Watch</div></div>
<div class="stat"><div class="n" style="color:#e74c3c">{counts["FAIL"]}</div><div class="l">Fail</div></div>
<div class="stat"><div class="n">{changes_total}</div><div class="l">Changes flagged</div></div>
</div>

<h2>Latest patrol</h2>
<p class="sub">{latest_when} · {latest_seen} candidates scouted from CoinGecko trending + new pools, top screened below.</p>
<div class="panel"><table>
<tr><th>Token</th><th>Verdict</th><th>Pool reserve</th><th class="hideS">Gates</th><th>Change</th></tr>
{latest_rows}
</table></div>

<h2>All tracked tokens</h2>
<p class="sub">Every token the patrol has screened, with its latest verdict and per-gate results.</p>
<div class="panel"><table>
<tr><th>Token</th><th>Verdict</th><th>Gates</th><th>Pool reserve</th><th class="hideS">First seen</th><th class="hideS">Last seen</th></tr>
{tracked_rows}
</table>
<p class="gatelegend">Gate dots, left to right: {gate_legend}. Hover a dot for its status.</p>
</div>

<h2>Patrol history</h2>
<p class="sub">Every run, newest first. Verdict changes are flagged automatically — the agent notices when a token's safety profile moves.</p>
<div class="panel">{runs_html}</div>

<h2>How it works</h2>
<p class="sub">Five stages, one rule: every number carries the endpoint it came from. No data, no number — TailScout never estimates.</p>
<div class="stages">
<div class="stage"><h3>SCOUT</h3><p>CoinGecko trending + newest Solana pools, ranked by reserve and activity.</p></div>
<div class="stage"><h3>SCREEN</h3><p>Six hard gates: mint &amp; freeze authority proven on-chain, liquidity floor, pool activity, pool age, holder concentration. One failure fails everything — gates, not scores.</p></div>
<div class="stage"><h3>MEMO</h3><p>A due-diligence memo per token, every figure source-labelled with the CoinGecko endpoint behind it.</p></div>
<div class="stage"><h3>PRICE-CHECK</h3><p>Before any trade, the executable Jupiter quote is compared to CoinGecko's market price. Too far off? The agent blocks its own trade.</p></div>
<div class="stage"><h3>PATROL</h3><p>The autonomous loop behind this page: scout, screen, remember, diff, report — every 2 hours, unattended.</p></div>
</div>

<footer>
<p>Live in Telegram: <a href="https://t.me/sibondet_bot">@sibondet_bot</a> — <code>/scout</code> <code>/screen</code> <code>/memo</code> <code>/pricecheck</code></p>
<p style="margin-top:10px">Data sources: CoinGecko Pro API (trending_pools, new_pools, token pools, top_holders),
Solana RPC mint accounts, Jupiter quote API. Built for the Superteam Earn “Long Tail: AI Agents with CoinGecko Data” track.</p>
</footer>
</div>
</body>
</html>
"""


def build_dashboard(
    state_path: Path = DEFAULT_STATE_PATH,
    history_path: Path = DEFAULT_HISTORY_PATH,
    out_path: Path = DEFAULT_OUT_PATH,
) -> Path:
    state, history = load_inputs(state_path, history_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render_dashboard(state, history), encoding="utf-8")
    return out_path
