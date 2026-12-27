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


def test_revised_shot_lists_are_on_the_board(tmp_path):
    one = json.dumps({"shot_list": {"song_title": "Song X", "sections": [{"shots": [{}]}]}})
    names = ["Song X - Shot List.json", "Song X - Shot List v2.json", "Song X - Shot List v13.json"]
    for name in names + ["Song X - Shot List notes.json", "Song X - Shot List v2 old.json"]:
        (tmp_path / name).write_text(one, encoding="utf-8")
    found = build_board([tmp_path])["shotlists"]
    assert sorted(s["file"].rsplit("Song X - ", 1)[1] for s in found) == sorted(n[len("Song X - "):] for n in names)


def test_explicit_empty_status_lines_are_not_open_items(tmp_path):
    # PRG-VIBE-20261227-02: "OPEN: nothing" / "Open: none" are empty statuses, not pending work;
    # real open lines (incl. mixed with "nothing") must stay visible.
    home = tmp_path / "home"
    home.mkdir()
    (home / "NOTES.md").write_text(
        "# NOTES\nOPEN: nothing\nOpen: none\nno open items\nOPEN: fix parser\n"
        "Blocked: awaiting Jason\nOPEN: nothing, parser still broken\n"
        "OPEN: fix nil\nBlocked: got none\n- TODO - nil\n* open: none\n**OPEN:** nothing here.\n"
        "OPEN: fix parser; blocked: none\n", encoding="utf-8")
    from status_board.collect import collect_notes
    note = collect_notes([home])[0]
    assert note["open_items"] == ["OPEN: fix parser", "Blocked: awaiting Jason",
                                 "OPEN: nothing, parser still broken", "OPEN: fix nil",
                                 "Blocked: got none"], note["open_items"]  # board caps the list at 5
    assert note["open_items_total"] == 6  # the mixed 'OPEN: fix parser; blocked: none' is counted, not dropped
