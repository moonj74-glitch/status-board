"""Reserve-accounting characterization tests (Vibe, status-board candidate branch).
Synthetic fixtures built from the pinned source schemas: draft-stills d21556e
(ledger.py/usage.jsonl rows), shotlist-maker b42be5e (creditcore.py), sync-pitch-kit
6dc1f78. No real ledger, no pricing assumptions. Run with pytest or the harness."""
import json
from pathlib import Path
from status_board.usage import collect_usage

M = "2026-12"


def _log(tmp_path, rows, reserved=None):
    log = tmp_path / "usage.jsonl"
    log.write_text("".join(json.dumps(r) + "\n" for r in rows))
    if reserved is not None:
        (tmp_path / "usage.jsonl.reserved.json").write_text(json.dumps(reserved))
    return log


def _intent(prog, iid, cost, cap, est=None, when="2026-12-20T10:00:00", status="pending__call_intent", event="call_intent"):
    r = {"time": when, "program": prog, "event": event, "intent_id": iid,
         "cost_usd": cost, "cap_charge_usd": cap, "cost_status": status}
    if est is not None:
        r["estimated_cost_usd"] = est
    return r


def test_queue7_repro_displayed_vs_effective_cap(tmp_path):
    # one logged pending intent ($0.70) + one live reserve ($0.70) -> effective $1.40
    log = _log(tmp_path, [_intent("shotlist-maker", "i1", None, 0.70, est=0.70)],
               reserved={"rid9": {"time": "2026-12-20T10:02:00", "program": "sync-pitch-kit",
                                  "item": "cue", "usd": 0.70, "state": "running"}})
    r = collect_usage(log, month=M)
    assert r["cap_charge_usd"] == 0.70                       # what was displayed before
    assert r["outstanding_reserves_usd"] == 0.70
    assert r["outstanding_reserves_entries"] == 1
    assert r["reserved_file_status"] == "ok"
    assert r["effective_cap_charge_usd"] == 1.40            # effective cap per pinned sources


def test_settlement_no_double_count(tmp_path):
    # intent then completion: latest row per intent wins; reserve released on settlement
    log = _log(tmp_path,
               [_intent("draft-stills", "a", None, 0.25, est=0.25),
                _intent("draft-stills", "a", 0.31, 0.31, when="2026-12-20T10:05:00",
                        status="actual__price_known", event="image_call_done")],
               reserved={})  # settled: rid removed
    r = collect_usage(log, month=M)
    assert r["by_program"]["draft-stills"]["cap_charge_usd"] == 0.31  # not 0.25+0.31
    assert r["outstanding_reserves_usd"] == 0.0
    assert r["effective_cap_charge_usd"] == 0.31


def test_never_finished_intent_counts_at_reserve(tmp_path):
    log = _log(tmp_path, [_intent("sync-pitch-kit", "b", None, 0.25, est=0.25)],
               reserved={"b": {"time": "2026-12-20T10:01:00", "program": "sync-pitch-kit",
                               "item": "x", "usd": 0.25, "state": "cost unknown"}})
    r = collect_usage(log, month=M)
    # logged intent counts 0.25; the held reservation is reported separately, not invented away
    assert r["by_program"]["sync-pitch-kit"]["cap_charge_usd"] == 0.25
    assert r["outstanding_reserves_usd"] == 0.25
    # NOTE for Claude's spec: a held reservation whose intent row is also in the log is a
    # potential double count; the pinned sources avoid it by not duplicating own intents.


def test_malformed_reserved_file_fails_closed(tmp_path):
    log = _log(tmp_path, [_intent("shotlist-maker", "i1", None, 0.70, est=0.70)],
               reserved=None)
    (tmp_path / "usage.jsonl.reserved.json").write_text('{"rid9": {"usd": "lots", "time": 5}}')
    r = collect_usage(log, month=M)
    assert r["reserved_file_status"] == "unreadable"
    assert r["status"] == "RECONCILIATION_REQUIRED__RESERVES_DO_NOT_KNOW"
    assert r["outstanding_reserves_usd"] is None  # damaged -> null, no invented numbers
    assert r["cap_charge_usd"] == 0.70           # valid log rows still counted


def test_missing_reserved_file_is_ok(tmp_path):
    log = _log(tmp_path, [_intent("shotlist-maker", "i1", 0.30, 0.40, est=0.40,
                                 status="actual__price_known", event="call_done")])
    r = collect_usage(log, month=M)
    assert r["reserved_file_status"] == "missing"
    assert r["outstanding_reserves_usd"] == 0.0 and r["status"] == "ok"


def test_known_actual_without_estimate_no_false_warning(tmp_path):
    log = _log(tmp_path, [{"time": "2026-12-20T11:00:00", "program": "draft-stills",
                           "event": "image_call_done", "intent_id": "x", "cost_usd": 0.30,
                           "cap_charge_usd": 0.40, "cost_status": "actual__price_known"}])
    r = collect_usage(log, month=M)
    assert r["status"] == "ok" and r["by_program"]["draft-stills"]["status"] == "ok"
    assert r["by_program"]["draft-stills"]["missing_estimate_entries"] == 1  # counted, not a warning


def test_prior_month_rows_not_in_current_reserves(tmp_path):
    log = _log(tmp_path, [_intent("shotlist-maker", "old", None, 0.50, est=0.50, when="2026-11-30T23:00:00")],
               reserved={"r1": {"time": "2026-11-30T23:00:00", "program": "sync-pitch-kit",
                                 "item": "old", "usd": 0.90, "state": "cost unknown"},
                         "r2": {"time": "2026-12-01T00:10:00", "program": "sync-pitch-kit",
                                "item": "new", "usd": 0.20, "state": "running"}})
    r = collect_usage(log, month=M)
    assert r["outstanding_reserves_usd"] == 0.20      # prior-month reserve not counted this month
    assert r["outstanding_reserves_entries"] == 1
    assert r["prior_unresolved_entries"] >= 1        # prior unresolved intent still flagged
    assert r["cap_charge_usd"] == 0.0                # prior-month row not in current cap
