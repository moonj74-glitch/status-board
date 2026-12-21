"""Claude's reserve-accounting spec, acceptance matrix (Vibe, status-board candidate).
Synthetic only; no live ledger, no pricing, no API. Run with pytest or the harness."""
import datetime as dt
import json
import os
from pathlib import Path
from status_board.usage import collect_usage
from status_board.render import to_html

MONTH = dt.date.today().strftime("%Y-%m")
NOW = dt.datetime.now().isoformat(timespec="seconds")
OLD = (dt.datetime.now() - dt.timedelta(minutes=45)).isoformat(timespec="seconds")
PRIOR = (dt.date.today().replace(day=1) - dt.timedelta(days=1)).strftime("%Y-%m") + "-15T10:00:00"


def base_log(tmp_path, cost=0.30, cap=0.30, iid="b1", prog="shotlist-maker"):
    log = tmp_path / "usage.jsonl"
    log.write_text(json.dumps({"time": NOW, "program": prog, "event": "call_done", "intent_id": iid,
                               "cost_usd": cost, "cap_charge_usd": cap,
                               "cost_status": "actual__price_known"}) + "\n")
    return log


def res(tmp_path, entries):
    (tmp_path / "usage.jsonl.reserved.json").write_text(json.dumps(entries))


def r_entry(usd, state="running", prog="sync-pitch-kit", time=None):
    return {"time": time or NOW, "program": prog, "item": "SECRET-SONG-NAME", "usd": usd, "state": state}


def test_matrix_missing_reserved_file(tmp_path):
    r = collect_usage(base_log(tmp_path), month=MONTH)
    assert r["counted_month_usd"] == 0.30 and r["reservations_status"] == "none"


def test_matrix_running_reserve(tmp_path):
    res(tmp_path, {"r1": r_entry(0.50)})
    r = collect_usage(base_log(tmp_path), month=MONTH)
    assert r["counted_month_usd"] == 0.80 and r["reservations_status"] == "in_progress"


def test_matrix_unknown_reserve(tmp_path):
    res(tmp_path, {"r1": r_entry(0.70, state="cost unknown")})
    r = collect_usage(base_log(tmp_path), month=MONTH)
    assert r["counted_month_usd"] == 1.00 and r["reservations_status"] == "RECONCILIATION_REQUIRED"
    assert r["reserved_unknown_entries"] == 1 and r["status"] == "RECONCILIATION_REQUIRED"


def test_matrix_leftover_running_over_30min(tmp_path):
    res(tmp_path, {"r1": r_entry(0.50, time=OLD)})
    r = collect_usage(base_log(tmp_path), month=MONTH)
    assert r["counted_month_usd"] == 0.80 and r["reserved_left_over_entries"] == 1
    assert r["reservations_status"] == "RECONCILIATION_REQUIRED"


def test_matrix_two_programs(tmp_path):
    res(tmp_path, {"r1": r_entry(0.50, prog="sync-pitch-kit"), "r2": r_entry(0.20, prog="shotlist-maker")})
    r = collect_usage(base_log(tmp_path), month=MONTH)
    assert r["counted_month_usd"] == 1.00
    # per-program figures are USD sums, not entry counts
    assert r["reserved_by_program"] == {"shotlist-maker": 0.20, "sync-pitch-kit": 0.50}


def test_matrix_draft_intent_plus_reserve(tmp_path):
    res(tmp_path, {"r1": r_entry(0.50)})
    log = base_log(tmp_path, cost=None, cap=0.40, prog="draft-stills", iid="d1")
    # pending draft-stills intent at cap 0.40 + 0.50 reserve -> 0.90
    log.write_text(json.dumps({"time": NOW, "program": "draft-stills", "event": "image_call_intent",
                               "intent_id": "d1", "cost_usd": None, "estimated_cost_usd": 0.40,
                               "cap_charge_usd": 0.40, "cost_status": "pending__call_intent"}) + "\n")
    r = collect_usage(log, month=MONTH)
    assert r["counted_month_usd"] == 0.90


def test_matrix_settled_actual_below_cap(tmp_path):
    res(tmp_path, {})
    r = collect_usage(base_log(tmp_path, cost=0.10, cap=0.40), month=MONTH)
    assert r["cap_charge_usd"] == 0.40 and r["counted_month_usd"] == 0.40  # max(provided), not 0.10


def test_matrix_prior_month_excluded(tmp_path):
    res(tmp_path, {"r1": r_entry(0.50, time=PRIOR)})
    r = collect_usage(base_log(tmp_path), month=MONTH)
    assert r["counted_month_usd"] == 0.30 and r["reserved_entries"] == 0


