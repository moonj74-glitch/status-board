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
import os
import re
import stat
from pathlib import Path

from .usage import collect_usage as _collect_usage

NOTE_PAT = re.compile(r"(notes|status|queue)", re.I)
# "Open" is a status ("OPEN:", "- open -", "still open", "open items"), not the instruction "Open the folder".
OPEN_PAT = re.compile(r"\b(todo|blocked|awaiting jason|needs jason|in progress)\b"
                      r"|\bopen(\s*:|\s+[-–—]|\s+(items?|tasks?|issues?|questions?|jobs?|work)\b)|[\[(]open[\])]"
                      r"|\b(still|is|are|was|were|remains?|left|stays?|status|state)\s*[:\-–—]?\s*open\b"
                      r"|^\s*(?:[-+]|\d+[.)])?\s*open\s*\.?\s*$|\s[-–—]\s+open\s+\d"
                      r"|\bopen\s+(?:points?\b|for\s)|^\s*(?:[-+]|\d+[.)])?\s*open\s*\.\s|^[\s>]*(?:[-+]|\d+[.)])?\s*\[ ?\]\s*\S"
                      r"|(?-i:\bOPEN\b(?!\s+(?:THE|A|AN|IT|THIS|THAT|YOUR)\b))", re.I)
DONE_PAT = re.compile(r"^[\s>]*(?:[-+]|\d+[.)])?\s*(?:\[[x✓✔]\]|~~.*~~\s*$)", re.I)  # a ticked box
UNREAD = "DO NOT KNOW: this folder could not be read"
OUTSIDE = "DO NOT KNOW: a link to a place outside the folder, not read"
# A keyword right after a negation ("not open", "no longer blocked", "nothing here is open") is not an open item.
# It covers a list that ends in "or" ("no open or blocked items"), but not "and": "not blocked and in progress" is open.
_KEYWORD = r"(open|todo|blocked|awaiting jason|needs jason|in progress)\b"
NEG_OPEN_PAT = re.compile(r"\b(not|no|never|nothing)\s+((yet|longer|currently|now|really|here|items?|tasks?|work|issues?|is|are|was|left|more|other|further|any|still)\s+)*"
                          + _KEYWORD + r"((\s*,\s*" + _KEYWORD + r")*\s*(,\s*)?((or|nor)\s+|/\s*)" + _KEYWORD + ")*", re.I)
# A whole line that says a status is empty ("OPEN: nothing here.", "- TODO - nil") is not an open item. Real work
# anywhere on the line ("OPEN: fix parser; blocked: none") keeps it. Rule and test by Vibe Code, 2026-12-27.
EMPTY_OPEN_PAT = re.compile(r"^\s*(?:[-+]|\d+[.)])?\s*" + _KEYWORD + r"\s*[:\-–—]?\s*(nothing|none|nil)(\s+here)?\s*\.?\s*$", re.I)


# A note that says it is private, or whose name or folder says it holds private writing, is named on the board and never quoted.
PRIVATE_NAME = re.compile(r"(?<![a-z])(private|confidential|manuscripts?(?! review)|memoirs?|chapters?|lyrics|diary|diaries|journals?|transcripts?"
                          r"|medical|health(?! page))(?![a-z])", re.I)
PRIVATE_TITLE = "Private: its words are not shown here"
PRIVATE_LINE = re.compile(r"^\W*(private|confidential|manuscript|memoir|do not (share|show|quote|copy))\b"
                          r"|\b(private|confidential)\s*[:\-–—]?\s*(do not|not for|manuscript|memoir|notes?)\b", re.I)
# What a Markdown page does not show its reader, this page does not show either.
HIDDEN = re.compile(r"<!--.*?(?:-->|\Z)|^[ ]{0,3}\[(?://|comment)\]:[^\n]*", re.S | re.M | re.I)
# "previously blocked", "was blocked, now complete": a state that has passed is not open work.
_ENDED = r"(?:complete[d]?|done|closed|resolved|fixed|finished|solved|unblocked|installed|merged|published|delivered)\b"
PAST_PAT = re.compile(r"\b(?:previously|formerly)\s+" + _KEYWORD + r"|\b(?:was|were|had been)\s+" + _KEYWORD
                      + r"(?=[^.;:]{0,40}?\b(?:now|since|is|are)\s+" + _ENDED + ")", re.I)
# After a ticked box, only a plainly named state opens the line again: "[x] Page made. BLOCKED: waiting for the key".
SPLIT_PAT = re.compile(r"[.;,|(]\s*|\s+[-–—]+\s+|\s+(?=but\b)", re.I)
AGAIN_PAT = re.compile(r"^(?:(?:but|still|now|yet|and)\s+)*(?:" + _KEYWORD + r"\s*(?:[:\-–—]|$)|(?-i:OPEN|TODO|BLOCKED)\b"
                       r"|blocked\s+(?:by|on|until)\b|(?:awaiting|needs)\s+jason\b)", re.I)
