"""Collect board state from the shared homes and the tools' own outputs.

Read-only. Sources:
- NOTES files (*NOTES*.md / *NOTES*.txt / *STATUS*.txt) under the given roots
- the shared usage log (per-program spend this month)
- a recording-command-center SQLite db, if given
- shotlist output folders (*.json with a "shot_list" key), if given
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

NOTE_PAT = re.compile(r"(notes|status|queue)", re.I)
OPEN_PAT = re.compile(r"\b(open|todo|blocked|awaiting jason|needs jason|in progress)\b", re.I)


def _month() -> str:
    return dt.date.today().strftime("%Y-%m")


def collect_notes(roots: list) -> list[dict]:
    out = []
    for root in roots:
        root = Path(root)
        if not root.is_dir():
            continue
        for p in sorted(root.rglob("*")):
            if p.is_file() and NOTE_PAT.search(p.name) and p.suffix.lower() in (".md", ".txt"):
                try:
                    text = p.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                first = next((l.strip("# ").strip() for l in text.splitlines() if l.strip()), "")
                opens = [l.strip() for l in text.splitlines() if OPEN_PAT.search(l)][:5]
                out.append({"file": str(p), "title": first[:120], "modified": p.stat().st_mtime,
                            "open_items": opens})
    out.sort(key=lambda r: r["modified"], reverse=True)
    return out


def _finite_number(v):
    """Return float(v) only for real, finite numbers; None otherwise.

    Guards OverflowError (e.g. int 10**400), NaN/Inf, bool, and non-numeric types,
    so one oversized field can never abort collection or erase valid records."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    import math
    try:
        f = float(v)
    except (OverflowError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _safe_total(pairs):
    """Sum (value) entries; return (total_or_None, overflowed). None marks an
    unrepresentable aggregate - never emit inf/nan into JSON."""
    import math
    total = 0.0
    for v in pairs:
        total += v
        if not math.isfinite(total):
            return None, True
    return total, False


def collect_usage(usage_log) -> dict:
    import math
    log = Path(usage_log)
    month = _month()
    by_prog: dict[str, dict] = {}
    calls = 0
    actuals, ests, caps = [], [], []
    unknown_actual_count = 0    # rows with reserve/cap info but no valid actual
    legacy_unreconciled = 0     # rows with no usable amount fields at all
    if log.exists():
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line, parse_constant=lambda c: c)  # keep NaN/Infinity as strings
            except json.JSONDecodeError:
                continue  # malformed row: skip, never abort collection
            if not isinstance(row, dict):
                continue
            if not str(row.get("time", "")).startswith(month):
                continue
            p = row.get("program", "?")
            if not isinstance(p, str):
                p = str(p)
            b = by_prog.setdefault(p, {"calls": 0, "usd": 0.0, "_vals": []})
            b["calls"] += 1
            actual = _finite_number(row.get("cost_usd"))
            cap = _finite_number(row.get("cap_charge_usd"))
            est = _finite_number(row.get("estimated_cost_usd"))
            if actual is not None:
                actuals.append(actual)
                b["_vals"].append(actual)  # known actual, zero preserved
            elif cap is not None or est is not None:
                unknown_actual_count += 1  # priced unknown: counted via reserve/cap, not as actual
            else:
                legacy_unreconciled += 1
            if est is not None:
                ests.append(est)
            if cap is not None:
                caps.append(cap)
            calls += 1
    known_actual, known_overflow = _safe_total(actuals)
    est_total, est_overflow = _safe_total(ests)
    cap_total, cap_overflow = _safe_total(caps)
    by_prog_out = {}
    for p, b in sorted(by_prog.items()):
        vals = [v for v in (b.pop("_vals", []))]
        t, ovf = _safe_total(vals)
        b["usd"] = None if ovf else round(t, 6)
        if ovf:
            b["usd_unrepresentable"] = True
        by_prog_out[p] = b
    return {"month": month, "calls": calls,
            "total_usd": known_actual if known_actual is not None else None,
            "known_actual_usd": known_actual,
            "known_actual_overflow": known_overflow,
            "unknown_actual_count": unknown_actual_count,
            "estimated_reserve_usd": est_total,
            "estimated_reserve_overflow": est_overflow,
            "cap_charge_usd": cap_total,
            "cap_charge_overflow": cap_overflow,
            "legacy_unreconciled_count": legacy_unreconciled,
            "by_program": by_prog_out}


def collect_rcc(db_path) -> dict:
    import sqlite3
    p = Path(db_path)
    if not p.exists():
        return {"available": False}
    db = sqlite3.connect(str(p))
    db.row_factory = sqlite3.Row
    try:
        recs = [dict(r) for r in db.execute(
            "SELECT id, filename, status, duration, created FROM recordings ORDER BY created DESC LIMIT 20")]
        stats = dict(db.execute(
            "SELECT COUNT(*) c, COALESCE(SUM(duration),0) d FROM recordings").fetchone())
        by_status = {r["status"]: r["c"] for r in db.execute(
            "SELECT status, COUNT(*) c FROM recordings GROUP BY status")}
        return {"available": True, "recordings": stats["c"],
                "total_minutes": round(stats["d"] / 60, 1),
                "by_status": by_status, "recent": recs}
    finally:
        db.close()


def collect_shotlists(roots: list) -> list[dict]:
    out = []
    for root in roots:
        root = Path(root)
        if not root.is_dir():
            continue
        for p in sorted(root.rglob("* - Shot List.json")):
            try:
                data = json.loads(p.read_text(encoding="utf-8-sig"))
            except (OSError, json.JSONDecodeError):
                continue
            sl = data.get("shot_list", data)
            shots = sum(len(s.get("shots", [])) for s in sl.get("sections", []))
            out.append({"file": str(p), "song": sl.get("song_title") or p.parent.name,
                        "shots": shots, "modified": p.stat().st_mtime})
    out.sort(key=lambda r: r["modified"], reverse=True)
    return out


def build_board(roots, usage_log=None, rcc_db=None) -> dict:
    return {
        "generated": dt.datetime.now().isoformat(timespec="seconds"),
        "notes": collect_notes(roots),
        "usage": collect_usage(usage_log) if usage_log else None,
        "recordings": collect_rcc(rcc_db) if rcc_db else None,
        "shotlists": collect_shotlists(roots),
    }
