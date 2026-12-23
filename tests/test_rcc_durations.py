"""A recordings database with a non-numeric duration must not stop the board."""
import sqlite3

from status_board.collect import collect_rcc
from status_board.render import to_html


def _board(tmp_path, durations):
    db = tmp_path / "rcc.db"
    con = sqlite3.connect(str(db))
    # No declared type: SQLite keeps whatever each row holds, as an older or hand-made db may.
    con.execute("CREATE TABLE recordings (id INTEGER, filename TEXT, status TEXT, duration, created TEXT)")
    for i, d in enumerate(durations):
        con.execute("INSERT INTO recordings VALUES (?, ?, 'done', ?, ?)", (i, f"take{i}.wav", d, f"2026-12-{10 + i}"))
    con.commit()
    con.close()
    rcc = collect_rcc(db)
    assert rcc["available"]
    return to_html({"generated": "t", "notes": [], "usage": None, "recordings": rcc, "shotlists": []})


def test_text_and_bytes_durations_render(tmp_path):
    html = _board(tmp_path, ["3:20", "200", b"\x00\x01", None, 0, 61.4, float("inf")])
    assert "take0.wav" in html and "take6.wav" in html
    assert html.count("duration unreadable") == 4  # "3:20", "200", bytes, inf
    assert "· 61s" in html


def test_numeric_duration_unchanged(tmp_path):
    html = _board(tmp_path, [125.0])
    assert "take0.wav</b> — done · 125s" in html
