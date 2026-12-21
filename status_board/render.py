"""Render the board dict as static HTML. No JS, no network, safe to open anywhere."""
from __future__ import annotations

import html


def _esc(s) -> str:
    return html.escape(str(s))


def to_html(board: dict) -> str:
    e = _esc
    parts = [
        "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>",
        "<title>System Status Board</title>",
        "<style>body{font:15px/1.45 system-ui;max-width:900px;margin:1em auto;padding:0 .6em}"
        "h2{border-bottom:1px solid #ccc} .card{border:1px solid #ddd;border-radius:8px;padding:.4em .7em;margin:.35em 0}"
        ".open{color:#a40} table{border-collapse:collapse} td,th{padding:.15em .6em;border-bottom:1px solid #eee;text-align:left}</style>",
        f"<h1>System Status Board</h1><p>Generated {e(board['generated'])} — read-only, rebuilt from notes and tool outputs. Never hand-edit.</p>",
    ]
    parts.append("<h2>Notes &amp; process state</h2>")
    if board["notes"]:
        for n in board["notes"][:40]:
            parts.append(f"<div class=card><b>{e(n['title'])}</b><br><small>{e(n['file'])}</small>")
            for o in n["open_items"]:
                parts.append(f"<div class=open>• {e(o)}</div>")
            parts.append("</div>")
    else:
        parts.append("<p>No notes files found under the given roots.</p>")
    u = board.get("usage")
    if u:
        parts.append(f"<h2>Agent API spend {e(u['month'])}</h2>")
        ka = u.get('known_actual_usd', u.get('total_usd'))
        ka_s = f"${ka:.2f}" if isinstance(ka, (int, float)) else "UNREPRESENTABLE (aggregate overflow)"
        cap = u.get('cap_charge_usd'); est = u.get('estimated_reserve_usd')
        cap_s = f"${cap:.2f}" if isinstance(cap, (int, float)) else "UNREPRESENTABLE (aggregate overflow)"
        est_s = f"${est:.2f}" if isinstance(est, (int, float)) else "UNREPRESENTABLE (aggregate overflow)"
        parts.append(f"<p>{u['calls']} calls · known actual spend {ka_s}</p>")
        parts.append(f"<p class=muted>cap charge (reserve-or-actual, used for cap accounting): {cap_s} · "
                     f"estimated reserve: {est_s} · "
                     f"unknown-actual rows (no valid cost_usd): {u.get('unknown_actual_count', 0)} · "
                     f"legacy unreconciled rows: {u.get('legacy_unreconciled_count', 0)}</p>")
        if u["by_program"]:
            parts.append("<table><tr><th>program</th><th>calls</th><th>usd</th></tr>")
            for p, b in u["by_program"].items():
                usd = b['usd']
                usd_s = f"${usd:.2f}" if isinstance(usd, (int, float)) else "unrepresentable"
                parts.append(f"<tr><td>{e(p)}</td><td>{b['calls']}</td><td>{usd_s}</td></tr>")
            parts.append("</table>")
    r = board.get("recordings")
    if r and r.get("available"):
        parts.append(f"<h2>Recordings (RCC)</h2><p>{r['recordings']} recordings, {r['total_minutes']} min — {e(r['by_status'])}</p>")
        for rec in r["recent"][:10]:
            dur = f" · {rec['duration']:.0f}s" if rec.get("duration") else ""
            parts.append(f"<div class=card><b>{e(rec['filename'])}</b> — {e(rec['status'])}{e(dur)}</div>")
    sl = board.get("shotlists") or []
    if sl:
        parts.append("<h2>Shot lists</h2>")
        for s in sl[:20]:
            parts.append(f"<div class=card><b>{e(s['song'])}</b> — {s['shots']} shots<br><small>{e(s['file'])}</small></div>")
    parts.append("</body></html>")
    return "\n".join(parts)
