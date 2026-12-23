"""A shot list nested thousands deep is recorded as unreadable, never aborts the board."""
from status_board.collect import collect_shotlists


def test_deeply_nested_shot_list_is_recorded(tmp_path):
    song = tmp_path / "Song"
    song.mkdir()
    (song / "Song - Shot List.json").write_text("[" * 200_000 + "]" * 200_000, encoding="utf-8")
    (song / "Other - Shot List.json").write_text('{"shot_list": {"song_title": "Other", "sections": '
                                                 '[{"shots": [{}, {}]}]}}', encoding="utf-8")
    rows = {r["song"]: r for r in collect_shotlists([tmp_path])}
    assert "nested too deeply" in rows["Song"]["error"]
    assert rows["Other"]["shots"] == 2 and "error" not in rows["Other"]
