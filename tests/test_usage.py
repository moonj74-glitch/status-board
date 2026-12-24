import datetime as dt
import importlib.util
import json
from pathlib import Path

import pytest

from status_board.render import to_html
from status_board.usage import collect_usage

MONTH = dt.date.today().strftime("%Y-%m")


def row(intent, event, cost, estimate=0.25, cap=0.25, program="draft-stills"):
    value = {"time": f"{MONTH}-01T10:00:00", "program": program,
             "intent_id": intent, "event": event, "cost_usd": cost,
             "estimated_cost_usd": estimate, "cap_charge_usd": cap}
    if cost is not None:
        value["cost_status"] = "actual__price_known"
    return value


def write_rows(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def test_null_actual_uses_numeric_estimate_and_marks_actual_unknown(tmp_path):
    log = tmp_path / "usage.jsonl"
    write_rows(log, [row("one", "image_call_intent", None)])
    usage = collect_usage(log)
    assert usage["calls"] == 1 and usage["total_usd"] == 0.25
    assert usage["estimated_usd"] == 0.25 and usage["actual_usd"] == 0.0
    assert usage["actual_total_usd"] is None
    assert usage["unknown_actual_entries"] == 1
    assert usage["status"] == "RECONCILIATION_REQUIRED"


def test_second_run_cannot_reset_first_estimated_spend(tmp_path):
    log = tmp_path / "usage.jsonl"
    first_intent = row("first", "image_call_intent", None)
    first_done = row("first", "image_generated", 0.0005)
    write_rows(log, [first_intent, first_done])
    first = collect_usage(log)
    assert first["calls"] == 1  # completion supersedes intent; no double count
    assert first["cap_charge_usd"] == 0.25 and first["estimated_usd"] == 0.25
    assert first["status"] == "ok"

    second_intent = row("second", "image_call_intent", None)
    with log.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(second_intent) + "\n")
    second = collect_usage(log)
    assert second["calls"] == 2
    assert second["cap_charge_usd"] == 0.5  # first run is still present
    assert second["estimated_usd"] == 0.5
    assert second["unknown_actual_entries"] == 1
    assert collect_usage(log) == second  # a later read cannot reset either run

    second_done = row("second", "image_generated", 0.0005)
    with log.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(second_done) + "\n")
    completed = collect_usage(log)
    assert completed["calls"] == 2 and completed["cap_charge_usd"] == 0.5
    assert completed["unknown_actual_entries"] == 0 and completed["status"] == "ok"


def test_greater_actual_or_reserve_wins_and_tiny_values_survive(tmp_path):
    log = tmp_path / "usage.jsonl"
    actual = row("actual", "image_generated", 0.5, estimate=0.25, cap=0.25)
    tiny = row("tiny", "image_call_intent", None, estimate=0.0000001, cap=0.0000001)
    write_rows(log, [actual, tiny])
    usage = collect_usage(log)
    assert usage["cap_charge_usd"] == 0.5000001
    assert usage["total_usd"] != 0
    board = {"generated": "now", "notes": [], "usage": usage,
             "recordings": None, "shotlists": []}
    assert "$1e-07" not in to_html(board)  # aggregated with 0.5, not rounded away
    tiny_log = tmp_path / "tiny.jsonl"
    write_rows(tiny_log, [tiny])
    tiny_board = {"generated": "now", "notes": [], "usage": collect_usage(tiny_log),
                  "recordings": None, "shotlists": []}
    assert "$1e-07" in to_html(tiny_board)


def test_legacy_null_without_estimate_is_unknown_not_zero(tmp_path):
    log = tmp_path / "usage.jsonl"
    write_rows(log, [{"time": f"{MONTH}-01T10:00:00", "program": "draft-stills",
                      "cost_usd": None}])
    usage = collect_usage(log)
    assert usage["total_usd"] == 0.0
    assert usage["unknown_cap_entries"] == 1 and usage["unknown_actual_entries"] == 1
    assert usage["missing_estimate_entries"] == 1
    board = {"generated": "now", "notes": [], "usage": usage,
             "recordings": None, "shotlists": []}
    html = to_html(board)
    assert "DO NOT KNOW" in html and "SHARED_LOG_ONLY__NOT_SYSTEM_WIDE" in html
    assert "unknown costs are not zero" in html


def test_bad_json_and_bad_time_are_flagged(tmp_path):
    log = tmp_path / "usage.jsonl"
    log.write_text("not json\n" + json.dumps({"time": "garbage", "program": "x"}) + "\n",
                   encoding="utf-8")
    usage = collect_usage(log)
    assert usage["unreadable_entries"] == 2
    assert usage["unknown_cap_entries"] == 2 and usage["unknown_actual_entries"] == 2
    assert usage["status"] == "RECONCILIATION_REQUIRED"


