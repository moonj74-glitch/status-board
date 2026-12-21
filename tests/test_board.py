import json

from status_board.collect import build_board
from status_board.render import to_html


def make_tree(tmp_path):
    home = tmp_path / "home"
    proj = home / "Song X"
    proj.mkdir(parents=True)
    (proj / "NOTES - Vibe - 2026-12-18.md").write_text(
        "# NOTES\n2026-12-18 Vibe: filed the board.\n- TODO: transcribe the rough cut\n- awaiting Jason: pick single", encoding="utf-8")
    (proj / "Song X - Shot List.json").write_text(json.dumps(
        {"shot_list": {"song_title": "Song X", "sections": [{"shots": [{}, {}, {}]}]}}), encoding="utf-8")
    (home / "readme.md").write_text("not a notes file", encoding="utf-8")
    usage = tmp_path / "usage.jsonl"
    month = __import__("datetime").date.today().strftime("%Y-%m")
    usage.write_text(
        json.dumps({"time": f"{month}-01T10:00:00", "program": "shotlist-maker", "cost_usd": 0.42}) + "\n"
        + json.dumps({"time": "1999-01-01T00:00:00", "program": "old", "cost_usd": 9.0}) + "\n",
        encoding="utf-8")
    return home, usage


def test_board_collects_notes_shotlists_usage(tmp_path):
    home, usage = make_tree(tmp_path)
    board = build_board([home], usage_log=usage)
    assert len(board["notes"]) == 1
    note = board["notes"][0]
    assert "NOTES" in note["file"] and any("TODO" in o for o in note["open_items"])
    assert board["shotlists"][0]["song"] == "Song X" and board["shotlists"][0]["shots"] == 3
    u = board["usage"]
    assert u["calls"] == 1 and u["total_usd"] == 0.42 and "shotlist-maker" in u["by_program"]
    assert "old" not in u["by_program"]  # other months excluded


def test_usage_separates_actual_unknown_estimate_cap_legacy(tmp_path):
    import datetime
    from status_board.collect import collect_usage
    home = tmp_path / "home"
    home.mkdir()
    usage = tmp_path / "usage.jsonl"
    month = datetime.date.today().strftime("%Y-%m")
    rows = [
        # null actual + estimate .25 + charge .61 -> unknown actual, cap counted
        {"time": f"{month}-01T10:00:00", "program": "draft-stills", "cost_usd": None, "estimated_cost_usd": 0.25, "cap_charge_usd": 0.61},
        # valid actual .30 + charge .40 -> known actual, cap counted
        {"time": f"{month}-02T10:00:00", "program": "shotlist-maker", "cost_usd": 0.30, "cap_charge_usd": 0.40},
        # missing all amounts -> legacy unreconciled
        {"time": f"{month}-03T10:00:00", "program": "old-tool"},
        # invalid cap but valid actual .20 -> known actual, cap ignored
        {"time": f"{month}-04T10:00:00", "program": "draft-stills", "cost_usd": 0.20, "cap_charge_usd": "not-a-number"},
        # malformed JSON line, then NaN actual, then a valid record
        "{not json",
        json.dumps({"time": f"{month}-05T10:00:00", "program": 42, "cost_usd": float("nan")}).replace('"NaN"', "NaN"),
        {"time": f"{month}-06T10:00:00", "program": "shotlist-maker", "cost_usd": 0.0},  # known zero preserved
    ]
    usage.write_text("\n".join(r if isinstance(r, str) else json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    u = collect_usage(usage)
    assert u["calls"] == 6  # 6 parsed rows in month; the malformed line is skipped without aborting
    assert abs(u["known_actual_usd"] - (0.30 + 0.20 + 0.0)) < 1e-9
    assert u["total_usd"] == u["known_actual_usd"]
    assert u["unknown_actual_count"] == 1
    assert u["legacy_unreconciled_count"] == 2  # missing-amounts row + NaN-actual row
    assert abs(u["estimated_reserve_usd"] - 0.25) < 1e-9
    assert abs(u["cap_charge_usd"] - (0.61 + 0.40)) < 1e-9
    assert u["by_program"]["42"]["usd"] == 0.0  # non-string program key coerced, NaN actual -> not counted


def test_html_renders_and_escapes(tmp_path):
    home, usage = make_tree(tmp_path)
    (home / "Song X" / "NOTES - Vibe - 2026-12-18.md").write_text(
        "# <script>alert(1)</script>\n- open: <b>x</b>", encoding="utf-8")
    board = build_board([home], usage_log=usage)
    page = to_html(board)
    assert "System Status Board" in page and "Song X" in page
    assert "<script>alert(1)</script>" not in page and "&lt;script&gt;" in page


def test_rcc_db_optional(tmp_path):
    home, _ = make_tree(tmp_path)
    board = build_board([home])  # no usage, no rcc
    assert board["usage"] is None and board["recordings"] is None
    page = to_html(board)
    assert "Recordings" not in page
