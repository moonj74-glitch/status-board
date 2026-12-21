"""Shared-log usage accounting. Unknown cost is never coerced to zero.

Author: Vibe Computer Code. Read-only; no API calls. This is deliberately not a
system-wide budget view: separate ledgers and non-participating reservations are
outside this file and remain labeled open.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import re
from pathlib import Path


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        result = float(value)
    except (OverflowError, ValueError):
        return None  # e.g. int 10**400: oversized, never aborts collection
    return result if math.isfinite(result) and result >= 0 else None


def _add(bucket, key, value):
    """Overflow-safe accumulate: keeps the schema key, sets it to None and raises a
    <key>_overflow flag instead of emitting inf (noncompliant JSON)."""
    total = bucket[key] + value
    if not math.isfinite(total):
        bucket[key] = None
        bucket[key + "_overflow"] = True
    else:
        bucket[key] = total


def _sum(values):
    total = 0.0
    for v in values:
        if v is None:
            return None, True
        total += v
        if not math.isfinite(total):
            return None, True
    return total, False


def _time(value):
    try:
        parsed = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
    return parsed if parsed.year >= 1 else None


_LEGACY_ESTIMATE = re.compile(
    r"^ESTIMATE \$([0-9]+(?:\.[0-9]+)?)(?:\s+\(model price DO NOT KNOW[^)]*\))?$"
)


def _estimate(row):
    """Read structured estimates, or only the exact documented legacy format."""
    structured = _number(row.get("estimated_cost_usd"))
    if structured is not None:
        return structured
    match = _LEGACY_ESTIMATE.fullmatch(str(row.get("cost_basis") or ""))
    if not match:
        return None
    value = float(match.group(1))
    return value if math.isfinite(value) and value > 0 else None


def empty_program():
    return {"calls": 0, "usd": 0.0, "actual_usd": 0.0, "estimated_usd": 0.0,
            "cap_charge_usd": 0.0, "unknown_cap_entries": 0,
            "unknown_actual_entries": 0, "missing_estimate_entries": 0,
            "legacy_entries": 0, "prior_unresolved_entries": 0,
            "prior_unresolved_cap_charge_usd": 0.0,
            "prior_unknown_cap_entries": 0, "prior_unknown_actual_entries": 0,
            "status": "NO_CALLS"}


def _status(b):
    if any(b.get(k) for k in ("actual_usd_overflow", "estimated_usd_overflow",
                             "cap_charge_usd_overflow", "prior_unresolved_cap_charge_usd_overflow")):
        return "RECONCILIATION_REQUIRED__UNREPRESENTABLE_TOTAL"
    return ("RECONCILIATION_REQUIRED" if (b["unknown_cap_entries"]
            or b["unknown_actual_entries"]
            or b["prior_unresolved_entries"]) else "ok")


def _charge_candidates(row, program):
    actual = _number(row.get("cost_usd"))
    estimate = _estimate(row)
    cost_status = str(row.get("cost_status") or "").lower()
    actual_unknown = (actual is None or "unknown" in cost_status
                      or "unpriced" in cost_status
                      or (program == "draft-stills" and actual is not None and actual <= 0))
    reserves = [_number(row.get(key)) for key in ("cap_charge_usd", "reserved_cost_usd")]
    reserves = [value for value in reserves if value is not None]
    candidates = ([] if actual_unknown else [actual]) + ([] if estimate is None else [estimate]) + reserves
    return actual, estimate, actual_unknown, candidates


def collect_usage(usage_log, month: str = None) -> dict:
    """Account latest rows per intent in one shared JSONL log for one month.

    `total_usd`/`cap_charge_usd` are the numeric known subset of maximum
    actual/estimate/reserve charges. Unknown entries remain counted and force
    RECONCILIATION_REQUIRED. Actual and estimated totals are separate and are
    never added together.
    """
    month = month or dt.date.today().strftime("%Y-%m")
    path = Path(usage_log)
    parsed_rows = []
    unreadable = 0
    raw_current = 0
    log_missing = not path.exists()
    # Live outstanding reserves: '<log>.reserved.json' beside the shared log holds what
    # calls still running (or whose cost never came back) could still cost. Per the pinned
    # sources (draft-stills d21556e ledger.py, shotlist-maker b42be5e creditcore.py,
    # sync-pitch-kit 6dc1f78), these count against the shared month's cap. Malformed or
    # unreadable reservations fail closed - no invented numbers.
    reserved_path = path.with_name(path.name + ".reserved.json")
    reserves_usd = 0.0
    reserves_entries = 0
    reserved_file_status = "missing"
    if not log_missing and reserved_path.exists():
        try:
            raw_res = json.loads(reserved_path.read_text(encoding="utf-8", errors="replace"))
            if not isinstance(raw_res, dict):
                raise ValueError("not an object")
            for rid, entry in raw_res.items():
                usd = _number(entry.get("usd")) if isinstance(entry, dict) else None
                when = entry.get("time") if isinstance(entry, dict) else None
                if usd is None or not isinstance(when, str):
                    raise ValueError("bad reservation")
                if when.startswith(month):
                    reserves_usd += usd
                    reserves_entries += 1
            reserved_file_status = "ok"
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            reserved_file_status = "unreadable"
    if not log_missing:
        for index, raw in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines()):
            if not raw.strip():
                continue
            try:
                row = json.loads(raw)
                if not isinstance(row, dict):
                    raise ValueError("not an object")
            except (json.JSONDecodeError, ValueError):
                unreadable += 1
                continue
            parsed = _time(row.get("time"))
            if parsed is None:
                unreadable += 1
                continue
            parsed_rows.append((index, row, parsed))
            if parsed.strftime("%Y-%m") == month:
                raw_current += 1

    # A completion supersedes its write-ahead intent across the whole log, not
    # just within the selected month. Row keys keep legacy rows independent.
    latest = {}
    for index, row, parsed in parsed_rows:
        intent = row.get("intent_id")
        program = str(row.get("program") or "?")
        key = ((program, intent) if isinstance(intent, str) and intent.strip()
               else ("row", index))
        latest[key] = (index, row, parsed)

    by_prog = {}
    for _, row, parsed in latest.values():
        if parsed.strftime("%Y-%m") != month:
            continue
        program = str(row.get("program") or "?")
        b = by_prog.setdefault(program, empty_program())
        b["status"] = "ok"
        b["calls"] += 1
        actual, estimate, actual_unknown, candidates = _charge_candidates(row, program)
        if estimate is None:
            b["missing_estimate_entries"] += 1
        else:
            _add(b, "estimated_usd", estimate)
        if "estimated_cost_usd" not in row or "cap_charge_usd" not in row:
            b["legacy_entries"] += 1
        if actual_unknown:
            b["unknown_actual_entries"] += 1
        else:
            _add(b, "actual_usd", actual)
        if candidates:
            cap = max(candidates)
            _add(b, "cap_charge_usd", cap)
            b["usd"] = b["cap_charge_usd"]
        else:
            b["unknown_cap_entries"] += 1

    for _, row, parsed in latest.values():
        if parsed.strftime("%Y-%m") >= month:
            continue
        program = str(row.get("program") or "?")
        actual, estimate, actual_unknown, candidates = _charge_candidates(row, program)
        if not actual_unknown and candidates:
            continue
        b = by_prog.setdefault(program, empty_program())
        b["status"] = "ok"
        b["prior_unresolved_entries"] += 1
        if candidates:
            _add(b, "prior_unresolved_cap_charge_usd", max(candidates))
        else:
            b["prior_unknown_cap_entries"] += 1
        if actual_unknown:
            b["prior_unknown_actual_entries"] += 1

    for b in by_prog.values():
        b["status"] = _status(b)
    _cap_total, _cap_ovf = _sum(b["cap_charge_usd"] for b in by_prog.values())
    _act_total, _act_ovf = _sum(b["actual_usd"] for b in by_prog.values())
    _est_total, _est_ovf = _sum(b["estimated_usd"] for b in by_prog.values())
    _prior_cap_total, _prior_cap_ovf = _sum(b["prior_unresolved_cap_charge_usd"] for b in by_prog.values())
    result = {
        "month": month, "calls": sum(b["calls"] for b in by_prog.values()),
        "raw_current_entries": raw_current,
        "superseded_entries": max(0, raw_current - sum(b["calls"] for b in by_prog.values())),
        "total_usd": _cap_total,
        "cap_charge_usd": _cap_total,
        "cap_charge_overflow": _cap_ovf,
        "actual_usd": _act_total,
        "actual_usd_overflow": _act_ovf,
        "estimated_usd": _est_total,
        "estimated_usd_overflow": _est_ovf,
        "unknown_cap_entries": sum(b["unknown_cap_entries"] for b in by_prog.values()) + unreadable,
        "unknown_actual_entries": sum(b["unknown_actual_entries"] for b in by_prog.values()) + unreadable,
        "missing_estimate_entries": sum(b["missing_estimate_entries"] for b in by_prog.values()),
        "legacy_entries": sum(b["legacy_entries"] for b in by_prog.values()),
        "prior_unresolved_entries": sum(b["prior_unresolved_entries"] for b in by_prog.values()),
        "prior_unresolved_cap_charge_usd": _prior_cap_total,
        "prior_unresolved_cap_charge_overflow": _prior_cap_ovf,
        "prior_unknown_cap_entries": sum(b["prior_unknown_cap_entries"] for b in by_prog.values()),
        "prior_unknown_actual_entries": sum(b["prior_unknown_actual_entries"] for b in by_prog.values()),
        "unreadable_entries": unreadable,
        "usage_log_missing": log_missing,
        "outstanding_reserves_usd": reserves_usd,
        "outstanding_reserves_entries": reserves_entries,
        "reserved_file_status": reserved_file_status,
        "by_program": dict(sorted(by_prog.items())),
        "scope": "SHARED_LOG_ONLY__NOT_SYSTEM_WIDE",
        "system_wide": False,
    }
    _eff_cap, _eff_ovf = (None, True) if (_cap_ovf or not math.isfinite(_cap_total + reserves_usd)) else (_cap_total + reserves_usd, False)
    result["effective_cap_charge_usd"] = _eff_cap
    result["effective_cap_charge_overflow"] = _eff_ovf
    result["actual_total_usd"] = (None if (result["unknown_actual_entries"]
                                    or result["prior_unknown_actual_entries"]) else result["actual_usd"])
    result["actual_spend_status"] = (
        "UNREPRESENTABLE__ACTUAL_OVERFLOW" if result["actual_usd_overflow"]
        else "REPORTED_SUBSET__ACTUAL_TOTAL_DO_NOT_KNOW" if result["unknown_actual_entries"]
        else "CURRENT_MONTH_REPORTED__PRIOR_ACTUAL_DO_NOT_KNOW" if result["prior_unknown_actual_entries"]
        else "REPORTED_NUMERIC_TOTAL__NOT_PROVIDER_VERIFIED")
    result["total_usd_status"] = (
        "UNREPRESENTABLE__CAP_OVERFLOW" if result["cap_charge_overflow"]
        else "KNOWN_SUBSET__UNKNOWN_CAP_ENTRIES" if result["unknown_cap_entries"]
        else "NUMERIC_CAP_CHARGE_TOTAL__SHARED_LOG_ONLY")
    result["status"] = ("RECONCILIATION_REQUIRED__UNREPRESENTABLE_TOTAL" if (
                            result["cap_charge_overflow"] or result["actual_usd_overflow"]
                            or result["estimated_usd_overflow"] or result["prior_unresolved_cap_charge_overflow"])
                        else "USAGE_LOG_MISSING__DO_NOT_KNOW" if log_missing
                        else "RECONCILIATION_REQUIRED__RESERVED_FILE_UNREADABLE" if reserved_file_status == "unreadable"
                        else "RECONCILIATION_REQUIRED" if (result["unknown_cap_entries"]
                         or result["unknown_actual_entries"]
                         or result["unreadable_entries"] or result["prior_unresolved_entries"]) else "ok")
    return result
