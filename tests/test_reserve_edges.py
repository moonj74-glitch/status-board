"""Edge-case regressions for the reserve spec (Vibe Code, status-board candidate).
Queue-8 verified cases: per-program USD sums, prior-month-only => none, future
timestamps not stale, damaged ledger rows null the counted total. Synthetic only."""
import datetime as dt
import json
from pathlib import Path

from status_board.usage import collect_usage

MONTH = dt.date.today().strftime("%Y-%m")
NOW = dt.datetime.now().isoformat(timespec="seconds")
FUTURE = (dt.datetime.now() + dt.timedelta(minutes=10)).isoformat(timespec="seconds")
OLD = (dt.datetime.now() - dt.timedelta(minutes=45)).isoformat(timespec="seconds")
PRIOR = (dt.date.today().replace(day=1) - dt.timedelta(days=1)).strftime("%Y-%m") + "-15T10:00:00"


def _log(tmp_path, rows):
    log = tmp_path / "usage.jsonl"
    log.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return log


def _row(cost=0.20, cap=0.30, prog="shotlist-maker", iid="e1", est=None, **kw):
    r = {"time": NOW, "program": prog, "event": "call_done", "intent_id": iid,
         "cost_usd": cost, "cap_charge_usd": cap, "cost_status": "actual__price_known"}
    if est is not None:
        r["estimated_cost_usd"] = est
    r.update(kw)
    return r


def _res(tmp_path, entries):
    (tmp_path / "usage.jsonl.reserved.json").write_text(json.dumps(entries))


def _rentry(usd, state="running", prog="sync-pitch-kit", time=None):
    return {"time": time or NOW, "program": prog, "item": "SECRET-NAME", "usd": usd, "state": state}


def test_by_program_sums_dollars_not_counts(tmp_path):
    _res(tmp_path, {"r1": _rentry(0.70, prog="sync-pitch-kit")})
    r = collect_usage(_log(tmp_path, [_row()]), month=MONTH)
    assert r["reserved_by_program"] == {"sync-pitch-kit": 0.70}
    assert r["counted_month_usd"] == 0.30 + 0.70  # max(provided cost/cap)=0.30 + reserve


def test_damaged_reserve_file_has_no_partial_by_program(tmp_path):
    _res(tmp_path, {"good": _rentry(0.70), "bad": {"time": NOW, "usd": "x"}})
    r = collect_usage(_log(tmp_path, [_row()]), month=MONTH)
    assert r["reserved_usd"] is None and r["counted_month_usd"] is None
    assert r["reserved_by_program"] == {}
    blob = json.dumps(r, default=str)
    assert "SECRET-NAME" not in blob


def test_prior_month_only_reserve_is_none(tmp_path):
    _res(tmp_path, {"r1": _rentry(0.50, time=PRIOR)})
    r = collect_usage(_log(tmp_path, [_row()]), month=MONTH)
    assert r["reservations_status"] == "none"      # selected month decides
    assert r["reserved_entries"] == 0
    assert r["reserved_usd"] == 0.0
    assert r["counted_month_usd"] == 0.30


def test_future_timestamp_is_not_stale(tmp_path):
    _res(tmp_path, {"r1": _rentry(0.50, time=FUTURE)})
    r = collect_usage(_log(tmp_path, [_row()]), month=MONTH)
    assert r["reserved_left_over_entries"] == 0
    assert r["reservations_status"] == "in_progress"
    assert r["counted_month_usd"] == 0.30 + 0.50


def test_old_running_is_stale_without_abs(tmp_path):
    _res(tmp_path, {"r1": _rentry(0.50, time=OLD)})
    r = collect_usage(_log(tmp_path, [_row()]), month=MONTH)
    assert r["reserved_left_over_entries"] == 1
    assert r["reservations_status"] == "RECONCILIATION_REQUIRED"


def test_malformed_log_row_nulls_counted_not_partial(tmp_path):
    log = tmp_path / "usage.jsonl"
    log.write_text(json.dumps(_row()) + "\n" + '{"broken": true\n')
    r = collect_usage(log, month=MONTH)
    assert r["unreadable_entries"] == 1
    assert r["counted_month_usd"] is None          # never the known .20 partial
    assert r["cap_charge_usd"] == 0.30             # legacy known-subset kept for diagnostics
    assert r["status"] == "RECONCILIATION_REQUIRED"


def test_malformed_provided_cap_nulls_counted_despite_valid_actual(tmp_path):
    row = _row(cost=0.20, cap="lots")
    r = collect_usage(_log(tmp_path, [row]), month=MONTH)
    assert r["pricing_damaged_entries"] == 1
    assert r["counted_month_usd"] is None


def test_malformed_provided_cost_nulls_counted_despite_valid_cap(tmp_path):
    row = _row(cost="lots", cap=0.40)
    r = collect_usage(_log(tmp_path, [row]), month=MONTH)
    assert r["pricing_damaged_entries"] == 1
    assert r["counted_month_usd"] is None


def test_null_cost_field_is_not_damage(tmp_path):
    # JSON null cost = not provided (pinned semantics); cap still prices the row
    row = _row(cost=None, cap=0.40, est=0.40)
    row["cost_status"] = "pending__call_intent"
    r = collect_usage(_log(tmp_path, [row]), month=MONTH)
    assert r["pricing_damaged_entries"] == 0
    assert r["counted_month_usd"] == 0.40