# "## Open items" with the work in the list under it.
HEADING_PAT = re.compile(r"^\s*#*\s*(?:still\s+)?" + _KEYWORD + r"(?:\s+(?:items?|tasks?|issues?|questions?|jobs?|work|points?))?\s*:?\s*#*\s*$", re.I)
ITEM_PAT = re.compile(r"^(\s*)(?:[-+•]|\d+[.)])\s+(?:\[ ?\]\s*)?(\S.*)$")
NOTHING_PAT = re.compile(r"^(nothing|none|nil|n/a)\b(\s+(here|open|left|now))*\s*\.?\s*$", re.I)


def _open_line(plain: str) -> bool:
    """Is this line, without its marks, open work?"""
    line = re.sub(r"~~.*?~~", " ", plain)  # struck through: done, whatever is written after it
    if DONE_PAT.search(line):
        return any(AGAIN_PAT.search(part) and _open_line(part) for part in SPLIT_PAT.split(line)[1:])
    line = NEG_OPEN_PAT.sub(" ", PAST_PAT.sub(" ", line))
    return bool(OPEN_PAT.search(line)) and not EMPTY_OPEN_PAT.search(line)


def _bare(line: str) -> str:
    """The task itself, without box, number, state or marks, so that one task is known again in a later note."""
    line = re.sub(r"[*_`~]+", "", line)
    line = re.sub(r"^[\s>]*(?:[-+•]|\d+[.)])?\s*(?:\[[ x✓✔]?\])?\s*(?:(?:done|" + _KEYWORD + r")\s*[:\-–—]\s*)*", "", line, flags=re.I)
    return re.sub(r"[\W_]+", " ", line.casefold()).strip()


def _open_and_done(text: str) -> tuple[list[str], set[str]]:
    # Long runs of blanks say nothing, and the rules below would take minutes over them.
    lines = [(raw.strip(), re.sub(r"[*_`]+", "", re.sub(r"^(\s*)\*\s+", r"\1- ", re.sub(r"\s{9,}", " " * 8, raw))))
             for raw in text.splitlines()]
    found, done, heading, used = [], set(), None, False
    for shown, plain in lines:
        if heading is not None:  # inside the list under "Open items"
            item = ITEM_PAT.match(re.sub(r"~~.*?~~", "", plain))
            if item or (used and re.match(r"^\s{2,}\S", plain)):
                used = True
                if item and not DONE_PAT.search(plain) and not NOTHING_PAT.match(item[2]) and re.search(r"\w", item[2]) \
                        and not (PAST_PAT.search(plain) and not _open_line(plain)):
                    found.append(shown)
                elif item and DONE_PAT.search(plain):
                    done.add(_bare(plain))
                    if _open_line(plain):
                        found.append(shown)
                continue
            if not plain.strip():
                continue
            if not used and not (NOTHING_PAT.match(plain.strip()) or plain.lstrip().startswith("#")):
                found.append(heading)  # no list: the line itself is all there is
            heading = None
        if HEADING_PAT.match(plain) and not re.match(r"^\s*(?:[-+]|\d+[.)])", plain):
            heading, used = shown, False
            continue
        if DONE_PAT.search(plain) or re.match(r"^[\s>]*(?:[-+]|\d+[.)])?\s*(?:~~.*~~|(?-i:DONE)\b)", plain):
            done.add(_bare(plain))
        if _open_line(plain):
            found.append(shown)
    if heading is not None and not used:
        found.append(heading)
    return found, {d for d in done if len(d) > 7 and " " in d}


def _written(name: str, text: str, modified: float) -> float:
    """When the note was written: the date in its name or at its top. Copying or restoring a note changes only the file's own date."""
    for source in (name, "\n".join(text.splitlines()[:6])):
        m = re.search(r"(?<!\d)(20\d\d)[-_.]?(0[1-9]|1[0-2])[-_.]?([0-2]\d|3[01])(?!\d)(?:[ T_]+([01]\d|2[0-3])[:.]?([0-5]\d)(?!\d))?", source)
        if m:
            try:
                day = dt.datetime(int(m[1]), int(m[2]), int(m[3]), int(m[4] or 0), int(m[5] or 0)).timestamp()
            except (ValueError, OverflowError, OSError):
                continue
            # The file's own time tells the hour when it agrees with the day.
            return modified if not m[4] and 0 <= modified - day < 86400 else min(day, modified)
    return modified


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


