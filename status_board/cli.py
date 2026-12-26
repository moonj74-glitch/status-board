"""Status Board CLI.

    py -m status_board build --roots C:\\...\\AI-Drive-mirror --out board.html [--json] [--usage usage.jsonl] [--rcc recordings.db]

Read-only: scans notes files and tool outputs under --roots, writes one static
board.html (and/or JSON). Never edits the sources.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SIBLING = Path(__file__).resolve().parents[2] / "local-tape-transcriber"
if str(_SIBLING) not in sys.path:
    sys.path.insert(0, str(_SIBLING))

try:
    import transcriber as t  # approved-path rules
except ImportError:
    # Fail closed with an actionable message. The approved-path guard is never
    # bypassed, and nothing is installed or vendored automatically.
    sys.stderr.write(
        "status-board: missing dependency 'transcriber' (the verified "
        "local-tape-transcriber package). Expected at: "
        f"{_SIBLING}\n"
        "Fix: check out or restore the local-tape-transcriber sibling folder next to "
        "this repository (same parent folder), or put its location on PYTHONPATH. "
        "status-board will not install, download or vendor it for you.\n")
    raise SystemExit(2)

from . import __version__
from .collect import build_board
from .render import to_html


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="status-board", description=__doc__)
    p.add_argument("--version", action="version", version=f"status-board {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--roots", nargs="+", required=True, help="folders to scan for notes/outputs")
    b.add_argument("--out", help="write the HTML board here (new path)")
    b.add_argument("--json", action="store_true", help="print the board JSON to stdout")
    b.add_argument("--usage", help="shared usage.jsonl for API spend")
    b.add_argument("--rcc", help="recording-command-center SQLite db")
    a = p.parse_args(argv)

    roots = [t.approved(r, exists=True, folder=True) for r in a.roots]
    out = t.approved(a.out, exists=False) if a.out else None  # before the work, so a taken name is told at once
    board = build_board(roots, usage_log=a.usage, rcc_db=a.rcc)
    if a.json:
        print(json.dumps(board, indent=2, default=str))
    if out:
        page = to_html(board).encode("utf-8", "replace")  # first, so nothing can go wrong with the file half made
        with out.open("xb") as f:  # "x": never over a file made meanwhile
            f.write(page)
        # Keep stdout pure JSON when --json is set; the Wrote line goes to stderr.
        print(f"Wrote {out} ({len(board['notes'])} notes files, "
              f"{len(board.get('shotlists') or [])} shot lists)", file=sys.stderr if a.json else sys.stdout)
    if not a.json and not a.out:
        print(json.dumps(board, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
