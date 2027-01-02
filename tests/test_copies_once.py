"""Claude Code PC seat (claude-opus-5-6), 2027-01-01. On the real box one note lies in two or three folders."""
from status_board.collect import build_board, collect_notes
from status_board.render import to_html


def note(folder, name, text):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text, encoding="utf-8")


def test_a_note_filed_in_three_boxes_is_shown_once_with_its_other_places(tmp_path):
    for box in ("Programming", "Claude Box", "Master Hub"):
        note(tmp_path / box / "Inbox", "NOTES 2026-05-01.md", "# Mixer\nOPEN: fix the meter\n")
    (only,) = collect_notes([tmp_path])
    assert only["open_items_total"] == 1 and len(only["copies"]) == 2
    page = to_html(build_board([tmp_path]))
    assert page.count("fix the meter") == 1
    for box in ("Programming", "Claude Box", "Master Hub"):
        assert f"{box}/Inbox" in page.replace("\\", "/")


def test_copies_stay_apart_when_the_work_is_done_in_one_box_or_the_words_differ(tmp_path):
    for box in ("one", "two"):
        note(tmp_path / box, "NOTES 2026-05-01.md", "# Mixer\n- [ ] fix the meter\n")
    note(tmp_path / "one", "NOTES 2026-05-02.md", "# Later\n- [x] fix the meter\n")
    assert sorted(n["open_items_total"] for n in collect_notes([tmp_path])) == [0, 0, 1]
    note(tmp_path / "two", "NOTES 2026-05-03.md", "# Mixer\n- [ ] fix the meter!\n")
    assert len(collect_notes([tmp_path])) == 4


def test_hidden_words_stay_hidden_in_a_copy(tmp_path):
    for box in ("plain", "diary"):
        note(tmp_path / box, "NOTES 2026-05-01.md", "# Mixer\nOPEN: fix the meter\n")
    notes = collect_notes([tmp_path])
    assert [n["private"] for n in notes] == [True, True] and "meter" not in to_html(build_board([tmp_path]))


def test_two_empty_files_are_both_told(tmp_path):
    for box in ("one", "two"):
        note(tmp_path / box, "STATUS.md", "")
    assert len(collect_notes([tmp_path])) == 2


def test_the_long_list_of_older_notes_is_folded(tmp_path):
    for i in range(45):
        note(tmp_path, f"NOTES 2026-01-{i % 28 + 1:02d} {i}.md", f"# Note {i}\nOPEN: job {i}\n")
    page = to_html(build_board([tmp_path]))
    assert "<summary><b>Older notes with open work (5)</b></summary>" in page
    assert page.index("<details>") < page.index("</details>") and all(f"job {i}" in page for i in range(45))
