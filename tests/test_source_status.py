import datetime as dt
import json
import os
from pathlib import Path

import pytest

from status_board.collect import build_board, collect_notes
from status_board.render import to_html


def test_each_folder_has_a_timed_state(tmp_path, monkeypatch):
    missing, denied, empty, good = [tmp_path / n for n in ("missing", "denied", "empty", "good")]
    for folder in (denied, empty, good):
        folder.mkdir()
    (good / "notes.md").write_text("Sample")
    (good / "Sample - Shot List.json").write_text('{"sections":[]}')
    scan = os.scandir

    def guarded(path):
        if Path(path) == denied:
            raise PermissionError(13, "refused", str(path))
        return scan(path)

    monkeypatch.setattr(os, "scandir", guarded)
    board = build_board([missing, denied, empty, good])
    unknown = "DO NOT KNOW: this folder could not be read"
    page = to_html(board)
    for kind in ("notes", "shotlists"):
        rows = [r for r in board["sources"] if r["kind"] == kind]
        assert [r["state"] for r in rows] == [unknown, unknown, "empty", "read"]
        assert len(board[kind]) == 1
        for row in rows:
            assert dt.datetime.fromisoformat(row["checked_at"]).tzinfo
            assert all(row[k] in page for k in ("folder", "state", "checked_at"))
    assert page.count(unknown) == 4


def test_a_refused_folder_inside_a_good_one_is_named(tmp_path, monkeypatch):
    (tmp_path / "inside").mkdir()
    (tmp_path / "notes.md").write_text("Sample")
    scan = os.scandir

    def guarded(path):
        if Path(path).name == "inside":
            raise PermissionError(13, "refused", str(path))
        return scan(path)

    monkeypatch.setattr(os, "scandir", guarded)
    rows = [r for r in build_board([tmp_path])["sources"] if r["kind"] == "notes"]
    assert [(Path(r["folder"]).name, r["state"][:11]) for r in rows] == [(tmp_path.name, "read"), ("inside", "DO NOT KNOW")]


def items(root, lines):
    (root / "notes.md").write_text("\n".join(lines), encoding="utf-8")
    return collect_notes([root])[0]["open_items"]


def test_done_is_not_open(tmp_path):
    assert not items(tmp_path, ["- [x] TODO: send the file", "* [X] BLOCKED: done", "[x] OPEN: done"])


def test_open_as_a_verb_is_not_status(tmp_path):
    statuses = ["- open - review", "Issue still open", "It is open", "OPEN, Jason's choice", "Questions - open 6c, 7"]
    verbs = ["Open the folder and press Play", "Please open it", "OPEN THE FOLDER", "[Open the page](x)"]
    assert items(tmp_path, [*verbs, *statuses]) == statuses


def test_damaged_sections_are_named_with_partial_count(tmp_path):
    sections = [{"shots": [{}]}, {"name": "<Verse>", "shots": "bad"}, None,
                {"title": "Bridge"}, {"shots": [{}, {}]}]
    (tmp_path / "Sample - Shot List.json").write_text(json.dumps({"sections": sections}))
    board = build_board([tmp_path])
    row = board["shotlists"][0]
    assert row["shots"] == 3 and row["incomplete"]
    assert row["damaged_sections"] == ["section 2 (<Verse>)", "section 3", "section 4 (Bridge)"]
    page = to_html(board)
    assert "3 shots (incomplete)" in page and "section 2 (&lt;Verse&gt;)" in page
    assert "section 3" in page and "section 4 (Bridge)" in page


def test_real_items_remain_open(tmp_path):
    lines = ["OPEN: fix the parser", "BLOCKED: waiting for a file", "- [ ] TODO: x"]
    assert items(tmp_path, lines) == lines


@pytest.mark.parametrize("line, is_open", [
    ("- [ ] send the file", 1), ("Open point: who pays", 1), ("Open. Waiting for an answer", 1), ("Open for the band: the cover", 1),
    ("- [x] send the file", 0), ("~~OPEN: an old thing~~", 0), ("No open points", 0), ("Open it. Then press Play", 0), ("[ ]", 0)])
def test_more_ways_to_write_open_work(tmp_path, line, is_open):
    """Found while checking b4f5a9f: an empty box without the word TODO was never open work. Claude Fable, 2027-01-01."""
    (tmp_path / "NOTES a.txt").write_text(f"title\n{line}", encoding="utf-8")
    assert build_board([tmp_path])["notes"][0]["open_items_total"] == is_open