def test_prior_unresolved_intent_blocks_next_month(tmp_path):
    previous_month = (dt.date.today().replace(day=1) - dt.timedelta(days=1)).strftime("%Y-%m")
    intent = row("prior", "image_call_intent", None)
    intent["time"] = f"{previous_month}-28T23:59:00"
    log = tmp_path / "usage.jsonl"
    write_rows(log, [intent])
    current = collect_usage(log)
    assert current["calls"] == 0 and current["cap_charge_usd"] == 0.0
    assert current["prior_unresolved_entries"] == 1
    assert current["prior_unresolved_cap_charge_usd"] == 0.25
    assert current["prior_unknown_actual_entries"] == 1
    assert current["actual_total_usd"] is None
    assert current["status"] == "RECONCILIATION_REQUIRED"


def test_cross_month_completion_supersedes_prior_intent(tmp_path):
    previous_month = (dt.date.today().replace(day=1) - dt.timedelta(days=1)).strftime("%Y-%m")
    intent = row("cross", "image_call_intent", None)
    intent["time"] = f"{previous_month}-28T23:59:00"
    done = row("cross", "image_generated", 0.0005)
    log = tmp_path / "usage.jsonl"
    write_rows(log, [intent, done])
    previous = collect_usage(log, previous_month)
    current = collect_usage(log)
    assert previous["calls"] == 0 and previous["superseded_entries"] == 1
    assert previous["prior_unresolved_entries"] == 0 and previous["status"] == "ok"
    assert current["calls"] == 1 and current["cap_charge_usd"] == 0.25
    assert current["prior_unresolved_entries"] == 0 and current["status"] == "ok"


def test_team_status_uses_same_accounting(tmp_path, monkeypatch):
    path = Path(r"C:\Users\jason\AI-Development-Team\02-VIBE\Development\team_status.py")
    if not path.exists():
        pytest.skip("the team status script is only on Jason's PC")
    spec = importlib.util.spec_from_file_location("team_status_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    log = tmp_path / "usage.jsonl"
    write_rows(log, [row("one", "image_call_intent", None)])
    monkeypatch.setattr(module, "SHARED_LOG", log)
    report = module.aggregate()
    usage = collect_usage(log)
    assert report["total_usd"] == usage["total_usd"] == 0.25
    assert report["actual_total_usd"] is None
    assert report["usage_status"] == usage["status"]
    assert report["scope"] == "SHARED_LOG_ONLY__NOT_SYSTEM_WIDE"
    assert report["system_wide"] is False


def legacy_row(model="gpt-image-2", basis="ESTIMATE $0.25 (model price DO NOT KNOW; tokens logged)"):
    return {
        "time": f"{MONTH}-01T10:14:08", "program": "draft-stills", "item": "shot 1",
        "model": model, "cost_usd": None if model == "gpt-image-2" else 0.0,
        "cost_basis": basis,
    }


def test_exact_legacy_estimate_reconciles_cap_without_inventing_actual(tmp_path):
    log = tmp_path / "usage.jsonl"
    write_rows(log, [legacy_row(), legacy_row(model="gpt-image-1", basis="provider dashboard")])
    usage = collect_usage(log)
    assert usage["cap_charge_usd"] == 0.25
    assert usage["estimated_usd"] == 0.25
    assert usage["unknown_cap_entries"] == 1
    assert usage["unknown_actual_entries"] == 2
    assert usage["missing_estimate_entries"] == 1
    assert usage["actual_total_usd"] is None
    assert usage["status"] == "RECONCILIATION_REQUIRED"


def test_ambiguous_legacy_estimate_text_remains_unknown(tmp_path):
    log = tmp_path / "usage.jsonl"
    write_rows(log, [legacy_row(basis="ESTIMATE $0.25-ish; unverified")])
    usage = collect_usage(log)
    assert usage["cap_charge_usd"] == 0.0
    assert usage["unknown_cap_entries"] == 1
    assert usage["missing_estimate_entries"] == 1


def test_second_legacy_row_preserves_first_estimate(tmp_path):
    log = tmp_path / "usage.jsonl"
    write_rows(log, [legacy_row()])
    assert collect_usage(log)["cap_charge_usd"] == 0.25
    with log.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(legacy_row()) + "\n")
    first = collect_usage(log)
    assert first["cap_charge_usd"] == 0.5
    assert first["estimated_usd"] == 0.5
    assert collect_usage(log) == first


