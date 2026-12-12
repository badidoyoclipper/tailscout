"""PATROL — the autonomous loop.

SCOUT finds candidates; PATROL screens the top ones *without being
asked*, remembers every verdict in a state file, and reports what is
new or changed since the last run. This is the difference between a
bot that answers questions and an agent that works on its own:

    patrol run -> scout -> screen top N -> compare with state ->
    report (new candidates, verdict changes, standing verdicts)

State lives in ``data/patrol_state.json`` (project-local, gitignored):
one entry per token with its latest verdict, per-gate statuses, and
first/last seen timestamps. A JSONL history line is appended per run
to ``data/patrol_history.jsonl`` so verdict changes stay auditable.

Failure behaviour mirrors the rest of TailScout: a candidate whose
screen raises is reported as ERROR with the exception text — never
silently dropped, never given an invented verdict.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .coingecko_client import CoinGeckoClient
from .scout import collect_candidates
from .screen import ScreenResult, run_screen

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STATE_PATH = PROJECT_ROOT / "data" / "patrol_state.json"
DEFAULT_HISTORY_PATH = PROJECT_ROOT / "data" / "patrol_history.jsonl"


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class PatrolEntry:
    address: str
    name: str
    symbol: str
    origin: str
    reserve_usd: float
    verdict: str  # PASS | WATCH | FAIL | ERROR
    gates: dict[str, str] = field(default_factory=dict)
    change: str = ""  # "" | "new" | "verdict: OLD -> NEW"
    error: str = ""


@dataclass
class PatrolReport:
    run_at: str
    candidates_seen: int
    screened: list[PatrolEntry] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)

    @property
    def changes(self) -> list[PatrolEntry]:
        return [e for e in self.screened if e.change]


def load_state(path: Path = DEFAULT_STATE_PATH) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_state(state: dict, path: Path = DEFAULT_STATE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def append_history(report: PatrolReport, path: Path = DEFAULT_HISTORY_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = {
        "run_at": report.run_at,
        "candidates_seen": report.candidates_seen,
        "screened": [
            {"address": e.address, "symbol": e.symbol, "verdict": e.verdict, "change": e.change}
            for e in report.screened
        ],
    }
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(line, ensure_ascii=False) + "\n")


def run_patrol(
    scout_limit: int = 15,
    screen_top: int = 5,
    state_path: Path = DEFAULT_STATE_PATH,
    history_path: Path = DEFAULT_HISTORY_PATH,
    screen_fn=run_screen,
) -> PatrolReport:
    """One patrol run: scout, screen the top candidates, diff vs state."""
    client = CoinGeckoClient()
    rows, sources = collect_candidates(client, limit=scout_limit)
    state = load_state(state_path)
    run_at = _now_iso()
    report = PatrolReport(run_at=run_at, candidates_seen=len(rows), sources=sources)

    for row in rows[:screen_top]:
        address = row["base_token"]
        previous = state.get(address)
        try:
            result: ScreenResult = screen_fn(address)
            entry = PatrolEntry(
                address=address,
                name=result.name,
                symbol=result.symbol,
                origin=row["origin"],
                reserve_usd=row["reserve_usd"],
                verdict=result.verdict,
                gates={g.name: g.status for g in result.gates},
            )
        except Exception as exc:  # endpoint failure is reported, never hidden
            entry = PatrolEntry(
                address=address,
                name=row["pool_name"],
                symbol="?",
                origin=row["origin"],
                reserve_usd=row["reserve_usd"],
                verdict="ERROR",
                error=str(exc),
            )
        if previous is None:
            entry.change = "new"
        elif previous.get("verdict") != entry.verdict:
            entry.change = f"verdict: {previous.get('verdict')} -> {entry.verdict}"
        report.screened.append(entry)

        state[address] = {
            "name": entry.name,
            "symbol": entry.symbol,
            "verdict": entry.verdict,
            "gates": entry.gates,
            "reserve_usd": entry.reserve_usd,
            "first_seen": (previous or {}).get("first_seen", run_at),
            "last_seen": run_at,
        }

    save_state(state, state_path)
    append_history(report, history_path)
    try:  # keep the static dashboard in sync; never fail a patrol over it
        from .dashboard import build_dashboard

        build_dashboard(state_path=state_path, history_path=history_path)
    except Exception:
        pass
    return report


def format_patrol(report: PatrolReport) -> str:
    """Plain-text patrol report (CLI + log files)."""
    lines = [
        f"=== TailScout — PATROL {report.run_at} ===",
        f"Scouted {report.candidates_seen} candidates; screened top {len(report.screened)}.",
        "",
    ]
    for i, e in enumerate(report.screened, 1):
        marker = f" [{e.change}]" if e.change else ""
        lines.append(
            f"{i}. {e.name} ({e.symbol}) — {e.verdict}{marker} · reserve ${e.reserve_usd:,.0f} · {e.origin}"
        )
        if e.verdict == "ERROR":
            lines.append(f"   error: {e.error}")
        else:
            failed = [n for n, s in e.gates.items() if s == "FAIL"]
            warned = [n for n, s in e.gates.items() if s == "WARN"]
            if failed:
                lines.append(f"   failed: {', '.join(failed)}")
            if warned:
                lines.append(f"   warned: {', '.join(warned)}")
        lines.append(f"   token: {e.address}")
    lines.append("")
    lines.append(f"Changes this run: {len(report.changes)}")
    lines.append("Sources:")
    lines += [f"  - {s}" for s in report.sources]
    return "\n".join(lines)