def test_matrix_missing_log_with_reserve(tmp_path):
    # the reserved file lives beside the (missing) log name
    (tmp_path / "no-such-usage.jsonl.reserved.json").write_text(json.dumps({"r1": r_entry(0.50)}))
    r = collect_usage(tmp_path / "no-such-usage.jsonl", month=MONTH)
    assert r["usage_log_missing"] is True
    assert r["counted_month_usd"] == 0.50          # known amount set aside still displayed
    assert r["status"] == "USAGE_LOG_MISSING__DO_NOT_KNOW"  # overall log-missing status kept


def test_matrix_empty_reserved_object(tmp_path):
    res(tmp_path, {})
    r = collect_usage(base_log(tmp_path), month=MONTH)
    assert r["counted_month_usd"] == 0.30 and r["reservations_status"] == "none"


def test_matrix_all_malformed_cases_null_sum(tmp_path):
    bad_payloads = [
        "",                                            # empty
        '{"r1": {"time": "' + NOW + '", "usd": 0.70, "st',  # cutoff JSON
        '[1, 2]',                                      # not an object
        json.dumps({"r1": {"time": NOW, "usd": 0.70}}) and json.dumps({"r2": {"usd": 0.70, "time": NOW}, "r1": {"time": NOW}}),  # missing usd then missing time... covered below
        json.dumps({"r1": {"time": NOW, "usd": "lots"}}),   # text usd
        json.dumps({"r1": {"time": NOW, "usd": True}}),     # bool usd
        json.dumps({"r1": {"time": NOW, "usd": -0.5}}),     # negative
        json.dumps({"r1": {"time": "not-a-time", "usd": 0.5}}),  # invalid ISO time
        json.dumps({"r1": {"time": NOW, "usd": 0.70}, "r2": {"time": NOW, "usd": float("nan")}}).replace("NaN", "NaN"),  # NaN (json allows by default)
    ]
    for i, payload in enumerate(bad_payloads):
        d = tmp_path / f"case{i}"; d.mkdir()
        res(d, None) if False else (d / "usage.jsonl.reserved.json").write_text(payload)
        base_log(d)
        r = collect_usage(d / "usage.jsonl", month=MONTH)
        assert r["reserved_usd"] is None, f"case {i} must null the sum"
        assert r["reservations_status"] == "DO_NOT_KNOW", f"case {i}"
        assert r["counted_month_usd"] is None, f"case {i}"
    # valid .70 followed by a bad entry: whole sum null, never partial
    d = tmp_path / "partial"; d.mkdir()
    (d / "usage.jsonl.reserved.json").write_text(
        json.dumps({"good": r_entry(0.70), "bad": {"time": NOW, "usd": "x"}}))
    base_log(d)
    r = collect_usage(d / "usage.jsonl", month=MONTH)
    assert r["reserved_usd"] is None and r["counted_month_usd"] is None


def test_actual_020_estimate_080_no_cap_pinned_cap(tmp_path):
    # pinned rule: max of PROVIDED cost/cap; estimate only when neither provided
    log = tmp_path / "usage.jsonl"
    log.write_text(json.dumps({"time": NOW, "program": "shotlist-maker", "event": "call_done",
                               "intent_id": "x", "cost_usd": 0.20, "estimated_cost_usd": 0.80,
                               "cost_status": "actual__price_known"}) + "\n")
    r = collect_usage(log, month=MONTH)
    assert r["cap_charge_usd"] == 0.20 and r["counted_month_usd"] == 0.20


def test_no_writes_no_lock_no_item_names(tmp_path):
    res(tmp_path, {"r1": r_entry(0.50)})
    log = base_log(tmp_path)
    rpath = tmp_path / "usage.jsonl.reserved.json"
    before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.iterdir()}
    r = collect_usage(log, month=MONTH)
    after = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.iterdir()}
    assert before == after, "collect_usage must not write or touch timestamps"
    assert not (tmp_path / "usage.jsonl.lock").exists()
    blob = json.dumps(r, default=str) + to_html({"generated": "now", "notes": [], "usage": r,
                                                "recordings": None, "shotlists": []})
    assert "SECRET-SONG-NAME" not in blob
    assert "item" not in json.dumps(r, default=str).lower()


def test_known_actual_no_estimate_still_ok(tmp_path):
    log = tmp_path / "usage.jsonl"
    log.write_text(json.dumps({"time": NOW, "program": "draft-stills", "event": "image_call_done",
                               "intent_id": "x", "cost_usd": 0.30, "cap_charge_usd": 0.40,
                               "cost_status": "actual__price_known"}) + "\n")
    r = collect_usage(log, month=MONTH)
    assert r["status"] == "ok" and r["counted_month_usd"] == 0.40
