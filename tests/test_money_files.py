"""Status Board shows what the paid programs count, or says it doesn't know. Made-up files only. The same cases for all four
programs together are in Shot List Maker's tests/test_money_files.py."""
import datetime as dt
import json

import pytest

from status_board.usage import collect_usage

NOW = dt.datetime.now().isoformat(timespec="seconds")
DEEP = "[" * 100_000


def line(**more):
    return (json.dumps({"time": NOW, "program": "shotlist-maker", "cost_usd": 0.3, **more}, ensure_ascii=False) + "\n").encode()


def held(**more):
    return json.dumps({"a": {"time": NOW, "usd": 0.5, "program": "x", **more}}, ensure_ascii=False).encode()


def board(tmp_path, log=None, reserved=None):
    if log is not None:
        (tmp_path / "usage.jsonl").write_bytes(log)
    if reserved is not None:
        (tmp_path / "usage.jsonl.reserved.json").write_bytes(reserved)
    result = collect_usage(tmp_path / "usage.jsonl")
    json.dumps(result, allow_nan=False)
    return result


@pytest.mark.parametrize("bad", [DEEP.encode() + b"\n", line(cost_usd=10 ** 400), line(cap_charge_usd=10 ** 400), b'{"cut\n'])
def test_a_damaged_line_makes_the_month_unknown(tmp_path, bad):
    r = board(tmp_path, line() + bad)
    assert r["counted_month_usd"] is None and r["status"].startswith("RECONCILIATION_REQUIRED") and r["total_usd"] >= 0.3  # the part that is known, labelled as such


@pytest.mark.parametrize("bad", [DEEP.encode(), held(usd=10 ** 400), held(item="caf#").replace(b"#", b"\xe9"), b"\xef\xbb\xbf" + held()])
def test_a_damaged_set_aside_file_makes_the_month_unknown(tmp_path, bad):
    r = board(tmp_path, line(), bad)
    assert r["counted_month_usd"] is None and r["reserved_usd"] is None and r["reservations_status"] == "DO_NOT_KNOW"


@pytest.mark.parametrize("mark", ["\u2028", "\u2029", "\u0085", "\x0b"])
def test_a_pasted_separator_in_a_title_is_part_of_the_title(tmp_path, mark):
    r = board(tmp_path, line(item=f"Verse{mark}Two") + line(), held(item=f"a{mark}b"))
    assert r["counted_month_usd"] == pytest.approx(1.1) and r["unreadable_entries"] == 0


def test_the_same_id_in_two_programs_is_two_calls(tmp_path):
    r = board(tmp_path, line(intent_id="i", cost_usd=1) + line(intent_id="i", program="sync-pitch-kit", cost_usd=0.4) + line(intent_id="i", cost_usd=0.2))
    assert r["counted_month_usd"] == pytest.approx(0.6) and r["calls"] == 2


def test_a_cost_labelled_unknown_still_counts_as_the_paid_programs_count_it(tmp_path):
    r = board(tmp_path, line(cost_usd=5, cap_charge_usd=1, cost_status="unknown_actual"))
    assert r["counted_month_usd"] == 5 and r["actual_total_usd"] is None


def test_a_damaged_record_is_named_as_damaged_not_as_an_overflow(tmp_path):
    from status_board.collect import build_board
    from status_board.render import to_html
    log = tmp_path / "usage.jsonl"
    log.write_text('{"time": "2026-12-2\n', encoding="utf-8")
    page = to_html(build_board([tmp_path], usage_log=log))
    assert "Counted this month: DO NOT KNOW" in page and "aggregate overflow" not in page
    log.write_text("", encoding="utf-8")
    (tmp_path / "usage.jsonl.reserved.json").write_text('{"x":', encoding="utf-8")
    page = to_html(build_board([tmp_path], usage_log=log))
    assert "reserves DO NOT KNOW" in page and "aggregate overflow" not in page


def test_a_missing_record_is_not_shown_as_zero(tmp_path):
    from status_board.collect import build_board
    from status_board.render import to_html
    page = to_html(build_board([tmp_path], usage_log=tmp_path / "gone.jsonl"))
    assert "<b>Counted this month: DO NOT KNOW (the spending record was not found)</b>" in page
    (tmp_path / "usage.jsonl").write_text("", encoding="utf-8")  # there, and empty: nothing was spent
    page = to_html(build_board([tmp_path], usage_log=tmp_path / "usage.jsonl"))
    assert "<b>Counted this month: $0</b>" in page