def test_log_read_error_never_a_complete_total(tmp_path):
    log = _log(tmp_path, [_row()])
    real_read_text = Path.read_text

    def denied(self, *a, **kw):
        if self.name == "usage.jsonl":
            raise PermissionError("synthetic denial")
        return real_read_text(self, *a, **kw)

    Path.read_text = denied
    try:
        r = collect_usage(log, month=MONTH)
    finally:
        Path.read_text = real_read_text
    assert r["usage_log_read_error"] is True
    assert r["usage_log_missing"] is False        # not misreported as simply missing
    assert r["counted_month_usd"] is None
    assert r["status"] == "USAGE_LOG_UNREADABLE__DO_NOT_KNOW"


def test_reserved_read_error_nulls_counted(tmp_path):
    _res(tmp_path, {"r1": _rentry(0.50)})
    log = _log(tmp_path, [_row()])
    real_read_text = Path.read_text

    def denied(self, *a, **kw):
        if self.name.endswith(".reserved.json"):
            raise PermissionError("synthetic denial")
        return real_read_text(self, *a, **kw)

    Path.read_text = denied
    try:
        r = collect_usage(log, month=MONTH)
    finally:
        Path.read_text = real_read_text
    assert r["reservations_status"] == "DO_NOT_KNOW"
    assert r["reserved_usd"] is None
    assert r["counted_month_usd"] is None


def test_reserve_snapshot_read_before_log_during_settlement(tmp_path):
    # settlement writes the log first, then drops the reserve: reading the reserve
    # FIRST can transiently overcount, never undercount. Simulate a settlement
    # landing between the two reads and pin the observed read order.
    log = _log(tmp_path, [_row(cost=0.30, cap=0.30)])
    _res(tmp_path, {"r1": _rentry(0.70)})
    rpath = tmp_path / "usage.jsonl.reserved.json"
    order = []
    settled = False
    real_read_text = Path.read_text

    def racing_read(self, *a, **kw):
        nonlocal settled
        text = real_read_text(self, *a, **kw)
        order.append(self.name)
        if not settled:
            settled = True
            with open(log, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(_row(cost=0.70, cap=0.70, iid="e2")) + "\n")
            rpath.write_text("{}", encoding="utf-8")
        return text

    Path.read_text = racing_read
    try:
        r = collect_usage(log, month=MONTH)
    finally:
        Path.read_text = real_read_text
    assert order[0] == "usage.jsonl.reserved.json"  # reserve-first snapshot order
    assert r["counted_month_usd"] is not None and r["counted_month_usd"] >= 1.0  # never undercounts


def test_combined_cap_plus_reserve_overflow_null_and_flagged(tmp_path):
    # two individually finite 1e308 amounts: combined sum is inf -> null count,
    # truthful overflow flag, reconciliation status, strict-JSON safe
    _res(tmp_path, {"r1": _rentry(1e308)})
    r = collect_usage(_log(tmp_path, [_row(cost=1e308, cap=1e308)]), month=MONTH)
    assert r["counted_month_usd"] is None
    assert r["counted_overflow"] is True
    assert r["effective_cap_charge_usd"] is None
    assert r["effective_cap_charge_overflow"] is True
    assert r["status"] == "RECONCILIATION_REQUIRED__UNREPRESENTABLE_TOTAL"
    json.dumps(r, allow_nan=False)  # must not raise: no inf/NaN in output


def test_no_writes_no_lock_bytes_invariant(tmp_path):
    _res(tmp_path, {"r1": _rentry(0.50)})
    log = _log(tmp_path, [_row()])
    before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.iterdir()}
    r = collect_usage(log, month=MONTH)
    after = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.iterdir()}
    assert before == after
    assert not (tmp_path / "usage.jsonl.lock").exists()
    assert r["counted_month_usd"] == 0.30 + 0.50


def test_compact_date_log_row_is_refused_not_coerced(tmp_path):
    # "20261221" parses as a date in lenient ISO readers; the strict contract refuses it
    log = _log(tmp_path, [_row(time="20261221", iid="c1", cost=1.0)])
    r = collect_usage(log, month=MONTH)
    assert r["unreadable_entries"] == 1
    assert r["counted_month_usd"] is None
    assert r["status"] == "RECONCILIATION_REQUIRED"


def test_numeric_date_log_row_is_refused_not_coerced(tmp_path):
    log = _log(tmp_path, [_row(time=1766300000, iid="c2", cost=1.0)])
    r = collect_usage(log, month=MONTH)
    assert r["unreadable_entries"] == 1
    assert r["counted_month_usd"] is None


def test_compact_date_reserve_is_refused_not_coerced(tmp_path):
    _res(tmp_path, {"r1": _rentry(0.70, time="20261221")})
    r = collect_usage(_log(tmp_path, [_row()]), month=MONTH)
    assert r["reserved_usd"] is None
    assert r["reservations_status"] == "DO_NOT_KNOW"
    assert r["counted_month_usd"] is None


def test_numeric_date_reserve_is_refused(tmp_path):
    _res(tmp_path, {"r1": _rentry(0.70, time=1766300000)})
    r = collect_usage(_log(tmp_path, [_row()]), month=MONTH)
    assert r["reserved_usd"] is None and r["counted_month_usd"] is None


def test_valid_iso_with_timezone_still_counts(tmp_path):
    _res(tmp_path, {"r1": _rentry(0.70, time=f"{MONTH}-15T10:00:00+05:00")})
    r = collect_usage(_log(tmp_path, [_row(time=f"{MONTH}-15T09:00:00Z")]), month=MONTH)
    assert r["counted_month_usd"] == 0.30 + 0.70
    assert r["status"] == "RECONCILIATION_REQUIRED" or r["reservations_status"] == "in_progress"