def _files(root, kind: str, sources: list | None) -> list[Path]:
    """Every file under root. Adds to sources whether the folder was read, was empty or could not be read,
    with one more line for each folder inside it that could not be read."""
    found, refused = [], []
    for folder, _, names in os.walk(root, onerror=lambda e: refused.append(e.filename)):
        found += [Path(folder, n) for n in names]
    if sources is not None:
        now = dt.datetime.now().astimezone().isoformat(timespec="seconds")
        refused = [str(f) for f in refused]
        rows = [] if str(root) in refused else [(str(root), "read" if found or refused else "empty")]
        sources += [{"kind": kind, "folder": f, "state": s, "checked_at": now}
                    for f, s in rows + [(f, UNREAD) for f in refused]]
    return sorted(found)


def _once(roots: list, kind: str, sources: list | None):
    """Every file of all folders, and a file that lies in two of them only once. With it, the folder it was found from."""
    seen = set()
    for root in roots:
        home = os.path.normcase(os.path.realpath(root)).rstrip(os.sep) + os.sep
        for p in _files(root, kind, sources):
            place = os.path.normcase(os.path.realpath(p))
            if not place.startswith(home):  # only the chosen folders are read, whatever a link in them points at
                if sources is not None:
                    sources.append({"kind": kind, "folder": str(p), "state": OUTSIDE,
                                    "checked_at": dt.datetime.now().astimezone().isoformat(timespec="seconds")})
                continue
            if place not in seen:
                seen.add(place)
                yield Path(root), p


def collect_notes(roots: list, sources: list | None = None) -> list[dict]:
    out, done = [], {}
    for root, p in _once(roots, "notes", sources):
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
            private = PRIVATE_NAME.search("/".join((root.name, *p.relative_to(root).parts))) or any(
                PRIVATE_LINE.search(l) for l in text.splitlines()[:6])
            written = _written(p.name, text, modified)
            text = HIDDEN.sub("", text)
            row = {"file": str(p), "modified": modified, "written": written, "open_items": [], "open_items_total": 0}
            if not text.strip():
                out.append({**row, "empty": True, "title": "DO NOT KNOW: this notes file is empty"})
                continue
            opens_all, finished = _open_and_done(text)
            for task in finished:
                done[p.parent, task] = max(written, done.get((p.parent, task), 0))
            if private:
                title = PRIVATE_TITLE
            else:
                first = next((l.strip("# ").strip() for l in text.splitlines() if l.strip()), "")
                title = first[:120] + ("…" if len(first) > 120 else "")
            out.append({**row, "title": title, "private": bool(private), "_open": opens_all, "_text": text})
    words = [row.pop("_text", None) for row in out]
    # A private note stays private in every copy, also where the folder no longer says so.
    hidden = {text.strip() for text, row in zip(words, out) if row.get("private")}
    for text, row in zip(words, out):
        row["_named"] = row.get("private")
        if text is not None and text.strip() in hidden:
            row.update(private=True, title=PRIVATE_TITLE)
    for row in out:
        # The same task, ticked in a later note of the same folder, is done.
        still = [l for l in row.pop("_open", []) if done.get((Path(row["file"]).parent, _bare(l)), -1) <= row["written"]]
        row["open_items_total"] = len(still)
        row["open_items"] = [] if row.get("private") else still[:5]
        row["_still"] = still
    # One note filed in several boxes is one note: shown once, with its other places, unless a copy has other work open.
    notes, first = [], {}
    for text, row in sorted(zip(words, out), key=lambda x: (x[1].get("unreadable", False), x[1].get("written", 0)), reverse=True):
        key = (text, row.pop("_named"), tuple(row.pop("_still")))
        if text is not None and key in first:
            first[key].setdefault("copies", []).append(row["file"])
            continue
        first[key] = row
        notes.append(row)
    return notes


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


def _damaged_sections(sections: list) -> list[str]:
    """The sections whose shots cannot be counted, by number and name."""
    out = []
    for i, s in enumerate(sections, 1):
        if not (isinstance(s, dict) and isinstance(s.get("shots"), list)):
            name = next((s[k] for k in ("section", "name", "title") if s.get(k)), "") if isinstance(s, dict) else ""
            out.append(f"section {i}" + (f" ({name})" if name else ""))
    return out


def collect_shotlists(roots: list, sources: list | None = None) -> list[dict]:
    out = []
    for _root, p in _once(roots, "shotlists", sources):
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
            damaged = _damaged_sections(sections)
            shots = sum(len(s["shots"]) for s in sections if isinstance(s, dict) and isinstance(s.get("shots"), list))
            out.append({"file": str(p), "song": str(sl.get("song_title") or p.parent.name),
                        "shots": shots, "incomplete": bool(damaged), "damaged_sections": damaged,
                        "modified": p.stat().st_mtime})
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
    sources: list[dict] = []
    return {
        "generated": dt.datetime.now().isoformat(timespec="seconds"),
        "notes": collect_notes(roots, sources),
        "usage": collect_usage(usage_log) if usage_log else None,
        "recordings": collect_rcc(rcc_db) if rcc_db else None,
        "shotlists": collect_shotlists(roots, sources),
        "sources": sources,  # filled by the two lines that read folders
    }
