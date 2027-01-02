"""Render the board dict as static HTML. No JS, no network, safe to open anywhere."""
from __future__ import annotations

import html
import math
from pathlib import PureWindowsPath  # reads both kinds of slash


def _esc(s) -> str:
    return html.escape(str(s))


def _money(value, overflow=True) -> str:
    if value is None:
        return "UNREPRESENTABLE (aggregate overflow)" if overflow else "DO NOT KNOW (part of the record can't be read)"
    return f"${float(value):.10g}"


def _duration(value) -> str:
    """SQLite columns take any type, so a duration may arrive as text or bytes.
    Only a real, finite number of seconds is shown; anything else is marked, never
    allowed to stop the board."""
    if value is None or value == "":
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return f" · {value:.0f}s" if value else ""
    return " · duration unreadable"


def to_html(board: dict) -> str:
    e = _esc
    parts = [
        "<!doctype html><html lang=\"en\"><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>",
        "<title>System Status Board</title></head><body>",
        "<style>body{font:15px/1.45 system-ui;max-width:900px;margin:1em auto;padding:0 .6em;overflow-wrap:anywhere}"
        "h2{border-bottom:1px solid #ccc} .card{border:1px solid #ddd;border-radius:8px;padding:.4em .7em;margin:.35em 0}"
        ".open{color:#a40} table{border-collapse:collapse;overflow-wrap:normal} td,th{padding:.15em .6em;border-bottom:1px solid #eee;text-align:left}</style>",
        f"<h1>System Status Board</h1><p>Generated {e(board['generated'])} — read-only, rebuilt from notes and tool outputs. Never hand-edit.</p>",
    ]
    if board.get("sources"):
        parts.append("<h2>Folders read</h2><div style='overflow-x:auto'><table><tr><th>for</th><th>folder</th><th>state</th><th>read at</th></tr>")
        for s in board["sources"]:
            shown = f"<b class=open>{e(s['state'])}</b>" if s["state"].startswith("DO NOT KNOW") else e(s["state"])
            parts.append(f"<tr><td>{'shot lists' if s['kind'] == 'shotlists' else e(s['kind'])}</td><td>{e(s['folder'])}</td>"
                         f"<td>{shown}</td><td>{e(s['checked_at'])}</td></tr>")
        parts.append("</table></div>")
    def also(n):
        return "<br>Also in: " + e(", ".join("/".join(PureWindowsPath(c).parts[-3:-1]) for c in n["copies"])) if n.get("copies") else ""

    parts.append("<h2>Notes &amp; process state</h2>")
    if board["notes"]:
        for n in board["notes"][:40]:
            parts.append(f"<div class=card><b>{e(n['title'])}</b><br><small>{e(n['file'])}{also(n)}</small>")
            for o in n["open_items"]:
                parts.append(f"<div class=open>• {e(o)}</div>")
            extra = n.get("open_items_total", len(n["open_items"])) - len(n["open_items"])
            if n.get("private") and extra:
                parts.append(f"<div class=open>• {extra} open item(s), not shown</div>")
            elif extra > 0:
                parts.append(f"<div class=open>• …and {extra} more open item(s)</div>")
            parts.append("</div>")
    else:
        parts.append("<p>No notes files found under the given roots.</p>")
    if len(board["notes"]) > 40:
        parts.append(f"<p>…and {len(board['notes']) - 40} more notes files.</p>")
        older = [n for n in board["notes"][40:] if n.get("open_items_total") or n.get("empty")]
        if older:  # an old note may hold the one thing that stops everything
            parts.append(f"<details><summary><b>Older notes with open work ({len(older)})</b></summary>")
            for n in older:
                first = f" — <span class=open>{e(n['open_items'][0])}</span>" if n["open_items"] else ""
                count = f" ({n['open_items_total']} open)" if n.get("open_items_total") else ""
                parts.append(f"<div><b>{e(n['title'])}</b>{count}{first}<br><small>{e(n['file'])}{also(n)}</small></div>")
            parts.append("</details>")
    u = board.get("usage")
    if u:
        parts.append(f"<h2>Agent API spend {e(u['month'])}</h2>")
        not_read = u.get("usage_log_missing") or u.get("usage_log_read_error")

        def logged(key):  # what comes from the spending log is not known when the log was not read
            return "DO NOT KNOW" if not_read else _money(u[key])
        # Lead with the exact counted figure; show components. Never show item/song names.
        counted = ("DO NOT KNOW (the spending record was not found)" if u.get("usage_log_missing")  # never a bold $0
                   else _money(u.get("counted_month_usd"), u.get("counted_overflow")))
        parts.append(f"<p><b>Counted this month: {e(counted)}</b> "
                     f"= logged calls {e(logged('cap_charge_usd'))} + reserves {e(_money(u.get('reserved_usd'), u.get('reserved_overflow')))} "
                     f"({u.get('reserved_entries', 0)} entries, status {e(u.get('reservations_status', 'none'))}); "
                     f"overall status <b>{e(u['status'])}</b>. {e(u['scope'])}.</p>")
        parts.append(f"<p>{u['calls']} accounted calls; numeric cap-charge subset <b>{e(logged('cap_charge_usd'))}</b>; "
                     f"live outstanding reserves: <b>{e(_money(u.get('reserved_usd', 0), u.get('reserved_overflow')))}</b> over {u.get('reserved_entries', 0)} entries "
                     f"(unknown {u.get('reserved_unknown_entries', 0)}, left over &gt;30min {u.get('reserved_left_over_entries', 0)}); "
                     f"status <b>{e(u['status'])}</b>.</p>")
        parts.append(f"<p>Reported actual: {e(logged('actual_usd'))} ({e(u['actual_spend_status'])}); "
                     f"estimated basis (not additive): {e(logged('estimated_usd'))}. "
                     f"Unknown cap/actual entries: {u['unknown_cap_entries']}/{u['unknown_actual_entries']}; "
                     f"missing estimates: {u['missing_estimate_entries']}; prior unresolved: "
                     f"{u['prior_unresolved_entries']} ({e(logged('prior_unresolved_cap_charge_usd'))} numeric reserve).</p>")
        if (u["unknown_cap_entries"] or u["unknown_actual_entries"]
                or u["prior_unknown_cap_entries"] or u["prior_unknown_actual_entries"]):
            parts.append("<p><b>DO NOT KNOW:</b> unknown costs are not zero and are not included as zero in the numeric subsets.</p>")
        if any(u.get(k) for k in ("cap_charge_overflow", "actual_usd_overflow",
                                   "estimated_usd_overflow", "prior_unresolved_cap_charge_overflow")):
            parts.append("<p><b>UNREPRESENTABLE:</b> an aggregate overflowed float range; affected totals are null and flagged, not numeric.</p>")
        if u["by_program"]:
            parts.append("<div style='overflow-x:auto'><table><tr><th>program</th><th>calls</th><th>cap subset</th><th>reported actual</th><th>estimated</th><th>status</th></tr>")
            for p, b in u["by_program"].items():
                parts.append(f"<tr><td>{e(p)}</td><td>{b['calls']}</td><td>{e(_money(b['cap_charge_usd']))}</td>"
                             f"<td>{e(_money(b['actual_usd']))}</td><td>{e(_money(b['estimated_usd']))}</td>"
                             f"<td>{e(b['status'])}</td></tr>")
            parts.append("</table></div>")
    r = board.get("recordings")
    if r and not r.get("available"):
        why = "not found" if r.get("missing") else ("unreadable: " + e(r.get("error", "?")))
        parts.append(f"<h2>Recordings (RCC)</h2><p><b>DO NOT KNOW:</b> database {why} "
                     f"({e(r.get('path', ''))}).</p>")
    if r and r.get("available"):
        parts.append(f"<h2>Recordings (RCC)</h2><p>{r['recordings']} recordings, {r['total_minutes']} min — {e(r['by_status'])}</p>")
        for rec in r["recent"][:10]:
            dur = _duration(rec.get("duration"))
            parts.append(f"<div class=card><b>{e(rec['filename'])}</b> — {e(rec['status'])}{e(dur)}</div>")
    sl = board.get("shotlists") or []
    if sl:
        parts.append("<h2>Shot lists</h2>")
        for s in sl[:20]:
            if s.get("error"):
                parts.append(f"<div class=card><b>{e(s['song'])}</b> — <b>{e(s['error'])}</b><br><small>{e(s['file'])}</small></div>")
            else:
                part = (f" (incomplete)<br><span class=open>DO NOT KNOW: could not be counted: {e(', '.join(s['damaged_sections']))}</span>"
                        if s.get("incomplete") else "")
                parts.append(f"<div class=card><b>{e(s['song'])}</b> — {s['shots']} shots{part}<br><small>{e(s['file'])}</small></div>")
    parts.append("</body></html>")
    return "\n".join(parts)
