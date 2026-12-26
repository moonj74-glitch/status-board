"""The five faults a full code check found on 2026-12-26. Made-up notes and logs only."""
import json
from pathlib import Path

import pytest

from status_board import cli
from status_board.collect import build_board, collect_notes
from status_board.render import to_html
from status_board.usage import collect_usage


def test_half_an_emoji_does_not_stop_the_board(tmp_path, monkeypatch):
    (tmp_path / "Song - Shot List.json").write_text('{"shot_list":{"song_title":"Hi \\ud83d","sections":[]}}', "utf-8")
    monkeypatch.setattr(cli.t, "approved", lambda p, **_: Path(p))
    out = tmp_path / "board.html"
    assert cli.main(["build", "--roots", str(tmp_path), "--out", str(out)]) == 0
    assert "Hi ?" in out.read_text("utf-8")


def log(tmp_path, *costs):
    path = tmp_path / "usage.jsonl"
    path.write_text("".join(json.dumps({"time": "2026-01-02T10:00:00", "program": "p", "cost_usd": c}) + "\n" for c in costs), "utf-8")
    return path


def test_adding_to_a_total_that_has_overflowed(tmp_path):
    u = collect_usage(log(tmp_path, 1e308, 1e308, 1), "2026-01")
    assert u["status"] == "RECONCILIATION_REQUIRED__UNREPRESENTABLE_TOTAL"


@pytest.mark.parametrize("line, is_open", [
    ("TODO: render v2 (not blocked)", True), ("Upload not done - still open", True), ("No answer yet, blocked", True),
    ("Not blocked", False), ("no longer blocked", False), ("Nothing here is open", False), ("No open items", False),
    ("Not yet open", False), ("nothing left open", False), ("open", True),
    ("No open or blocked items", False), ("Nothing is open or in progress", False), ("No open, blocked or in progress items", False),
    ("No work in progress", False), ("No issues are open", False), ("Not **blocked**", False), ("No **open** items", False),
    ("**Blocked**: mix", True), ("Not blocked and in progress", True), ("Not blocked, todo: mix", True)])
def test_a_not_belongs_to_the_word_after_it(tmp_path, line, is_open):
    (tmp_path / "NOTES.md").write_text(f"# Title\n{line}\n", "utf-8")
    assert collect_notes([tmp_path])[0]["open_items_total"] == is_open


def test_a_notes_file_that_cannot_be_read_is_named(tmp_path, monkeypatch):
    (tmp_path / "NOTES.md").write_text("TODO: mix", "utf-8")
    monkeypatch.setattr(Path, "read_bytes", lambda self: (_ for _ in ()).throw(PermissionError(13, "in use")))
    page = to_html(build_board([tmp_path]))
    assert "NOTES.md" in page and "DO NOT KNOW: this notes file could not be read (in use)" in page and "No notes files" not in page


def test_a_notes_file_that_cannot_be_read_comes_first(tmp_path, monkeypatch):
    for n in range(45):
        (tmp_path / f"NOTES {n}.md").write_text("Fine", "utf-8")
    real = Path.read_bytes

    def read(self):
        if self.name == "NOTES 7.md":
            raise PermissionError(13, "in use")
        return real(self)
    monkeypatch.setattr(Path, "read_bytes", read)
    assert "NOTES 7.md" in to_html(build_board([tmp_path]))


def test_a_missing_spending_log_is_not_zero_spend(tmp_path):
    u = collect_usage(tmp_path / "nope.jsonl", "2026-01")
    assert u["actual_total_usd"] is None and u["actual_spend_status"].startswith("DO_NOT_KNOW")
    board = {**build_board([tmp_path]), "usage": u}
    page = to_html(board)
    assert "Reported actual: DO NOT KNOW" in page and u["total_usd_status"].startswith("DO_NOT_KNOW")
    for words in "logged calls DO NOT KNOW", "subset <b>DO NOT KNOW", "(not additive): DO NOT KNOW":
        assert words in page
    assert "Reported actual: $2 (REPORTED" in to_html({**board, "usage": collect_usage(log(tmp_path, 2), "2026-01")})


def test_a_notes_file_whose_details_are_refused_is_named(tmp_path, monkeypatch):
    (tmp_path / "NOTES.md").write_text("TODO: mix", "utf-8")
    def refused(self, **k):  # what Python does with a refusal differs: is_file may say no, stat says why
        raise PermissionError(13, "refused")
    monkeypatch.setattr(Path, "is_file", lambda self: False)
    monkeypatch.setattr(Path, "stat", refused)
    assert [n["unreadable"] for n in collect_notes([tmp_path])] == [True]
