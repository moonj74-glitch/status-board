"""Post-freeze repairs (Vibe, vibe/20261220-statusboard-postfreeze-repairs).
Synthetic fixtures only. Run with pytest or the sandbox harness."""
import json
import sqlite3
from pathlib import Path

from status_board.collect import collect_notes, collect_rcc, collect_shotlists, build_board, _read_text
from status_board.usage import collect_usage
from status_board.render import to_html
from status_board import cli


def _mknote(root, name, text, encoding="utf-8"):
    p = Path(root) / name
    p.write_bytes(text.encode(encoding) if encoding != "utf-16" else text.encode("utf-16"))
    return p


def test_missing_usage_log_is_do_not_know_not_ok_zero(tmp_path):
    r = collect_usage(tmp_path / "no-such-log.jsonl", month="2026-12")
    assert r["usage_log_missing"] is True
    assert r["status"] == "USAGE_LOG_MISSING__DO_NOT_KNOW"
    assert r["status"] != "ok"


def test_known_actual_without_estimate_is_not_reconciliation_required(tmp_path):
    log = tmp_path / "usage.jsonl"
    log.write_text(json.dumps({"time": "2026-12-20T10:00:00", "program": "p1",
                               "cost_usd": 0.30, "intent_id": "x1"}) + "\n")
    r = collect_usage(log, month="2026-12")
    assert r["by_program"]["p1"]["status"] == "ok"
    assert r["status"] == "ok"
    assert r["by_program"]["p1"]["missing_estimate_entries"] == 1  # still counted for display


def test_missing_rcc_db_reported_not_silent(tmp_path):
    r = collect_rcc(tmp_path / "nope.db")
    assert r["available"] is False and r["missing"] is True and r["path"]
    board = build_board([], rcc_db=str(tmp_path / "nope.db"))
    html = to_html(board)
    assert "DO NOT KNOW" in html and "not found" in html


def test_bad_rcc_db_does_not_abort_board(tmp_path):
    bad = tmp_path / "bad.db"
    bad.write_bytes(b"this is not sqlite at all")
    r = collect_rcc(bad)
    assert r["available"] is False and not r["missing"] and r["error"]
    board = build_board([], rcc_db=str(bad))
    assert "unreadable" in to_html(board)


def test_malformed_shotlist_recorded_not_abort(tmp_path):
    root = tmp_path / "home"
    (root / "songA").mkdir(parents=True)
    (root / "songA" / "songA - Shot List.json").write_text('["not", "an", "object"]')
    (root / "songB").mkdir()
    (root / "songB" / "songB - Shot List.json").write_text(
        json.dumps({"shot_list": {"song_title": "Song B", "sections": [{"shots": [1, 2, 3]}]}}))
    sl = collect_shotlists([root])
    by_file = {s["file"]: s for s in sl}
    bad = [s for s in sl if "songA" in s["file"]][0]
    assert bad.get("error") and bad["shots"] == 0
    good = [s for s in sl if "songB" in s["file"]][0]
    assert good["shots"] == 3 and "error" not in good
    board = build_board([root])  # must not raise
    assert "unreadable shot list" in to_html(board)


def test_json_plus_out_keeps_stdout_pure_json(tmp_path, capsys=None):
    import io, contextlib
    root = tmp_path / "home"; root.mkdir()
    out = tmp_path / "board.html"
    buf_o, buf_e = io.StringIO(), io.StringIO()
    import sys
    old_o, old_e = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = buf_o, buf_e
    try:
        rc = cli.main(["build", "--roots", str(root), "--out", str(out), "--json"])
    finally:
        sys.stdout, sys.stderr = old_o, old_e
    assert rc == 0
    json.loads(buf_o.getvalue())  # stdout is pure JSON
    assert "Wrote" in buf_e.getvalue()  # Wrote line moved to stderr


def test_truncated_notes_keep_counts(tmp_path):
    root = tmp_path / "home"; root.mkdir()
    lines = ["# NOTES"] + [f"- open item {i}" for i in range(8)]
    _mknote(root, "NOTES - x.md", "\n".join(lines))
    notes = collect_notes([root])
    assert notes[0]["open_items_total"] == 8
    assert len(notes[0]["open_items"]) == 5
    html = to_html(build_board([root]))
    assert "and 3 more open item" in html


def test_negated_open_items_not_counted(tmp_path):
    root = tmp_path / "home"; root.mkdir()
    _mknote(root, "NOTES - y.md", "# NOTES\n- not open anymore\n- no blocked items\n- really open item\n")
    notes = collect_notes([root])
    assert notes[0]["open_items_total"] == 1
    assert "really open item" in notes[0]["open_items"][0]


def test_utf16_bom_note_readable(tmp_path):
    root = tmp_path / "home"; root.mkdir()
    _mknote(root, "NOTES - u.md", "# NOTES UTF16 title\n- open task\n", encoding="utf-16")
    notes = collect_notes([root])
    assert any("UTF16 title" in n["title"] for n in notes)
    assert _read_text(Path(root) / "NOTES - u.md").startswith("# NOTES")


def test_html_has_lang(tmp_path):
    html = to_html(build_board([]))
    assert '<html lang="en">' in html


def test_good_rcc_db_still_works(tmp_path):
    db = tmp_path / "r.db"
    con = sqlite3.connect(str(db))
    con.execute("CREATE TABLE recordings (id TEXT, filename TEXT, status TEXT, duration REAL, created TEXT)")
    con.execute("INSERT INTO recordings VALUES ('1','a.wav','done',60,'2026-12-20')")
    con.commit(); con.close()
    r = collect_rcc(db)
    assert r["available"] is True and r["recordings"] == 1


def test_cli_missing_dependency_fails_closed_actionable(tmp_path):
    """F1: with the verified transcriber sibling absent, the CLI must exit 2 with a
    clear actionable message - never bypass the approved-path guard, never install."""
    import sys, io, importlib.util
    saved = sys.modules.get("transcriber")
    sys.modules["transcriber"] = None  # any import of it raises ImportError
    err = io.StringIO(); old = sys.stderr; sys.stderr = err
    try:
        spec = importlib.util.spec_from_file_location(
            "sb_cli_missing_dep", str(Path(__file__).resolve().parents[1] / "status_board" / "cli.py"))
        mod = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(mod)
            raise AssertionError("import should have failed closed")
        except SystemExit as e:
            assert e.code == 2
    finally:
        sys.stderr = old
        if saved is None: sys.modules.pop("transcriber", None)
        else: sys.modules["transcriber"] = saved
    msg = err.getvalue()
    assert "missing dependency 'transcriber'" in msg
    assert "PYTHONPATH" in msg and "will not install" in msg


def test_cli_normal_dependency_runs(tmp_path):
    """F1 counterpart: with transcriber importable, the CLI works normally."""
    import sys
    if "transcriber" not in sys.modules:
        fake = types.ModuleType("transcriber")
        fake.approved = lambda p, exists=True, folder=False: Path(p)
        sys.modules["transcriber"] = fake
    root = tmp_path / "home"; root.mkdir()
    rc = cli.main(["build", "--roots", str(root), "--json"])
    assert rc == 0