def test_oversized_int_field_does_not_abort_and_valid_zero_survives(tmp_path):
    import datetime
    from status_board.usage import collect_usage
    month = datetime.date.today().strftime("%Y-%m")
    log = tmp_path / "usage.jsonl"
    log.write_text("\n".join([
        json.dumps({"time": f"{month}-01T00:00:00", "program": "draft-stills", "cost_usd": 10**400, "estimated_cost_usd": 0.25, "cap_charge_usd": 0.25}),
        json.dumps({"time": f"{month}-02T00:00:00", "program": "shotlist-maker", "cost_usd": 0.0, "estimated_cost_usd": 0.0, "cap_charge_usd": 0.0}),
    ]) + "\n", encoding="utf-8")
    u = collect_usage(str(log), month)
    # oversized int is invalid -> unknown actual, never raises, never invented
    assert u["unknown_actual_entries"] == 1
    # genuine known zero preserved as actual 0.0
    assert u["by_program"]["shotlist-maker"]["actual_usd"] == 0.0
    assert u["actual_usd"] == 0.0 and not u["actual_usd_overflow"]
    json.dumps(u, allow_nan=False)  # strict JSON


def test_aggregate_overflow_marked_unrepresentable_strict_json(tmp_path):
    import datetime
    from status_board.usage import collect_usage
    month = datetime.date.today().strftime("%Y-%m")
    log = tmp_path / "usage.jsonl"
    log.write_text("\n".join([
        json.dumps({"time": f"{month}-01T00:00:00", "program": "p", "cost_usd": 1e308, "estimated_cost_usd": 1e308, "cap_charge_usd": 1e308}),
        json.dumps({"time": f"{month}-02T00:00:00", "program": "p", "cost_usd": 1e308, "estimated_cost_usd": 1e308, "cap_charge_usd": 1e308}),
    ]) + "\n", encoding="utf-8")
    u = collect_usage(str(log), month)
    assert u["calls"] == 2  # valid records not lost
    assert u["actual_usd"] is None and u["actual_usd_overflow"] is True
    assert u["cap_charge_usd"] is None and u["cap_charge_overflow"] is True
    assert u["estimated_usd"] is None and u["estimated_usd_overflow"] is True
    assert u["by_program"]["p"]["actual_usd"] is None and u["by_program"]["p"]["actual_usd_overflow"] is True
    json.dumps(u, allow_nan=False)  # must not emit inf/nan


def test_overflow_forces_explicit_unrepresentable_status_and_html(tmp_path):
    import datetime
    from status_board.usage import collect_usage
    from status_board.render import to_html
    month = datetime.date.today().strftime("%Y-%m")
    log = tmp_path / "usage.jsonl"
    rows = [
        json.dumps({"time": f"{month}-01T00:00:00", "program": "p", "cost_usd": 1e308, "estimated_cost_usd": 1e308, "cap_charge_usd": 1e308}),
        json.dumps({"time": f"{month}-02T00:00:00", "program": "p", "cost_usd": 1e308, "estimated_cost_usd": 1e308, "cap_charge_usd": 1e308}),
        json.dumps({"time": f"{month}-03T00:00:00", "program": "q", "cost_usd": None, "estimated_cost_usd": 0.25, "cap_charge_usd": 0.25}),
    ]
    log.write_text("\n".join(rows) + "\n", encoding="utf-8")
    u = collect_usage(str(log), month)
    # top-level: unrepresentable, not ok/numeric
    assert u["status"] == "RECONCILIATION_REQUIRED__UNREPRESENTABLE_TOTAL"
    assert u["actual_spend_status"] == "UNREPRESENTABLE__ACTUAL_OVERFLOW"
    assert u["total_usd_status"] == "UNREPRESENTABLE__CAP_OVERFLOW"
    # per-program: p flagged, counts preserved (q stays authentic unknown, not overflow)
    assert u["by_program"]["p"]["status"] == "RECONCILIATION_REQUIRED__UNREPRESENTABLE_TOTAL"
    assert u["by_program"]["q"]["status"] == "RECONCILIATION_REQUIRED"  # unknown actual, no overflow
    assert u["unknown_actual_entries"] == 1 and u["calls"] == 3
    json.dumps(u, allow_nan=False)
    html = to_html({"generated": "2026-12-20", "usage": u, "notes": [], "shotlists": [], "recordings": {"available": False}})
    assert "UNREPRESENTABLE" in html and "RECONCILIATION_REQUIRED__UNREPRESENTABLE_TOTAL" in html
