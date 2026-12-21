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


def collect_usage(usage_log) -> dict:
    log = Path(usage_log)
    month = _month()
    by_prog: dict[str, dict] = {}
    total = 0.0
    calls = 0
    if log.exists():
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not str(row.get("time", "")).startswith(month):
                continue
            p = row.get("program", "?")
            b = by_prog.setdefault(p, {"calls": 0, "usd": 0.0})
            b["calls"] += 1
            cap_charge = row.get("cap_charge_usd")
            if cap_charge is not None:
                c = float(cap_charge)
            else:
                c = float(row.get("cost_usd", 0) or 0)
            b["usd"] = round(b["usd"] + c, 6)
            total += c
            calls += 1
    return {"month": month, "calls": calls, "total_usd": round(total, 6),
            "by_program": dict(sorted(by_prog.items()))}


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
