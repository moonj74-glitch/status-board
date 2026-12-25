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


def new_file(name) -> Path:
    """A place for the report, settled before the work starts so a wrong name costs nothing."""
    out = t.approved(name, exists=False)
    if out.exists():
        raise FileExistsError(17, "already there", str(out))
    if not out.parent.is_dir():
        raise FileNotFoundError(2, "no such folder", str(out.parent))
    return out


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
    out = new_file(a.out) if a.out else None
    board = build_board(roots, usage_log=a.usage, rcc_db=a.rcc)
    if a.json:
        print(json.dumps(board, indent=2, default=str))
    if out is not None:
        out.write_text(to_html(board), encoding="utf-8")
        # Keep stdout pure JSON when --json is set; the Wrote line goes to stderr.
        print(f"Wrote {out} ({len(board['notes'])} notes files, "
              f"{len(board.get('shotlists') or [])} shot lists)", file=sys.stderr if a.json else sys.stdout)
    if not a.json and not a.out:
        print(json.dumps(board, indent=2, default=str))
    return 0


def why(exc) -> str:
    """The reason a run could not go on, in one plain line."""
    if isinstance(exc, FileNotFoundError):
        return f"cannot find {exc.filename or exc}. Check the name and that its folder exists."
    if isinstance(exc, FileExistsError):
        return f"{exc.filename or exc} is already there. Nothing was written over it; choose a new name."
    if isinstance(exc, PermissionError):
        return f"Windows will not let this program open {exc.filename or exc}. It may be open in another program."
    if isinstance(exc, UnicodeDecodeError):
        return "a file it was given is not plain text (UTF-8)."
    if isinstance(exc, json.JSONDecodeError):
        return f"a file it was given is empty or is not a finished list (JSON): {exc}"
    return str(exc) or type(exc).__name__


def run(argv=None) -> int:
    """What people start: a wrong folder, name or file ends in one plain sentence, not a wall of code."""
    try:
        return main(argv)
    except (ValueError, OSError) as exc:
        print(f"status-board stopped: {why(exc)}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(run())
