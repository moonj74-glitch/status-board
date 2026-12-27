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
import stat
from pathlib import Path

from .usage import collect_usage as _collect_usage

NOTE_PAT = re.compile(r"(notes|status|queue)", re.I)
OPEN_PAT = re.compile(r"\b(open|todo|blocked|awaiting jason|needs jason|in progress)\b", re.I)
# A keyword right after a negation ("not open", "no longer blocked", "nothing here is open") is not an open item.
# It covers a list that ends in "or" ("no open or blocked items"), but not "and": "not blocked and in progress" is open.
_KEYWORD = r"(open|todo|blocked|awaiting jason|needs jason|in progress)\b"
NEG_OPEN_PAT = re.compile(r"\b(not|no|never|nothing)\s+((yet|longer|currently|now|really|here|items?|tasks?|work|issues?|is|are|was|left|more|other|further|any|still)\s+)*"
                          + _KEYWORD + r"((\s*,\s*" + _KEYWORD + r")*\s*(,\s*)?((or|nor)\s+|/\s*)" + _KEYWORD + ")*", re.I)
# A whole line that says a status is empty ("OPEN: nothing here.", "- TODO - nil") is not an open item. Real work
# anywhere on the line ("OPEN: fix parser; blocked: none") keeps it. Rule and test by Vibe Code, 2026-12-27.
EMPTY_OPEN_PAT = re.compile(r"^\s*(?:[-+]|\d+[.)])?\s*" + _KEYWORD + r"\s*[:\-–—]?\s*(nothing|none|nil)(\s+here)?\s*\.?\s*$", re.I)


def _read_text(p: Path) -> str:
    """BOM-aware read: UTF-16 LE/BE and UTF-8 BOM are decoded properly; anything
    else is read as UTF-8 with replacement so one odd file never aborts the board."""
    raw = p.read_bytes()
    if raw.startswith(b"\xff\xfe\x00\x00") or raw.startswith(b"\x00\x00\xfe\xff"):
        return raw.decode("utf-32-le" if raw.startswith(b"\xff\xfe\x00\x00") else "utf-32-be", errors="replace")
    if raw.startswith(b"\xff\xfe"):
        return raw.decode("utf-16", errors="replace")  # codec consumes the BOM
    if raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig", errors="replace")
    return raw.decode("utf-8", errors="replace")


def _month() -> str:
    return dt.date.today().strftime("%Y-%m")


def collect_notes(roots: list) -> list[dict]:
    out = []
    for root in roots:
        root = Path(root)
        if not root.is_dir():
            continue
        for p in sorted(root.rglob("*")):
            if NOTE_PAT.search(p.name) and p.suffix.lower() in (".md", ".txt"):
                try:
                    if not stat.S_ISREG(p.stat().st_mode):
                        continue
                    text = _read_text(p)
                    modified = p.stat().st_mtime
                except OSError as e:  # locked or refused: what it holds is not known, which is not the same as nothing
                    out.append({"file": str(p), "title": f"DO NOT KNOW: this notes file could not be read ({e.strerror or e})",
                                "modified": 0, "unreadable": True, "open_items": [], "open_items_total": 0})
                    continue
                if not text:
                    continue
                lines = text.splitlines()
                first = next((l.strip("# ").strip() for l in lines if l.strip()), "")
                title = first[:120] + ("…" if len(first) > 120 else "")
                plain = [(l.strip(), re.sub(r"[*_`]+", "", l)) for l in lines]
                opens_all = [l for l, p in plain if OPEN_PAT.search(NEG_OPEN_PAT.sub(" ", p)) and not EMPTY_OPEN_PAT.search(p)]
                out.append({"file": str(p), "title": title, "modified": modified,
                            "open_items": opens_all[:5], "open_items_total": len(opens_all)})
    out.sort(key=lambda r: (r.get("unreadable", False), r["modified"]), reverse=True)  # the board shows only the first 40
    return out


def collect_usage(usage_log) -> dict:
    return _collect_usage(usage_log, _month())


def collect_rcc(db_path) -> dict:
    import sqlite3
    p = Path(db_path)
    if not p.exists():
        return {"available": False, "missing": True, "path": str(p)}
    try:
        db = sqlite3.connect(p.resolve().as_uri() + "?mode=ro", uri=True)  # the board only reads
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
    except sqlite3.Error as e:
        # A bad/unreadable database must never abort the whole board.
        return {"available": False, "missing": False, "error": str(e), "path": str(p)}


def collect_shotlists(roots: list) -> list[dict]:
    out = []
    for root in roots:
        root = Path(root)
        if not root.is_dir():
            continue
        for p in sorted(root.rglob("* - Shot List*.json")):
            if not re.search(r" - Shot List( v\d+)?\.json$", p.name, re.I):
                continue  # Shot List Maker names a later one "- Shot List v2.json"
            try:
                data = json.loads(_read_text(p))
                if not isinstance(data, dict):
                    raise ValueError("not an object")
                sl = data.get("shot_list", data)
                if not isinstance(sl, dict):
                    raise ValueError("shot_list is not an object")
                sections = sl.get("sections", [])
                if not isinstance(sections, list):
                    raise ValueError("sections is not a list")
                shots = sum(len(s.get("shots", [])) for s in sections
                            if isinstance(s, dict) and isinstance(s.get("shots", []), list))
                out.append({"file": str(p), "song": str(sl.get("song_title") or p.parent.name),
                            "shots": shots, "modified": p.stat().st_mtime})
            except RecursionError:
                # Nested thousands deep: the JSON parser gives up with RecursionError, not ValueError.
                out.append({"file": str(p), "song": p.parent.name, "shots": 0,
                            "error": "unreadable shot list: nested too deeply to read",
                            "modified": p.stat().st_mtime if p.exists() else 0})
            except (OSError, ValueError, json.JSONDecodeError) as e:
                # A malformed shot list is recorded, never aborts the board.
                out.append({"file": str(p), "song": p.parent.name, "shots": 0,
                            "error": f"unreadable shot list: {e}",
                            "modified": p.stat().st_mtime if p.exists() else 0})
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
