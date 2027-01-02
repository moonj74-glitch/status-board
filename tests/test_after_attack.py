"""Claude (claude-opus-5-6), 2027-01-01. The ten faults Perplexity Computer found in 73c040d, rebuilt here from its list,
because its own tests never left its cloud. Made-up notes only."""
import os
import time

import pytest

from status_board.collect import build_board, collect_notes
from status_board.render import to_html


def note(folder, name, text, when=None):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(text, encoding="utf-8")
    if when:
        os.utime(path, (when, when))
    return path


def opened(folder, text):
    note(folder, "NOTES a.md", "# Title\n" + text)
    return collect_notes([folder])[0]["open_items"]


@pytest.mark.parametrize("name, text", [
    ("Chapter 3 Notes.txt", "The karn stood in the door.\nThe window was still open and zub sang."),
    ("NOTES.md", "PRIVATE - do not share\nTODO: call zub about the karn"),
    ("Manuscripts/old/notes.txt", "Zub and karn\nOPEN: zub dies"),
    ("STATUS.txt", "Title\nConfidential: notes for zub\nBLOCKED: karn")])
def test_private_writing_is_named_but_never_quoted(tmp_path, name, text):
    path = tmp_path / name
    note(path.parent, path.name, text)
    board = build_board([tmp_path])
    page = to_html(board)
    assert "karn" not in (page + str(board)).lower() and "zub" not in (page + str(board)).lower()
    assert path.name in page and "1 open item(s), not shown" in page


def test_work_on_the_programs_is_not_private(tmp_path):
    for name in ("STATUS - Manuscript Review Bot.txt", "NOTES - Lyric Timer.md", "NOTES - Health page.md"):
        note(tmp_path, name, "Work\nTODO: test it")
    assert all(n["open_items"] == ["TODO: test it"] for n in collect_notes([tmp_path]))


def test_hidden_comments_stay_hidden(tmp_path):
    text = "<!-- zub: weak\nTODO: karn -->\n# Plan\n[//]: # (OPEN: zub)\nTODO: real work <!-- karn -->\n<!-- OPEN: never closed"
    note(tmp_path, "notes.md", text)
    board = build_board([tmp_path])
    assert board["notes"][0]["title"] == "Plan" and board["notes"][0]["open_items"] == ["TODO: real work"]
    assert "zub" not in to_html(board) and "karn" not in to_html(board)


def test_a_task_ticked_in_a_later_note_is_done(tmp_path):
    note(tmp_path, "NOTES 2026-12-01.md", "# Old\n- [ ] Send the zub file\n- TODO: call the band")
    note(tmp_path, "NOTES 2026-12-05.md", "# New\n- [x] Send the **zub** file")
    board = {n["title"]: n["open_items"] for n in collect_notes([tmp_path])}
    assert board == {"Old": ["- TODO: call the band"], "New": []}


def test_a_task_opened_again_later_or_elsewhere_stays_open(tmp_path):
    note(tmp_path / "a", "NOTES 2026-12-05.md", "# Again\n- [ ] Send the zub file")
    note(tmp_path / "a", "NOTES 2026-12-01.md", "# Done once\n- [x] Send the zub file")
    note(tmp_path / "b", "NOTES 2026-11-01.md", "# Other song\n- [ ] Send the zub file")
    assert sum(n["open_items_total"] for n in collect_notes([tmp_path])) == 2


def test_restored_old_notes_do_not_bury_what_blocks_now(tmp_path):
    for i in range(45):
        note(tmp_path, f"NOTES 2026-11-{i % 28 + 1:02} {i}.md", "old", when=2_000_000_000 + i)
    note(tmp_path, "NOTES 2026-12-30.md", "# Now\nBLOCKED: the key", when=1_798_600_000)
    board = build_board([tmp_path])
    assert board["notes"][0]["title"] == "Now"
    for i in range(45):  # no date anywhere: the older note with open work is still on the page
        note(tmp_path, f"STATUS {i}.md", f"undated {i}", when=2_100_000_000 + i)
    assert "BLOCKED: the key" in to_html(build_board([tmp_path]))


@pytest.mark.parametrize("text", ["", "  \n\n"])
def test_an_empty_status_file_is_told(tmp_path, text):
    note(tmp_path / "Song", "STATUS.txt", text)
    page = to_html(build_board([tmp_path]))
    assert "DO NOT KNOW: this notes file is empty" in page and "STATUS.txt" in page


@pytest.mark.parametrize("line, is_open", [
    ("- [x] Page made. BLOCKED: waiting for the key", 1), ("- [x] Page made - still open: the key", 1),
    ("- [x] Page made, but blocked by the key", 1), ("- [x] Page made (needs Jason)", 1),
    ("- [x] BLOCKED: waiting; done", 0), ("- [x] Page made. OPEN: none", 0), ("- [x] Open question answered, in the end", 0),
    ("- ~~TODO: send it~~ (done 2026-12-30)", 0), ("~~OPEN: an old thing~~ 2026-12-30", 0), ("- ~~TODO: a~~ BLOCKED: b", 1),
    ("Previously blocked, now complete", 0), ("The page was blocked, now done", 0), ("It was open and is now closed.", 0),
    ("Previously blocked; now open: the key", 1), ("Was blocked, still blocked", 1), ("The door was blocked", 1)])
def test_what_a_line_says_about_now(tmp_path, line, is_open):
    assert len(opened(tmp_path, line)) == is_open


def test_the_list_under_open_items(tmp_path):
    text = ("## Open items\n\n- send the file\n* call **zub**\n1. check the page\n- [x] pay\n- none\n- ~~old~~\n\n## Done\n- made the page\n"
            "## TODO:\n- none\n\nBlocked:\n- the key\n\nPlain words after it.")
    got = opened(tmp_path, text)
    assert got == ["- send the file", "* call **zub**", "1. check the page", "- the key"]


def test_a_heading_without_a_list_still_counts(tmp_path):
    assert opened(tmp_path, "## Open items\n") == ["## Open items"]
    assert opened(tmp_path, "## Open items\nThe key is missing.") == ["## Open items"]
    assert opened(tmp_path, "## Open items\nNone.") == []


def test_overlapping_folders_count_once(tmp_path):
    note(tmp_path / "in", "NOTES.md", "# A\nTODO: one thing")
    (tmp_path / "in" / "Zub - Shot List.json").write_text('{"sections": []}')
    board = build_board([tmp_path, tmp_path / "in", tmp_path])
    assert len(board["notes"]) == 1 and len(board["shotlists"]) == 1


def test_a_long_run_of_blanks_does_not_stop_the_board(tmp_path):
    """Before, one line with 20,000 blanks took minutes."""
    start = time.monotonic()
    assert len(opened(tmp_path, " " * 50000 + "x\nTODO:" + " " * 50000 + "the key\n" + "open , " * 3000)) == 1
    assert time.monotonic() - start < 20
