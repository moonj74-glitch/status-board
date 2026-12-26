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
    if bucket[key] is None:
        return  # already past what a number can hold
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


def _parse(text):
    """JSON, or ValueError. Text nested thousands deep makes the parser give up with a different error."""
    try:
        return json.loads(text)
    except RecursionError:
        raise ValueError("nested too deeply to read") from None


def _time(value):
    """Strict actual-date validation, the same contract the paid checkers use:
    only a real ISO string whose own month prefix agrees with the parsed date
    counts. Compact ("20261221"), numeric and otherwise malformed dates are
    refused (None), so their month is never assigned by coercion."""
    if not isinstance(value, str):
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, TypeError, OverflowError):
        return None
    if parsed.year < 2000:  # older than any paid call: the date is wrong
        return None
    month = parsed.strftime("%Y-%m")
    return parsed if value[:7] == month else None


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
    """Pinned-source rule (draft-stills d21556e ledger.shared_month / shotlist-maker
    b42be5e creditcore._charge): max of the PROVIDED cost_usd/cap_charge_usd; the
    estimate counts only when neither is provided. Latest intent row wins (caller)."""
    actual = _number(row.get("cost_usd"))
    estimate = _estimate(row)
    cost_status = str(row.get("cost_status") or "").lower()
    actual_unknown = (actual is None or "unknown" in cost_status
                      or "unpriced" in cost_status
                      or (program == "draft-stills" and actual is not None and actual <= 0))
    # A cost labelled unknown still counts here at whatever amount was written: the paid programs count it too, and
    # leaving it out would show less than they do. "actual_unknown" only decides what is reported as actual spend.
    # The one exception: Draft Stills' old $0.00 means it knew no price, so it is not an amount.
    no_price = program == "draft-stills" and actual is not None and actual <= 0
    provided = [_number(row.get("cap_charge_usd")), None if no_price else actual]
    provided = [v for v in provided if v is not None]
    candidates = provided if provided else ([] if estimate is None else [estimate])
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
    pricing_damaged = 0
    import time as _time_mod

    def _read_only(target, errors="replace"):
        """Read-only read with ~2s OSError retry (Windows swap races). Never writes.

        Returns (text, outcome): text on success; outcome 'missing' only on genuine
        FileNotFoundError, 'unreadable' on any other failure. Path.exists() is not
        trusted: it can report False on access denial, hiding a real read failure."""
        deadline = _time_mod.monotonic() + 2.0
        while True:
            try:
                return target.read_text(encoding="utf-8", errors=errors), None
            except FileNotFoundError:
                return None, "missing"
            except UnicodeDecodeError:
                return None, "unreadable"
            except OSError:
                if _time_mod.monotonic() >= deadline:
                    return None, "unreadable"
                _time_mod.sleep(0.05)

    # ---- Reservations: '<log>.reserved.json', read BEFORE the log (settlement writes
    # the log first, then drops the reserve, so reserve-first can transiently overcount,
    # never undercount). Read-only: no lock taken, nothing written/repaired/deleted.
    # Counts even when the usage log itself is missing. Contract per Claude's spec as
    # tested with draft-stills d21556e, shotlist-maker b42be5e, sync-pitch-kit 6dc1f78.
    reserved_path = path.with_name(path.name + ".reserved.json")
    reserved_usd = 0.0            # null when damaged - never a partial sum
    reserved_entries = 0
    reserved_unknown_entries = 0  # state "cost unknown"
    reserved_left_over_entries = 0  # state "running" older than 30 minutes
    reserved_by_program = {}
    reservations_status = "none"  # none | in_progress | RECONCILIATION_REQUIRED | DO_NOT_KNOW
    reserved_overflow = False
    reserved_raw = None
    # strict: no program writes broken text there, so if it is broken something else changed the file
    reserved_raw, reserved_outcome = _read_only(reserved_path, errors="strict")
    if reserved_outcome == "missing":
        pass  # genuinely missing reservations file => zero set aside, status "none"
    elif reserved_outcome == "unreadable":
        reservations_status = "DO_NOT_KNOW"
        reserved_usd = None
    else:
        data = None
        try:
            data = _parse(reserved_raw)
            if not isinstance(data, dict):
                raise ValueError("not an object")
            total = 0.0
            entries = 0
            unknown = 0
            leftover = 0
            by_prog = {}
            for rid, entry in data.items():
                if not isinstance(entry, dict):
                    raise ValueError("entry")
                usd = _number(entry.get("usd"))
                parsed = _time(entry.get("time"))
                if usd is None or parsed is None:
                    raise ValueError("bad usd/time")  # bool/text/negative/NaN/nonfinite/compact/numeric/ISO-invalid
                state = str(entry.get("state") or "")
                prog = str(entry.get("program") or "?")
                # item/song names are deliberately never read into the report
                if parsed.strftime("%Y-%m") == month:
                    total += usd
                    if not math.isfinite(total):
                        reserved_overflow = True
                        raise ValueError("overflow")
                    entries += 1
                    by_prog[prog] = by_prog.get(prog, 0.0) + usd  # USD per program, not entry counts
                    if state == "cost unknown":
                        unknown += 1
                    elif state == "running":
                        # only past events can be stale; future timestamps stay in_progress
                        age = (dt.datetime.now(parsed.tzinfo) - parsed).total_seconds()
                        if age > 30 * 60:
                            leftover += 1
            reserved_usd = total
            reserved_entries = entries
            reserved_unknown_entries = unknown
            reserved_left_over_entries = leftover
            reserved_by_program = by_prog
            if entries == 0:
                reservations_status = "none"  # selected month decides; prior-month-only => none
            elif unknown or leftover:
                reservations_status = "RECONCILIATION_REQUIRED"
            else:
                reservations_status = "in_progress"
        except (ValueError, TypeError, json.JSONDecodeError):
            # empty, cutoff JSON, not an object, missing usd/time, bad usd/time:
            # the WHOLE sum is null, never a partial sum
            reserved_usd = None
            reservations_status = "DO_NOT_KNOW"
            reserved_entries = len(data) if isinstance(data, dict) else 0
            reserved_by_program = {}  # no partial/misleading per-program figures on damage
    # ---- Usage log: read AFTER the reserved snapshot (see reserve-first contract above).
    log_raw, log_outcome = _read_only(path)
    log_missing = log_outcome == "missing"
    log_read_error = log_outcome == "unreadable"
    if log_raw is not None:
        # A record ends at a real line end only: splitlines() would also cut a title at a pasted U+2028 or U+0085.
        for index, raw in enumerate(log_raw.split("\n")):
            if not raw.strip():
                continue
            try:
                row = _parse(raw)
                if not isinstance(row, dict):
                    raise ValueError("not an object")
            except ValueError:
                unreadable += 1
                continue
            parsed = _time(row.get("time"))
            if parsed is None:
                unreadable += 1
                continue
            # a PROVIDED cost/cap field that cannot be priced makes the row unpriceable
            # for the pinned tools even when another field is usable -> counted total null
            for key in ("cost_usd", "cap_charge_usd"):
                if key in row and row[key] is not None and _number(row[key]) is None:
                    pricing_damaged += 1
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
        "pricing_damaged_entries": pricing_damaged,
        "usage_log_missing": log_missing,
        "usage_log_read_error": log_read_error,
        # spec fields (Claude reserve-accounting spec): canonical names
        "reserved_usd": reserved_usd,
        "reserved_entries": reserved_entries,
        "reserved_unknown_entries": reserved_unknown_entries,
        "reserved_left_over_entries": reserved_left_over_entries,
        "reserved_by_program": dict(sorted(reserved_by_program.items())),
        "reservations_status": reservations_status,
        "reserved_overflow": reserved_overflow,
        # a7816d9-era aliases kept for compatibility
        "outstanding_reserves_usd": reserved_usd,
        "outstanding_reserves_entries": reserved_entries,
        "reserved_file_status": {"none": "missing", "DO_NOT_KNOW": "unreadable"}.get(reservations_status, "ok"),
        "by_program": dict(sorted(by_prog.items())),
        "scope": "SHARED_LOG_ONLY__NOT_SYSTEM_WIDE",
        "system_wide": False,
    }
    # counted_month_usd is null whenever ANY ledger entry cannot be parsed/priced
    # (unreadable row, malformed provided cost/cap, unpriceable row) or any reserve
    # is damaged/unreadable, or the log itself was unreadable - never a partial sum.
    # The combined log+reserve sum must also stay finite: two individually finite
    # 1e308 amounts overflow to inf, which is null + flagged, never emitted (strict JSON).
    counted_overflow = bool(_cap_ovf or reserved_overflow)
    if (counted_overflow or reserved_usd is None or log_read_error
            or unreadable or pricing_damaged or result["unknown_cap_entries"]):
        _counted = None
    else:
        _combined = _cap_total + (reserved_usd or 0.0)
        if math.isfinite(_combined):
            _counted = _combined
        else:
            _counted = None
            counted_overflow = True
    result["counted_month_usd"] = _counted  # exact pinned-reconciled counted figure (null if unknown)
    result["counted_overflow"] = counted_overflow  # genuine numeric overflow only, not damage
    result["effective_cap_charge_usd"] = _counted
    result["effective_cap_charge_overflow"] = counted_overflow
    result["actual_total_usd"] = (None if (log_missing or log_read_error or result["unknown_actual_entries"]
                                    or result["prior_unknown_actual_entries"]) else result["actual_usd"])
    result["actual_spend_status"] = (
        "DO_NOT_KNOW__USAGE_LOG_NOT_READ" if log_missing or log_read_error
        else "UNREPRESENTABLE__ACTUAL_OVERFLOW" if result["actual_usd_overflow"]
        else "REPORTED_SUBSET__ACTUAL_TOTAL_DO_NOT_KNOW" if result["unknown_actual_entries"]
        else "CURRENT_MONTH_REPORTED__PRIOR_ACTUAL_DO_NOT_KNOW" if result["prior_unknown_actual_entries"]
        else "REPORTED_NUMERIC_TOTAL__NOT_PROVIDER_VERIFIED")
    result["total_usd_status"] = (
        "DO_NOT_KNOW__USAGE_LOG_NOT_READ" if log_missing or log_read_error
        else "UNREPRESENTABLE__CAP_OVERFLOW" if result["cap_charge_overflow"]
        else "KNOWN_SUBSET__UNKNOWN_CAP_ENTRIES" if result["unknown_cap_entries"]
        else "NUMERIC_CAP_CHARGE_TOTAL__SHARED_LOG_ONLY")
    result["status"] = ("RECONCILIATION_REQUIRED__UNREPRESENTABLE_TOTAL" if (
                            result["cap_charge_overflow"] or result["actual_usd_overflow"]
                            or result["estimated_usd_overflow"] or result["prior_unresolved_cap_charge_overflow"]
                            or counted_overflow)
                        else "USAGE_LOG_UNREADABLE__DO_NOT_KNOW" if log_read_error
                        else "USAGE_LOG_MISSING__DO_NOT_KNOW" if log_missing
                        else "RECONCILIATION_REQUIRED__RESERVES_DO_NOT_KNOW" if reservations_status == "DO_NOT_KNOW"
                        else "RECONCILIATION_REQUIRED" if (result["unknown_cap_entries"]
                         or result["unknown_actual_entries"]
                         or result["unreadable_entries"] or pricing_damaged or result["prior_unresolved_entries"]
                         or reservations_status in ("RECONCILIATION_REQUIRED",)) else "ok")
    return result
