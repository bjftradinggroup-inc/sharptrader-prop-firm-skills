#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
propfirm_engine.py - deterministic calculations for the SharpTrader Prop Firm Challenge Manager.

READ-ONLY BY CONSTRUCTION: this file never contacts SharpTrader, a broker or the network.
It takes JSON that Claude assembled from SharpTrader MCP *read* tools and from a verified
prop-firm rules profile, and it prints JSON. Python 3.9+ standard library only.

Commands (python3 propfirm_engine.py <command> --help):
  validate-profile  structural + semantic checks of a rules profile; lists every unverified rule
  day-window        the firm's current trading day (reset time / zone, DST aware)
  derive-state      rebuild balance, day-start balance, realized PnL and high-water marks from closed orders
  risk              daily / overall / trailing drawdown, buffers, open-risk projection, alert tier
  deadlines         weekend / overnight / mandatory-close / session-window / evaluation deadlines
  news-check        restricted news windows now and upcoming, per symbol; compares SharpTrader's news filter
  preflight         15 compliance checks for ONE proposed order (never an instruction to trade)
  progress          profit target, trading days, consistency rules, performance statistics
  matrix            settings compliance matrix (prop-firm rule vs SharpTrader setting)
  alerts            one alert list from the results above; missing data always becomes an UNKNOWN alert
  diff-profiles     rule changes between two profile versions + the SharpTrader settings they touch
  state-update      merge a snapshot into the rolling state (high-water marks, day-start values, alert ledger)

Every threshold named "internal" below is a monitoring choice of this system, NOT a prop-firm rule.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from datetime import datetime, timedelta, timezone, time as dtime

try:  # Python 3.9+
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None

ENGINE_VERSION = "1.0.0"
PROFILE_SCHEMA_VERSION = "1.0"

WEEKDAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
WORKDAYS = WEEKDAYS[:5]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
# list rules where "nothing recorded" must not pass as "no rule" (other_rules is a free catch-all)
LISTS_NEEDING_ANALYSIS = ("news_trading_rules", "mandatory_close_times", "trading_session_restrictions",
                          "restricted_strategies", "consistency_rules")
VERDICT_MEANING = {
    "APPROVED FOR CONSIDERATION": "APPROVED FOR CONSIDERATION means the trade passed compliance checks; it is not permission to execute.",
    "WARNING — MANUAL REVIEW REQUIRED": "No rule violation was found, but the checks marked WARN or UNKNOWN need your review before you decide.",
    "BLOCKED — RULE VIOLATION": "At least one check found that this order would break a rule or a loss limit: see the checks marked BLOCK.",
    "UNKNOWN — INSUFFICIENT DATA": "A required check could not be evaluated, so compliance cannot be judged: see the checks marked UNKNOWN.",
}

RULE_KEYS = [
    "starting_balance", "profit_target", "daily_loss_limit", "daily_loss_method",
    "daily_reset_time", "daily_reset_timezone", "maximum_loss_limit", "drawdown_type",
    "maximum_loss_method", "floating_pnl_treatment", "minimum_trading_days",
    "maximum_evaluation_duration", "evaluation_deadline", "maximum_position_size",
    "maximum_leverage", "maximum_risk_per_trade", "maximum_open_positions",
    "stop_loss_requirement", "minimum_holding_time", "weekend_holding_allowed",
    "overnight_holding_allowed", "instrument_restrictions", "expert_advisor_rules",
    "arbitrage_latency_rules", "copy_trading_rules", "hedging_rules", "inactivity_rule",
    "payout_rules", "funded_account_differences",
]
LIST_RULE_KEYS = [
    "news_trading_rules", "mandatory_close_times", "trading_session_restrictions",
    "restricted_strategies", "consistency_rules", "other_rules",
]
RULE_STATUSES = ("VERIFIED", "UNVERIFIED", "NOT_APPLICABLE")
UNVERIFIED_REASONS = ("NOT_ANALYSED", "NOT_FOUND", "AMBIGUOUS", "CONTRADICTORY", "SECONDARY_SOURCE_ONLY", "STALE", "USER_STATED")
DRAWDOWN_TYPES = ("static", "trailing_intraday_equity", "trailing_eod_balance",
                  "trailing_eod_equity", "trailing_closed_balance")
DAILY_REFERENCES = ("day_start_balance", "day_start_equity",
                    "day_start_higher_of_balance_equity", "starting_balance")
POLICIES = ("prohibited", "allowed", "conditional", "not_mentioned")

# Internal monitoring defaults. None of these is a prop-firm rule; override with --config.
DEFAULT_CONFIG = {
    "loss_allowance_thresholds_percent": [50.0, 70.0, 85.0, 95.0],
    "threshold_alerts": ["WARNING", "WARNING", "HIGH RISK", "CRITICAL"],
    "safety_buffer_percent_of_limit": 5.0,
    "safety_buffer_fixed": 0.0,
    "deadline_warning_minutes": [60, 15],
    "close_before_deadline_margin_minutes": 10,
    "news_prewarning_minutes": 30,
    "news_horizon_hours": 24,
    "stale_tick_seconds": 120,
    "preflight_warn_consumption_percent": 70.0,
    "rules_max_age_days": 7,
    "concentration_warn_percent": 60.0,
    "day_start_capture_tolerance_minutes": 10,
}

SEVERITY = {"INFO": 0, "UNKNOWN": 1, "WARNING": 2, "HIGH RISK": 3, "CRITICAL": 4}

# Which SharpTrader settings a rule change can touch (names as get_strategy_settings /
# get_strategy_instruments / get_news return them). Used by diff-profiles and matrix.
RULE_TO_SETTINGS = {
    "news_trading_rules": ["UseNewsFilter", "NewsAction", "News tab: before / after window", "News tab: enabled events"],
    "weekend_holding_allowed": ["CloseOnFriday", "CloseTime", "TimeToStopTrade", "TradingIntervals"],
    "overnight_holding_allowed": ["CloseOnMonday..CloseOnFriday", "CloseTime", "TimeToStopTrade", "TradingIntervals"],
    "mandatory_close_times": ["CloseOn<Day>", "CloseTime", "TimeToStopTrade"],
    "trading_session_restrictions": ["TimeToStartTrade", "TimeToStopTrade", "TradingIntervals"],
    "maximum_position_size": ["Lots / Lots1 / Lots2", "randomLots / maxRandomLot", "lotScaling", "LotExponent / MaxTrades"],
    "maximum_risk_per_trade": ["StopLoss", "Lots / Lots1 / Lots2", "HardSLFactor"],
    "maximum_open_positions": ["MaxTrades", "Enabled (instrument rows)"],
    "stop_loss_requirement": ["StopLoss", "SpreadSL", "HardSLFactor"],
    "minimum_holding_time": ["MinOrdLifetime", "MinTime", "OrderLifeTime"],
    "instrument_restrictions": ["Enabled (instrument rows)", "Name (instrument rows)"],
    "daily_loss_limit": ["equityManagerEnabled / maxLoss", "EnableEquityControl / MaxEquityLossPercent / MaxEquityLossValue"],
    "daily_loss_method": ["equityManagerEnabled / maxLoss"],
    "maximum_loss_limit": ["equityManagerEnabled / maxLoss", "EnableEquityControl / EquityLowBarrrier"],
    "drawdown_type": ["equityManagerEnabled / maxLoss", "EnableEquityControl / EquityLowBarrrier"],
    "restricted_strategies": ["strategy type", "allowArbitrage1 / allowArbitrage2", "FastSessionName", "MartingaleOnly / allowMartingaleOrdersArbitrage"],
    "arbitrage_latency_rules": ["strategy type", "FastSessionName", "allowArbitrage1 / allowArbitrage2", "DiffToOpen"],
    "hedging_rules": ["strategy type (lock / hedge)", "singleSession", "SlowSessionName1 / SlowSessionName2"],
    "expert_advisor_rules": ["strategy status (Running)", "autorun"],
    "daily_reset_time": ["(none - used by monitoring only)"],
    "daily_reset_timezone": ["(none - used by monitoring only)"],
    "profit_target": ["equityManagerEnabled / maxProfit"],
}


# --------------------------------------------------------------------------- helpers

def _f(x):
    """float or None (bools and NaN are not numbers here)."""
    if x is None or isinstance(x, bool):
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if math.isnan(v) or math.isinf(v):
        return None
    return v


def _r(x, n=2):
    v = _f(x)
    return None if v is None else round(v, n)


def _load(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _cfg(overrides=None):
    cfg = dict(DEFAULT_CONFIG)
    if overrides:
        cfg.update({k: v for k, v in overrides.items() if k in DEFAULT_CONFIG})
    return cfg


def _worst(alerts):
    """Highest category of a list; UNKNOWN ranks above INFO and below WARNING."""
    best = "INFO"
    for a in alerts:
        if a in SEVERITY and SEVERITY[a] > SEVERITY[best]:
            best = a
    return best


def norm_symbol(s):
    return re.sub(r"[^A-Z0-9]", "", str(s or "").upper())


def sym_match(symbol, listed):
    """True when a broker symbol (possibly with a suffix) is the listed instrument."""
    a, b = norm_symbol(symbol), norm_symbol(listed)
    if not a or not b:
        return False
    return a == b or (len(b) >= 6 and a.startswith(b))


# --------------------------------------------------------------------------- rule access

def rule(profile, key):
    r = (profile or {}).get(key)
    if isinstance(r, dict) and "status" in r:
        return r
    return {"value": None, "status": "UNVERIFIED", "unverified_reason": "NOT_ANALYSED",
            "source_ids": [], "verified_at": None, "note": "rule missing from the profile"}


def rule_value(profile, key):
    return rule(profile, key).get("value")


def rule_state(r):
    """VERIFIED | UNVERIFIED_VALUE | UNVERIFIED_NOT_FOUND | UNVERIFIED_NO_VALUE | NOT_APPLICABLE"""
    st = r.get("status")
    if st == "NOT_APPLICABLE":
        return "NOT_APPLICABLE"
    if st == "VERIFIED" and r.get("value") is not None:
        return "VERIFIED"
    if r.get("value") is not None:
        return "UNVERIFIED_VALUE"
    if r.get("unverified_reason") == "NOT_FOUND":
        return "UNVERIFIED_NOT_FOUND"
    return "UNVERIFIED_NO_VALUE"


def list_rule(profile, key):
    v = (profile or {}).get(key)
    return v if isinstance(v, list) else []


def _placeholder(entry):
    """A list entry that records the ABSENCE of a rule: the firm states it has none (NOT_APPLICABLE), or the
    official sources say nothing (UNVERIFIED with NOT_FOUND / NOT_ANALYSED)."""
    return entry.get("status") == "NOT_APPLICABLE" or (
        entry.get("status") == "UNVERIFIED" and entry.get("unverified_reason") in ("NOT_FOUND", "NOT_ANALYSED"))


def list_items(profile, key):
    """Entries that carry a rule. Placeholders are left out."""
    return [x for x in list_rule(profile, key) if isinstance(x, dict) and not _placeholder(x)]


def list_state(profile, key):
    """HAS_ITEMS | NONE_STATED (the firm states it has none) | NOT_FOUND (analysed, official sources silent) |
    NOT_ANALYSED (nothing recorded). An empty list is never read as 'the firm has no such rule'."""
    entries = [x for x in list_rule(profile, key) if isinstance(x, dict)]
    if not entries:
        return "NOT_ANALYSED"
    if list_items(profile, key):
        return "HAS_ITEMS"
    if all(x.get("status") == "NOT_APPLICABLE" for x in entries):
        return "NONE_STATED"
    if any(x.get("unverified_reason") == "NOT_ANALYSED" for x in entries):
        return "NOT_ANALYSED"
    return "NOT_FOUND"


# --------------------------------------------------------------------------- time

def parse_ts(s):
    """ISO-8601 with an explicit UTC offset (or Z). Naive timestamps are refused on purpose."""
    if isinstance(s, datetime):
        dt = s
    else:
        t = str(s).strip()
        if t.endswith("Z") or t.endswith("z"):
            t = t[:-1] + "+00:00"
        m = re.match(r"^(.*?\.\d{1,6})\d*([+-]\d{2}:?\d{2})$", t)
        if m:  # trim over-long fractions for older Pythons
            t = m.group(1) + m.group(2)
        m = re.match(r"^(.*T\d{2}:\d{2}:\d{2})\.(\d{1,6})([+-].*)$", t)
        if m:  # pad the fraction to 6 digits (Python < 3.11)
            t = "%s.%s%s" % (m.group(1), m.group(2).ljust(6, "0"), m.group(3))
        dt = datetime.fromisoformat(t)
    if dt.tzinfo is None:
        raise ValueError("timestamp %r has no UTC offset; SharpTrader times must keep their offset" % (s,))
    return dt


def get_tz(name):
    """IANA name (Europe/Prague) or a fixed offset written UTC+02:00 / GMT-5 / UTC."""
    if name is None:
        raise ValueError("timezone is missing")
    n = str(name).strip()
    if n.upper() in ("UTC", "GMT", "Z"):
        return timezone.utc
    m = re.fullmatch(r"(?:UTC|GMT)\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?", n, re.I)
    if m:
        sign = 1 if m.group(1) == "+" else -1
        delta = timedelta(hours=int(m.group(2)), minutes=int(m.group(3) or 0))
        return timezone(sign * delta, name=n)
    if ZoneInfo is None:
        raise ValueError("zoneinfo is unavailable; use a fixed offset such as UTC+02:00")
    try:
        return ZoneInfo(n)
    except Exception as exc:
        raise ValueError("unknown timezone %r (on Windows run: pip install tzdata) - %s" % (n, exc))


def parse_offset(s):
    """'+00:00' / '-05:00' / 'Z' -> fixed timezone (SharpTrader's localTime offset)."""
    if s is None:
        return timezone.utc
    t = str(s).strip()
    if t in ("Z", "z", ""):
        return timezone.utc
    m = re.fullmatch(r"([+-])(\d{2}):?(\d{2})", t)
    if not m:
        raise ValueError("bad UTC offset %r" % (s,))
    sign = 1 if m.group(1) == "+" else -1
    return timezone(sign * timedelta(hours=int(m.group(2)), minutes=int(m.group(3))))


def parse_hhmm(s):
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})(?::(\d{2}))?\s*", str(s))
    if not m:
        raise ValueError("bad time %r (expected HH:MM)" % (s,))
    h, mi, sec = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
    if h > 23 or mi > 59 or sec > 59:
        raise ValueError("bad time %r" % (s,))
    return h, mi, sec


def iso(dt):
    return None if dt is None else dt.isoformat(timespec="seconds")


def utc(dt):
    return None if dt is None else dt.astimezone(timezone.utc)


def human(t, seconds=False):
    """'Fri 4 Dec 21:45 UTC+01:00' for sentences (never for parsing). Accepts an aware datetime or an ISO string."""
    if t is None:
        return "n/a"
    try:
        dt = t if isinstance(t, datetime) else parse_ts(t)
    except (ValueError, TypeError):
        return str(t)
    off = _fmt_off(dt.utcoffset())
    clock = "%02d:%02d:%02d" % (dt.hour, dt.minute, dt.second) if seconds else "%02d:%02d" % (dt.hour, dt.minute)
    return "%s %d %s %s UTC%s" % (WEEKDAYS[dt.weekday()].title(), dt.day, MONTHS[dt.month - 1], clock, "" if off == "+00:00" else off)


def _cap(text):
    return text[:1].upper() + text[1:] if text else text


def day_window(now, reset_time, tz):
    """The firm trading day that contains `now`: (start, end), both aware, in the firm zone."""
    h, mi, sec = parse_hhmm(reset_time)
    local = now.astimezone(tz)
    start = datetime.combine(local.date(), dtime(h, mi, sec), tzinfo=tz)
    if start > now:
        start = datetime.combine(local.date() - timedelta(days=1), dtime(h, mi, sec), tzinfo=tz)
    end = datetime.combine(start.date() + timedelta(days=1), dtime(h, mi, sec), tzinfo=tz)
    return start, end


def firm_day_id(ts, reset_time, tz):
    return day_window(ts, reset_time, tz)[0].date().isoformat()


def next_weekly(now, weekday, hhmm, tz):
    """Next instant of <weekday> <hh:mm> in tz that is not earlier than now."""
    h, mi, sec = parse_hhmm(hhmm)
    local = now.astimezone(tz)
    idx = WEEKDAYS.index(weekday)
    ahead = (idx - local.weekday()) % 7
    cand = datetime.combine(local.date() + timedelta(days=ahead), dtime(h, mi, sec), tzinfo=tz)
    if cand < now:
        cand = datetime.combine(local.date() + timedelta(days=ahead + 7), dtime(h, mi, sec), tzinfo=tz)
    return cand


def next_daily(now, hhmm, tz, weekdays=None):
    h, mi, sec = parse_hhmm(hhmm)
    local = now.astimezone(tz)
    for add in range(0, 9):
        d = local.date() + timedelta(days=add)
        cand = datetime.combine(d, dtime(h, mi, sec), tzinfo=tz)
        if cand < now:
            continue
        if weekdays and WEEKDAYS[cand.weekday()] not in weekdays:
            continue
        return cand
    return None


def dst_transitions(tz, start, days=21):
    """UTC-offset changes of tz within `days` after start (hour resolution)."""
    out = []
    t = start.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
    prev = t.astimezone(tz).utcoffset()
    for _ in range(days * 24):
        t = t + timedelta(hours=1)
        cur = t.astimezone(tz).utcoffset()
        if cur != prev:
            out.append({"at_utc": iso(t), "offset_before": _fmt_off(prev), "offset_after": _fmt_off(cur)})
            prev = cur
    return out


def _fmt_off(td):
    if td is None:
        return None
    total = int(td.total_seconds() // 60)
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    return "%s%02d:%02d" % (sign, total // 60, total % 60)


def firm_clock(profile):
    """(reset_time, tz, problems) from the profile."""
    problems = []
    rt = rule_value(profile, "daily_reset_time")
    zn = rule_value(profile, "daily_reset_timezone")
    tz = None
    if rt is None:
        problems.append("daily_reset_time is not in the profile")
    else:
        try:
            parse_hhmm(rt)
        except ValueError as exc:
            problems.append(str(exc))
            rt = None
    if zn is None:
        problems.append("daily_reset_timezone is not in the profile")
    else:
        try:
            tz = get_tz(zn)
        except ValueError as exc:
            problems.append(str(exc))
    return rt, tz, problems


# --------------------------------------------------------------------------- validate-profile

def validate_profile(profile, now=None, cfg=None):
    cfg = _cfg(cfg)
    errors, warnings, unverified = [], [], []
    if not isinstance(profile, dict):
        return {"valid": False, "errors": ["profile is not a JSON object"], "warnings": [],
                "unverified": [], "manual_verification_required": True}

    for k in ("schema_version", "profile_id", "prop_firm", "challenge_type", "phase", "account_currency"):
        if not profile.get(k):
            errors.append("%s is empty" % k)
    if profile.get("schema_version") and str(profile["schema_version"]).split(".")[0] != PROFILE_SCHEMA_VERSION.split(".")[0]:
        errors.append("schema_version %r is not supported by engine %s" % (profile["schema_version"], ENGINE_VERSION))

    sources = profile.get("official_sources")
    src_ids = set()
    if not isinstance(sources, list):
        errors.append("official_sources must be a list")
        sources = []
    for i, s in enumerate(sources):
        if not isinstance(s, dict) or not s.get("id"):
            errors.append("official_sources[%d] has no id" % i)
            continue
        if s["id"] in src_ids:
            errors.append("official_sources id %r is used twice" % s["id"])
        src_ids.add(s["id"])
        if not str(s.get("url", "")).lower().startswith("https://") and s.get("type") != "support_reply":
            errors.append("official_sources[%s].url must be an https address of the firm" % s["id"])
        if not s.get("retrieved_at"):
            errors.append("official_sources[%s].retrieved_at is empty" % s["id"])
        if s.get("official") is not True:
            warnings.append("official_sources[%s] is not marked official: rules that rest only on it stay UNVERIFIED" % s["id"])

    def check_rule_obj(path, r, list_item=False):
        if not isinstance(r, dict) or "status" not in r:
            errors.append("%s must be a rule object with a status" % path)
            return
        st = r.get("status")
        if st not in RULE_STATUSES:
            errors.append("%s.status %r is not one of %s" % (path, st, ", ".join(RULE_STATUSES)))
            return
        if st == "VERIFIED":
            if r.get("value") is None and not list_item:
                errors.append("%s is VERIFIED but has no value (use NOT_APPLICABLE when the firm states it has no such rule)" % path)
            ids = r.get("source_ids") or []
            if not ids:
                errors.append("%s is VERIFIED without a source" % path)
            for sid in ids:
                if sid not in src_ids:
                    errors.append("%s cites unknown source %r" % (path, sid))
            if not r.get("verified_at"):
                errors.append("%s is VERIFIED without verified_at" % path)
        elif st == "UNVERIFIED":
            reason = r.get("unverified_reason")
            if reason not in UNVERIFIED_REASONS:
                errors.append("%s is UNVERIFIED and needs unverified_reason (%s)" % (path, ", ".join(UNVERIFIED_REASONS)))
            unverified.append({"rule": path, "reason": reason, "has_candidate_value": r.get("value") is not None,
                               "note": r.get("note")})
        elif st == "NOT_APPLICABLE":
            if not (r.get("source_ids") or []):
                warnings.append("%s is NOT_APPLICABLE without a source: cite where the firm says so" % path)

    for k in RULE_KEYS:
        if k not in profile:
            errors.append("rule %s is missing (keep the key and mark it UNVERIFIED / NOT_FOUND instead of deleting it)" % k)
        else:
            check_rule_obj(k, profile[k])
    for k in LIST_RULE_KEYS:
        if k not in profile or not isinstance(profile[k], list):
            errors.append("%s must be a list (empty list = not analysed yet)" % k)
            continue
        if not profile[k] and k in LISTS_NEEDING_ANALYSIS:
            unverified.append({"rule": k, "reason": "NOT_ANALYSED", "has_candidate_value": False,
                               "note": "list is empty: record the firm's entries, or one entry with status NOT_APPLICABLE (the firm "
                                       "states it has no such rule) or UNVERIFIED / NOT_FOUND (the official sources do not say)"})
        for i, item in enumerate(profile[k]):
            check_rule_obj("%s[%s]" % (k, (item or {}).get("id", i) if isinstance(item, dict) else i), item, list_item=True)
            if isinstance(item, dict) and not item.get("id"):
                errors.append("%s[%d] needs an id (used to track changes between profile versions)" % (k, i))

    # ---- semantic checks (only on rules that carry a value)
    sb = _f(rule_value(profile, "starting_balance"))
    if rule_state(rule(profile, "starting_balance")) in ("VERIFIED", "UNVERIFIED_VALUE") and (sb is None or sb <= 0):
        errors.append("starting_balance.value must be a positive number")

    def amount_spec(key, bases):
        v = rule_value(profile, key)
        if v is None:
            return
        if not isinstance(v, dict):
            errors.append("%s.value must be an object {amount, unit, percent_of}" % key)
            return
        if v.get("unit") not in ("percent", "currency"):
            errors.append("%s.value.unit must be percent or currency" % key)
        a = _f(v.get("amount"))
        if a is None or a <= 0:
            errors.append("%s.value.amount must be a positive number" % key)
        elif v.get("unit") == "percent" and a > 100:
            errors.append("%s.value.amount is a percentage above 100" % key)
        if v.get("unit") == "percent" and v.get("percent_of") not in bases:
            errors.append("%s.value.percent_of must be one of %s" % (key, ", ".join(bases)))

    amount_spec("profit_target", ("starting_balance",))
    amount_spec("daily_loss_limit", ("starting_balance",) + DAILY_REFERENCES[:3])
    amount_spec("maximum_loss_limit", ("starting_balance",))
    amount_spec("maximum_risk_per_trade", ("starting_balance", "current_balance", "current_equity"))

    dm = rule_value(profile, "daily_loss_method")
    if dm is not None:
        if not isinstance(dm, dict):
            errors.append("daily_loss_method.value must be an object")
        else:
            if dm.get("reference") not in DAILY_REFERENCES:
                errors.append("daily_loss_method.value.reference must be one of %s" % ", ".join(DAILY_REFERENCES))
            if dm.get("measured_on") not in ("equity", "balance"):
                errors.append("daily_loss_method.value.measured_on must be equity or balance")
    dt = rule_value(profile, "drawdown_type")
    if dt is not None and dt not in DRAWDOWN_TYPES:
        errors.append("drawdown_type.value must be one of %s" % ", ".join(DRAWDOWN_TYPES))
    mm = rule_value(profile, "maximum_loss_method")
    if mm is not None:
        if not isinstance(mm, dict) or mm.get("measured_on") not in ("equity", "balance"):
            errors.append("maximum_loss_method.value.measured_on must be equity or balance")
    fp = rule_value(profile, "floating_pnl_treatment")
    if isinstance(fp, dict) and isinstance(dm, dict):
        want = "included" if dm.get("measured_on") == "equity" else "excluded"
        if fp.get("daily_loss") and fp.get("daily_loss") != want:
            errors.append("floating_pnl_treatment.daily_loss (%s) contradicts daily_loss_method.measured_on (%s)"
                          % (fp.get("daily_loss"), dm.get("measured_on")))
    if isinstance(fp, dict) and isinstance(mm, dict):
        want = "included" if mm.get("measured_on") == "equity" else "excluded"
        if fp.get("max_loss") and fp.get("max_loss") != want:
            errors.append("floating_pnl_treatment.max_loss (%s) contradicts maximum_loss_method.measured_on (%s)"
                          % (fp.get("max_loss"), mm.get("measured_on")))

    rt, tz, clock_problems = firm_clock(profile)
    if rule_value(profile, "daily_reset_time") is not None or rule_value(profile, "daily_reset_timezone") is not None:
        for p in clock_problems:
            errors.append(p)

    wk = rule_value(profile, "weekend_holding_allowed")
    if isinstance(wk, dict):
        if wk.get("allowed") is False:
            cd = wk.get("close_deadline")
            if not isinstance(cd, dict) or not cd.get("time") or not cd.get("timezone") or cd.get("weekday") not in WEEKDAYS:
                warnings.append("weekend holding is prohibited but close_deadline {weekday, time, timezone} is incomplete: "
                                "the Session Guardian cannot compute the Friday deadline until the firm confirms it")
            else:
                try:
                    parse_hhmm(cd["time"])
                    get_tz(cd["timezone"])
                except ValueError as exc:
                    errors.append("weekend_holding_allowed.close_deadline: %s" % exc)
    elif wk is not None:
        errors.append("weekend_holding_allowed.value must be an object {allowed, close_deadline, ...}")

    for i, n in enumerate(list_rule(profile, "news_trading_rules")):
        if not isinstance(n, dict):
            continue
        if n.get("restricted") is True:
            if _f(n.get("window_before_seconds")) is None or _f(n.get("window_after_seconds")) is None:
                (errors if n.get("status") == "VERIFIED" else warnings).append(
                    "news_trading_rules[%s] is restricted but has no window_before_seconds / window_after_seconds" % n.get("id", i))
            if not n.get("restricted_actions"):
                warnings.append("news_trading_rules[%s] does not say which actions are restricted (open / close / ...)" % n.get("id", i))
    for i, s in enumerate(list_items(profile, "restricted_strategies")):
        if s.get("policy") not in POLICIES:
            errors.append("restricted_strategies[%s].policy must be one of %s" % (s.get("id", i), ", ".join(POLICIES)))
    for key in ("mandatory_close_times", "trading_session_restrictions"):
        for i, c in enumerate(list_rule(profile, key)):
            if not isinstance(c, dict):
                continue
            try:
                if c.get("time"):
                    parse_hhmm(c["time"])
                if c.get("start"):
                    parse_hhmm(c["start"])
                if c.get("end"):
                    parse_hhmm(c["end"])
                if c.get("timezone"):
                    get_tz(c["timezone"])
            except ValueError as exc:
                errors.append("%s[%s]: %s" % (key, c.get("id", i), exc))

    # ---- freshness
    age_days, review_due = None, None
    if profile.get("rules_verified_at"):
        try:
            v = parse_ts(profile["rules_verified_at"]) if "T" in str(profile["rules_verified_at"]) else \
                datetime.fromisoformat(str(profile["rules_verified_at"])).replace(tzinfo=timezone.utc)
            ref = now or datetime.now(timezone.utc)
            age_days = round((ref - v).total_seconds() / 86400.0, 2)
            review_due = age_days > float(cfg["rules_max_age_days"])
            if review_due:
                warnings.append("rules were verified %.1f days ago: a periodic re-verification is due (internal interval %s days)"
                                % (age_days, cfg["rules_max_age_days"]))
        except Exception as exc:
            errors.append("rules_verified_at: %s" % exc)
    else:
        warnings.append("rules_verified_at is empty: the profile has never been verified against official sources")

    def ok(*keys):
        return all(rule_state(rule(profile, k)) in ("VERIFIED",) for k in keys)

    ready = {
        "daily_loss_monitoring": ok("starting_balance", "daily_loss_limit", "daily_loss_method",
                                    "daily_reset_time", "daily_reset_timezone") and not clock_problems,
        "overall_loss_monitoring": ok("starting_balance", "maximum_loss_limit", "drawdown_type", "maximum_loss_method"),
        "progress_tracking": ok("starting_balance", "profit_target"),
        "weekend_monitoring": rule_state(rule(profile, "weekend_holding_allowed")) in ("VERIFIED", "NOT_APPLICABLE"),
        "news_monitoring": bool(list_rule(profile, "news_trading_rules")) and all(
            isinstance(n, dict) and n.get("status") in ("VERIFIED", "NOT_APPLICABLE")
            for n in list_rule(profile, "news_trading_rules")),
    }
    return {
        "engine_version": ENGINE_VERSION,
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "unverified": unverified,
        "unverified_count": len(unverified),
        "manual_verification_required": bool(unverified) or bool(errors),
        "fully_verified": not unverified and not errors,
        "ready_for": ready,
        "official_sources": len(sources),
        "rules_age_days": age_days,
        "rule_review_due": review_due,
        "note": "A profile with unverified rules can still be monitored on its verified rules, "
                "but the account must never be reported as fully compliant.",
    }


# --------------------------------------------------------------------------- derive-state

def _net(o):
    return (_f(o.get("profit")) or 0.0) + (_f(o.get("commission")) or 0.0) + (_f(o.get("swap")) or 0.0)


def _closed_orders(history, profile=None):
    """Normalised closed orders, oldest first, limited to the profile's sessions and start date."""
    rows = history.get("closed_orders") if isinstance(history, dict) else history
    rows = rows or []
    sessions = set((profile or {}).get("sharptrader_sessions") or [])
    start = (profile or {}).get("challenge_started_at")
    start_dt = parse_ts(start) if start else None
    out = []
    for o in rows:
        if not o.get("closeTime") and not o.get("close_time"):
            continue
        ct = parse_ts(o.get("close_time") or o.get("closeTime"))
        ot_raw = o.get("open_time") or o.get("openTime")
        ot = parse_ts(ot_raw) if ot_raw else None
        if sessions and o.get("session") and o.get("session") not in sessions:
            continue
        if start_dt and ct < start_dt:
            continue
        out.append({"close_time": ct, "open_time": ot, "net": _net(o), "symbol": o.get("symbol"),
                    "strategy": o.get("strategy"), "volume": _f(o.get("volume")),
                    "commission": _f(o.get("commission")) or 0.0, "swap": _f(o.get("swap")) or 0.0,
                    "ticket": o.get("ticket"), "side": o.get("side"), "manual": o.get("manual")})
    out.sort(key=lambda r: r["close_time"])
    return out


def derive_state(profile, history, open_positions, now, extra=None):
    """Rebuild what SharpTrader does not report (balance, day-start balance, high-water marks)
    from the closed orders since the challenge started. Everything here is DERIVED, not broker-reported."""
    gaps, notes = [], []
    sb = _f(rule_value(profile, "starting_balance"))
    if sb is None:
        return {"error": "starting_balance is not in the profile: nothing can be rebuilt", "data_gaps": ["starting_balance"]}
    closed = _closed_orders(history, profile)
    if isinstance(history, dict) and history.get("complete_since_start") is not True:
        gaps.append("history_completeness_not_confirmed")
        notes.append("The closed-order list was not confirmed to cover the whole challenge "
                     "(get_order_history returns at most 5000 rows and only orders in SharpTrader's database).")
    if closed and all(c["commission"] == 0 and c["swap"] == 0 for c in closed) and len(closed) >= 5:
        gaps.append("commission_and_swap_all_zero")
        notes.append("Every closed order shows commission 0 and swap 0. On FIX sessions these are often not reported, "
                     "so the rebuilt balance can be HIGHER than the firm's. Treat buffers as mandatory.")

    rt, tz, clock_problems = firm_clock(profile)
    balance = sb + sum(c["net"] for c in closed)
    running, hwm_closed = sb, sb
    for c in closed:
        running += c["net"]
        hwm_closed = max(hwm_closed, running)

    day = None
    realized_today = day_start_balance = hwm_eod = None
    if rt and tz:
        ds, de = day_window(now, rt, tz)
        day = {"day_id": ds.date().isoformat(), "start": iso(ds), "end": iso(de),
               "start_utc": iso(utc(ds)), "end_utc": iso(utc(de))}
        realized_today = sum(c["net"] for c in closed if c["close_time"] >= ds)
        day_start_balance = sb + sum(c["net"] for c in closed if c["close_time"] < ds)
        # end-of-day balances: balance at every reset that has already passed
        hwm_eod = sb
        if closed:
            first_day_end = day_window(closed[0]["close_time"], rt, tz)[1]
            t = first_day_end
            guard = 0
            while t <= now and guard < 4000:
                bal_t = sb + sum(c["net"] for c in closed if c["close_time"] < t)
                hwm_eod = max(hwm_eod, bal_t)
                t = datetime.combine(t.astimezone(tz).date() + timedelta(days=1),
                                     dtime(*parse_hhmm(rt)), tzinfo=tz)
                guard += 1
    else:
        gaps.append("firm_day_undefined")
        notes.extend(clock_problems)

    floating = None
    if open_positions is not None:
        floating = 0.0
        for p in open_positions:
            v = _f(p.get("floating_pnl", p.get("profit")))
            if v is None:
                gaps.append("open_position_without_pnl:%s" % (p.get("id") or p.get("ticket")))
                continue
            floating += v + (_f(p.get("commission")) or 0.0) + (_f(p.get("swap")) or 0.0)
    else:
        gaps.append("open_positions_not_supplied")
    equity = None if floating is None else balance + floating

    state = {
        "as_of": iso(now),
        "equity_source": "reconstructed",
        "balance": _r(balance),
        "equity": _r(equity),
        "floating_pnl": _r(floating),
        "realized_pnl_today": _r(realized_today),
        "realized_pnl_since_start": _r(balance - sb),
        "day": day,
        "day_start_balance": _r(day_start_balance),
        "day_start_equity": None,
        "hwm": {
            "closed_balance": _r(hwm_closed),
            "eod_balance": _r(hwm_eod),
            "eod_equity": None,
            "equity_intraday": _r(max(hwm_closed, equity) if equity is not None else hwm_closed),
            "equity_intraday_is_lower_bound": True,
        },
        "closed_orders_used": len(closed),
        "data_gaps": gaps,
        "notes": notes + [
            "day_start_equity and the intraday equity high-water mark cannot be rebuilt from closed orders: "
            "they exist only if a snapshot was taken at the reset / at the peak (state-update keeps them).",
        ],
    }
    if extra:
        state.update(extra)
    return state


# --------------------------------------------------------------------------- risk

def _bases(profile, state):
    sb = _f(rule_value(profile, "starting_balance"))
    dsb, dse = _f(state.get("day_start_balance")), _f(state.get("day_start_equity"))
    return {
        "starting_balance": sb,
        "day_start_balance": dsb,
        "day_start_equity": dse,
        "day_start_higher_of_balance_equity": max(dsb, dse) if dsb is not None and dse is not None else None,
        "current_balance": _f(state.get("balance")),
        "current_equity": _f(state.get("equity")),
    }


def _resolve_amount(spec, bases):
    if not isinstance(spec, dict):
        return None, ["limit value"]
    amt, unit = _f(spec.get("amount")), spec.get("unit")
    if amt is None or unit not in ("percent", "currency"):
        return None, ["limit amount / unit"]
    if unit == "currency":
        return amt, []
    name = spec.get("percent_of") or "starting_balance"
    base = bases.get(name)
    if base is None:
        return None, ["%s (base of the percentage)" % name]
    return amt / 100.0 * base, []


def _tier(consumed, cfg):
    level, alert = None, "INFO"
    for t, a in zip(cfg["loss_allowance_thresholds_percent"], cfg["threshold_alerts"]):
        if consumed >= float(t):
            level, alert = float(t), a
    return level, alert


def _limit_block(label, r_states, limit_amount, reference_name, reference_value, floor, measured_on,
                 measured, cfg, inclusive=True, firm_floor=None, extra=None):
    out = {"rule": label, "rule_states": r_states, "limit_amount": _r(limit_amount),
           "reference": reference_name, "reference_value": _r(reference_value),
           "floor": _r(floor), "floor_source": "computed from the profile's method",
           "measured_on": measured_on, "measured_value": _r(measured)}
    if firm_floor is not None:
        out["computed_floor"] = _r(floor)
        out["floor"] = _r(firm_floor)
        out["floor_source"] = "prop firm dashboard value entered by the user (authoritative)"
        if floor is not None and abs(firm_floor - floor) > max(1.0, 0.0005 * abs(firm_floor)):
            out["floor_discrepancy"] = _r(firm_floor - floor)
        floor = firm_floor
    remaining = measured - floor
    consumed = max(0.0, (1.0 - remaining / limit_amount) * 100.0) if limit_amount and limit_amount > 0 else None
    breached = (measured <= floor) if inclusive else (measured < floor)
    level, alert = _tier(consumed if consumed is not None else 0.0, cfg)
    if breached:
        alert, level = "CRITICAL", 100.0
    provisional = any(s != "VERIFIED" for s in r_states.values())
    out.update({
        "remaining": _r(remaining), "consumed_percent": _r(consumed), "breached": bool(breached),
        "internal_threshold_reached": level, "alert": alert, "status": "COMPUTED",
        "provisional": provisional,
    })
    if provisional and alert == "INFO":
        out["alert"] = "UNKNOWN"
        out["provisional_note"] = ("Computed on a rule that is not VERIFIED: the figures are provisional "
                                   "and must not be read as compliance.")
    if extra:
        out.update(extra)
    return out


def _unknown_block(label, r_states, missing, alert="UNKNOWN", status="UNKNOWN"):
    return {"rule": label, "rule_states": r_states, "status": status, "alert": alert,
            "missing": missing, "remaining": None, "consumed_percent": None, "breached": None}


def compute_daily(profile, state, cfg):
    lr, mr = rule(profile, "daily_loss_limit"), rule(profile, "daily_loss_method")
    states = {"daily_loss_limit": rule_state(lr), "daily_loss_method": rule_state(mr)}
    if lr.get("status") == "NOT_APPLICABLE":
        return {"rule": "daily_loss_limit", "rule_states": states, "status": "NOT_APPLICABLE", "alert": "INFO",
                "note": "The profile records that this challenge has no daily loss limit."}
    missing = []
    lim, meth = lr.get("value"), mr.get("value")
    if lim is None:
        missing.append("daily_loss_limit (not in the profile)")
    if not isinstance(meth, dict):
        missing.append("daily_loss_method (how the firm calculates the daily loss)")
    if missing:
        return _unknown_block("daily_loss_limit", states, missing)
    bases = _bases(profile, state)
    ref_name, measured_on = meth.get("reference"), meth.get("measured_on")
    ref = bases.get(ref_name)
    if ref is None:
        missing.append("%s" % ref_name)
    amount, miss = _resolve_amount(lim, bases)
    missing.extend(miss)
    measured = _f(state.get("equity" if measured_on == "equity" else "balance"))
    if measured is None:
        missing.append("current %s" % measured_on)
    firm_floor = _f((state.get("firm_reported") or {}).get("daily_loss_floor"))
    if firm_floor is not None and measured is not None and amount is not None and ref is None:
        ref = firm_floor + amount  # the dashboard floor is enough when the reference is unknown
        missing = [m for m in missing if m != ref_name]
    if missing:
        return _unknown_block("daily_loss_limit", states, sorted(set(missing)))
    floor = ref - amount
    inclusive = meth.get("breach_when", "at_or_below") != "below"
    return _limit_block("daily_loss_limit", states, amount, ref_name, ref, floor, measured_on, measured, cfg,
                        inclusive=inclusive, firm_floor=firm_floor)


def compute_overall(profile, state, cfg):
    lr, tr, mr = rule(profile, "maximum_loss_limit"), rule(profile, "drawdown_type"), rule(profile, "maximum_loss_method")
    states = {"maximum_loss_limit": rule_state(lr), "drawdown_type": rule_state(tr),
              "maximum_loss_method": rule_state(mr)}
    if lr.get("status") == "NOT_APPLICABLE":
        return {"rule": "maximum_loss_limit", "rule_states": states, "status": "NOT_APPLICABLE", "alert": "INFO",
                "note": "The profile records that this challenge has no overall loss limit."}
    missing = []
    lim, dd_type, meth = lr.get("value"), tr.get("value"), mr.get("value")
    if lim is None:
        missing.append("maximum_loss_limit (not in the profile)")
    if dd_type not in DRAWDOWN_TYPES:
        missing.append("drawdown_type (static or which kind of trailing)")
    if not isinstance(meth, dict):
        missing.append("maximum_loss_method (equity or balance based)")
    if missing:
        return _unknown_block("maximum_loss_limit", states, missing)
    bases = _bases(profile, state)
    sb = bases["starting_balance"]
    amount, miss = _resolve_amount(lim, bases)
    missing.extend(miss)
    measured_on = meth.get("measured_on")
    measured = _f(state.get("equity" if measured_on == "equity" else "balance"))
    if measured is None:
        missing.append("current %s" % measured_on)
    if sb is None:
        missing.append("starting_balance")
    hwm = state.get("hwm") or {}
    extra = {"drawdown_type": dd_type}
    ref_name, ref = "starting_balance", sb
    lower_bound = False
    if dd_type != "static":
        key = {"trailing_intraday_equity": "equity_intraday", "trailing_eod_balance": "eod_balance",
               "trailing_eod_equity": "eod_equity", "trailing_closed_balance": "closed_balance"}[dd_type]
        ref_name = "high_water_mark.%s" % key
        ref = _f(hwm.get(key))
        if ref is None:
            missing.append("high-water mark %s (the peak the firm trails from)" % key)
        else:
            if sb is not None:
                ref = max(ref, sb)
            if dd_type == "trailing_intraday_equity" and hwm.get("equity_intraday_is_lower_bound", True):
                lower_bound = True
            if dd_type == "trailing_eod_equity" and hwm.get("eod_equity_is_lower_bound", False):
                lower_bound = True
    firm_floor = _f((state.get("firm_reported") or {}).get("max_loss_floor"))
    if firm_floor is not None and measured is not None and amount is not None:
        missing = [m for m in missing if not m.startswith("high-water mark")]
        if ref is None:
            ref = firm_floor + amount
        lower_bound = False
    if missing:
        return _unknown_block("maximum_loss_limit", states, sorted(set(missing)))
    floor = ref - amount
    lock = meth.get("trailing_lock") or {}
    if dd_type != "static" and lock.get("type") in ("at_starting_balance", "at_starting_balance_plus"):
        off = _f(lock.get("offset_amount")) or 0.0
        if lock.get("offset_unit") == "percent":
            off = off / 100.0 * sb
        lock_level = sb + (off if lock.get("type") == "at_starting_balance_plus" else 0.0)
        extra["trailing_lock_level"] = _r(lock_level)
        if floor >= lock_level:
            floor = lock_level
            extra["trailing_locked"] = True
        else:
            extra["trailing_locked"] = False
    inclusive = meth.get("breach_when", "at_or_below") != "below"
    block = _limit_block("maximum_loss_limit", states, amount, ref_name, ref, floor, measured_on, measured, cfg,
                         inclusive=inclusive, firm_floor=firm_floor, extra=extra)
    if lower_bound:
        block["floor_is_lower_bound"] = True
        block["lower_bound_note"] = (
            "The intraday equity peak was not observed continuously, so the real trailing floor may be HIGHER "
            "and the real remaining allowance SMALLER than shown. Enter the floor from the prop firm's dashboard "
            "(firm_reported.max_loss_floor) to make this exact.")
        if block["alert"] in ("INFO",):
            block["alert"] = "UNKNOWN"
    return block


def _stop_effective(p):
    if "stop_effective" in p and p["stop_effective"] is not None:
        return bool(p["stop_effective"])
    kind = p.get("stop_kind")
    if _f(p.get("pnl_at_stop")) is None:
        return False
    if kind == "broker":
        return True
    if kind == "hidden":
        running = str(p.get("strategy_status") or "").lower() == "running"
        connected = p.get("session_connected", True) is not False
        return running and connected
    return False


def compute_open_risk(state, cfg):
    positions = state.get("open_positions") or []
    add_loss, slip, unbounded, by_strategy, by_symbol = 0.0, 0.0, [], {}, {}
    realized_at_stops = 0.0
    for p in positions:
        pid = str(p.get("id") or p.get("ticket") or "?")
        fp = _f(p.get("floating_pnl")) or 0.0
        strat = p.get("strategy") or ("manual" if p.get("manual") else "unassigned")
        sym = p.get("symbol") or "?"
        entry_s = by_strategy.setdefault(strat, {"strategy": strat, "positions": 0, "floating_pnl": 0.0,
                                                 "additional_loss_at_stops": 0.0, "unbounded_positions": 0,
                                                 "strategy_status": p.get("strategy_status")})
        entry_y = by_symbol.setdefault(sym, {"symbol": sym, "positions": 0, "floating_pnl": 0.0,
                                             "additional_loss_at_stops": 0.0, "unbounded_positions": 0})
        for e in (entry_s, entry_y):
            e["positions"] += 1
            e["floating_pnl"] += fp
        if _stop_effective(p):
            ps = _f(p.get("pnl_at_stop"))
            add = max(0.0, fp - ps)
            s = _f(p.get("stop_slippage_estimate")) or 0.0
            add_loss += add
            slip += s
            realized_at_stops += ps - s
            entry_s["additional_loss_at_stops"] += add + s
            entry_y["additional_loss_at_stops"] += add + s
        else:
            why = "no protective stop"
            if p.get("stop_kind") == "hidden" and _f(p.get("pnl_at_stop")) is not None:
                why = ("hidden stop is held inside SharpTrader and is not enforced "
                       "(strategy %s%s)" % (p.get("strategy_status") or "status unknown",
                                            "" if p.get("session_connected", True) is not False else ", session disconnected"))
            elif p.get("stop_kind") in ("unknown", None) and p.get("stop_price") is None:
                why = "stop not reported by SharpTrader"
            unbounded.append({"id": pid, "symbol": sym, "strategy": strat, "reason": why,
                              "floating_pnl": _r(fp), "stop_price": p.get("stop_price"), "stop_kind": p.get("stop_kind")})
            entry_s["unbounded_positions"] += 1
            entry_y["unbounded_positions"] += 1
    total_bounded = add_loss + slip
    for d in (by_strategy, by_symbol):
        for e in d.values():
            e["floating_pnl"] = _r(e["floating_pnl"])
            e["share_of_open_risk_percent"] = _r(100.0 * e["additional_loss_at_stops"] / total_bounded) if total_bounded > 0 else None
            e["additional_loss_at_stops"] = _r(e["additional_loss_at_stops"])
    return {
        "positions": len(positions),
        "additional_loss_if_all_effective_stops_execute": _r(add_loss),
        "stop_slippage_estimate": _r(slip),
        "unbounded_positions": unbounded,
        "bounded": not unbounded,
        "balance_change_if_all_effective_stops_execute": _r(realized_at_stops),
        "by_strategy": sorted(by_strategy.values(), key=lambda e: -(e["additional_loss_at_stops"] or 0)),
        "by_symbol": sorted(by_symbol.values(), key=lambda e: -(e["additional_loss_at_stops"] or 0)),
    }


def compute_risk(profile, state, cfg=None):
    cfg = _cfg(cfg)
    daily = compute_daily(profile, state, cfg)
    overall = compute_overall(profile, state, cfg)
    open_risk = compute_open_risk(state, cfg)
    gaps = list(state.get("data_gaps") or [])
    notes, recs = [], []

    equity, balance = _f(state.get("equity")), _f(state.get("balance"))
    add = open_risk["additional_loss_if_all_effective_stops_execute"] or 0.0
    slip = open_risk["stop_slippage_estimate"] or 0.0
    bal_change = open_risk["balance_change_if_all_effective_stops_execute"] or 0.0

    def projection(block):
        """What the measured value becomes if every effective stop executes, less the internal buffer."""
        if block.get("status") != "COMPUTED":
            return None
        limit_amount = block["limit_amount"] or 0.0
        buffer_amt = max(float(cfg["safety_buffer_fixed"]), float(cfg["safety_buffer_percent_of_limit"]) / 100.0 * limit_amount)
        if block["measured_on"] == "equity":
            projected = None if equity is None else equity - add - slip
        else:
            projected = None if balance is None else balance + bal_change
        if projected is None:
            return None
        usable = projected - buffer_amt - block["floor"]
        consumed = max(0.0, (1.0 - (projected - block["floor"]) / limit_amount) * 100.0) if limit_amount > 0 else None
        return {"projected_value_if_stops_execute": _r(projected), "internal_safety_buffer": _r(buffer_amt),
                "remaining_after_stops_and_buffer": _r(usable),
                "projected_consumed_percent": _r(consumed),
                "open_positions_could_breach": bool(projected - buffer_amt <= block["floor"])}

    proj = {"daily": projection(daily), "overall": projection(overall)}
    for k, block in (("daily", daily), ("overall", overall)):
        if proj[k]:
            block["projection"] = proj[k]

    candidates = [p["remaining_after_stops_and_buffer"] for p in proj.values() if p]
    remaining_new_risk = None
    if candidates and open_risk["bounded"]:
        remaining_new_risk = _r(max(0.0, min(candidates)))
    binding = None
    comp = [(k, b) for k, b in (("daily", daily), ("overall", overall)) if b.get("status") == "COMPUTED"]
    if comp:
        k, b = min(comp, key=lambda kb: kb[1]["remaining"])
        binding = {"limit": k, "remaining": b["remaining"], "floor": b["floor"]}

    alerts = [daily.get("alert", "UNKNOWN"), overall.get("alert", "UNKNOWN")]
    if not open_risk["bounded"]:
        alerts.append("HIGH RISK")
        recs.append("Position(s) %s have no effective protective stop, so the possible loss is not bounded. "
                    "Decide what to do with them before anything else (no action is taken automatically)."
                    % ", ".join(u["id"] for u in open_risk["unbounded_positions"]))
    for k in ("daily", "overall"):
        p = proj[k]
        if p and p["open_positions_could_breach"]:
            alerts.append("HIGH RISK")
            recs.append("If every stop executes, the %s loss limit would be reached once the internal buffer is counted. "
                        "Recommend reducing exposure; suspend new entries." % k)

    worst_consumed = max([b.get("consumed_percent") or 0.0 for b in (daily, overall)] or [0.0])
    th = cfg["loss_allowance_thresholds_percent"]
    if any(b.get("breached") for b in (daily, overall)):
        recs.append("A loss limit is at or beyond its floor according to these figures. Check the prop firm dashboard now; "
                    "the firm's own calculation decides.")
    elif worst_consumed >= th[3]:
        recs.append("%.0f%% of a loss allowance is consumed: recommend suspending new entries and reviewing every open position now." % worst_consumed)
    elif worst_consumed >= th[2]:
        recs.append("%.0f%% of a loss allowance is consumed: recommend suspending new entries." % worst_consumed)
    elif worst_consumed >= th[1]:
        recs.append("%.0f%% of a loss allowance is consumed: recommend reducing new exposure." % worst_consumed)
    elif worst_consumed >= th[0]:
        recs.append("%.0f%% of a loss allowance is consumed: first internal warning level." % worst_consumed)

    src = state.get("equity_source") or "unknown"
    confidence = {"broker_reported": "HIGH", "firm_dashboard": "HIGH", "reconstructed": "REDUCED"}.get(src, "LOW")
    if src == "reconstructed":
        notes.append("Balance and equity were rebuilt from closed orders, not reported by the broker. "
                     "Fees the session does not report make the real figures lower.")
    if gaps:
        confidence = "REDUCED" if confidence == "HIGH" else confidence
    if daily.get("status") == "UNKNOWN" or overall.get("status") == "UNKNOWN":
        confidence = "NONE" if daily.get("status") == overall.get("status") == "UNKNOWN" else "LOW"

    margin = state.get("margin") or {}
    margin_out = {"used": _r(margin.get("used")), "free": _r(margin.get("free")),
                  "level_percent": _r(margin.get("level_percent")),
                  "status": "REPORTED" if any(_f(margin.get(k)) is not None for k in ("used", "free", "level_percent")) else "UNKNOWN",
                  "note": None if margin else "Margin is not exposed by the SharpTrader MCP tools; take it from the platform."}

    status = _worst(alerts)
    return {
        "engine_version": ENGINE_VERSION,
        "as_of": state.get("as_of"),
        "status": status,
        "has_unknown": "UNKNOWN" in alerts,
        "confidence": confidence,
        "equity_source": src,
        "balance": _r(balance), "equity": _r(equity), "floating_pnl": _r(state.get("floating_pnl")),
        "realized_pnl_today": _r(state.get("realized_pnl_today")),
        "daily": daily,
        "overall": overall,
        "binding_limit": binding,
        "open_risk": open_risk,
        "remaining_allowable_new_risk": remaining_new_risk,
        "margin": margin_out,
        "data_gaps": gaps,
        "recommendations": recs,
        "notes": notes,
        "internal_thresholds": {"loss_allowance_percent": th, "alerts": cfg["threshold_alerts"],
                                "safety_buffer_percent_of_limit": cfg["safety_buffer_percent_of_limit"],
                                "note": "Internal monitoring thresholds, not prop firm rules."},
        "actions_taken": "none (read-only)",
    }


# --------------------------------------------------------------------------- deadlines

def _stage(minutes, cfg):
    warn = sorted([float(m) for m in cfg["deadline_warning_minutes"]], reverse=True)
    if minutes is None:
        return "UNKNOWN"
    if minutes < 0:
        return "PAST_DUE"
    stage = "NOT_DUE"
    for w in warn:
        if minutes <= w:
            stage = "WARN_%d" % int(w)
    return stage


def _applies(applies_to, symbol, asset_class):
    if applies_to in (None, "all", ["all"], []):
        return True
    items = applies_to if isinstance(applies_to, list) else [applies_to]
    for it in items:
        if asset_class and str(it).lower() == str(asset_class).lower():
            return True
        if sym_match(symbol, it):
            return True
    return False


def prev_daily(now, hhmm, tz, weekdays=None):
    """Most recent instant of hh:mm in tz (on an allowed weekday) that is not later than now."""
    h, mi, sec = parse_hhmm(hhmm)
    local = now.astimezone(tz)
    for back in range(0, 9):
        cand = datetime.combine(local.date() - timedelta(days=back), dtime(h, mi, sec), tzinfo=tz)
        if cand > now:
            continue
        if weekdays and WEEKDAYS[cand.weekday()] not in weekdays:
            continue
        return cand
    return None


def prev_weekly(now, weekday, hhmm, tz):
    """Most recent instant of <weekday> <hh:mm> in tz that is not later than now."""
    c = next_weekly(now - timedelta(days=8), weekday, hhmm, tz)
    if c > now:
        return None
    while True:
        n = next_weekly(c + timedelta(seconds=1), weekday, hhmm, tz)
        if n > now:
            return c
        c = n


def compute_deadlines(profile, now, st_offset=None, positions=None, pending=None, cfg=None):
    """Upcoming closure deadlines, and deadlines that already passed while a position stayed open."""
    cfg = _cfg(cfg)
    st_tz = parse_offset(st_offset) if not isinstance(st_offset, timezone) else st_offset
    positions, pending = positions or [], pending or []
    out, unknowns, notes = [], [], []

    def affected(applies_to, items):
        return [i for i in items if _applies(applies_to, i.get("symbol"), i.get("asset_class"))]

    def brief(items):
        return [{"id": str(i.get("id") or i.get("ticket") or "?"), "symbol": i.get("symbol"),
                 "strategy": i.get("strategy"), "open_time": i.get("open_time") or i.get("openTime")} for i in items]

    def held_through(items, last_at):
        held, undetermined = [], []
        for i in items:
            raw = i.get("open_time") or i.get("openTime") or i.get("created_time")
            if not raw:
                undetermined.append(i)
                continue
            try:
                if parse_ts(raw) < last_at:
                    held.append(i)
            except ValueError:
                undetermined.append(i)
        return held, undetermined

    def entry(kind, label, at, tz, rule_key, r_state, applies_to, pos_aff, pen_aff, extra=None, past=False):
        minutes = (at - now).total_seconds() / 60.0
        stage = "PAST_DUE" if past else _stage(minutes, cfg)
        alert = "INFO"
        if pos_aff or pen_aff:
            alert = {"NOT_DUE": "INFO", "WARN_60": "WARNING", "WARN_15": "HIGH RISK", "PAST_DUE": "CRITICAL"}.get(stage, "WARNING")
        if r_state != "VERIFIED" and alert == "INFO":
            alert = "UNKNOWN"
        d = {"kind": kind, "label": label, "rule": rule_key, "rule_state": r_state,
             "at_utc": iso(utc(at)), "at_firm_local": iso(at.astimezone(tz)), "firm_timezone": str(tz),
             "at_sharptrader_local": iso(at.astimezone(st_tz)),
             "minutes_remaining": round(minutes, 1), "stage": stage, "alert": alert,
             "applies_to": applies_to or "all", "open_positions_affected": brief(pos_aff),
             "pending_orders_affected": brief(pen_aff)}
        if extra:
            d.update(extra)
        out.append(d)

    def add(kind, label, at, tz, rule_key, r_state, applies_to=None, includes_pending=None, extra=None, last_at=None):
        pos_aff = affected(applies_to, positions)
        pen_aff = affected(applies_to, pending) if includes_pending is not False else []
        entry(kind, label, at, tz, rule_key, r_state, applies_to, pos_aff, pen_aff, extra)
        if last_at is not None and (pos_aff or pen_aff):
            held_p, und_p = held_through(pos_aff, last_at)
            held_o, und_o = held_through(pen_aff, last_at)
            if held_p or held_o:
                entry(kind, label + " (deadline already passed)", last_at, tz, rule_key, r_state, applies_to, held_p, held_o,
                      dict(extra or {}, note="These were open before the last deadline and are still open: "
                                             "they were held through it."), past=True)
            if und_p or und_o:
                unknowns.append({"rule": rule_key, "why": "open time missing for %d position(s) / order(s): cannot tell whether "
                                                          "they were held through the last deadline" % (len(und_p) + len(und_o))})

    # weekend
    wr = rule(profile, "weekend_holding_allowed")
    ws, wv = rule_state(wr), wr.get("value")
    if ws == "NOT_APPLICABLE":
        notes.append("Weekend holding: the profile records no restriction.")
    elif not isinstance(wv, dict) or wv.get("allowed") is None:
        unknowns.append({"rule": "weekend_holding_allowed", "why": "the profile does not say whether weekend holding is allowed"})
    elif wv.get("allowed") is True:
        notes.append("Weekend holding is allowed by the profile (%s)." % ws)
    else:
        cd = wv.get("close_deadline") or {}
        if cd.get("weekday") in WEEKDAYS and cd.get("time") and cd.get("timezone"):
            tz = get_tz(cd["timezone"])
            add("weekend_close", "Close before the weekend", next_weekly(now, cd["weekday"], cd["time"], tz), tz,
                "weekend_holding_allowed", ws, applies_to=wv.get("applies_to"),
                includes_pending=wv.get("pending_orders_must_be_cancelled"),
                extra={"exceptions": wv.get("exceptions") or [],
                       "pending_orders_must_be_cancelled": wv.get("pending_orders_must_be_cancelled")},
                last_at=prev_weekly(now, cd["weekday"], cd["time"], tz))
        else:
            unknowns.append({"rule": "weekend_holding_allowed",
                             "why": "weekend holding is prohibited but the profile has no exact deadline (weekday, time, timezone)"})

    # overnight
    orr = rule(profile, "overnight_holding_allowed")
    os_, ov = rule_state(orr), orr.get("value")
    if os_ == "NOT_APPLICABLE":
        notes.append("Overnight holding: the profile records no restriction.")
    elif not isinstance(ov, dict) or ov.get("allowed") is None:
        unknowns.append({"rule": "overnight_holding_allowed", "why": "the profile does not say whether overnight holding is allowed"})
    elif ov.get("allowed") is True:
        notes.append("Overnight holding is allowed by the profile (%s)." % os_)
    else:
        cd = ov.get("close_deadline") or {}
        if cd.get("time") and cd.get("timezone"):
            tz = get_tz(cd["timezone"])
            at = next_daily(now, cd["time"], tz, cd.get("weekdays"))
            if at:
                add("overnight_close", "Close before the daily cut-off", at, tz, "overnight_holding_allowed", os_,
                    applies_to=ov.get("applies_to"), extra={"weekdays": list(cd.get("weekdays") or WORKDAYS)},
                    last_at=prev_daily(now, cd["time"], tz, cd.get("weekdays")))
        else:
            unknowns.append({"rule": "overnight_holding_allowed",
                             "why": "overnight holding is prohibited but the profile has no exact cut-off time"})

    # mandatory closes (an empty list means "not analysed", never "the firm has none")
    mc_state = list_state(profile, "mandatory_close_times")
    if mc_state == "NOT_ANALYSED":
        unknowns.append({"rule": "mandatory_close_times", "why": "not analysed: the profile records neither a mandatory close time "
                                                                 "nor a statement that the firm has none"})
    elif mc_state == "NOT_FOUND":
        notes.append("No mandatory close time was found in the firm's official sources (UNVERIFIED): confirm with the firm.")
    elif mc_state == "NONE_STATED":
        notes.append("Mandatory close times: the firm states it has none.")
    for c in list_items(profile, "mandatory_close_times"):
        if not c.get("time") or not c.get("timezone"):
            unknowns.append({"rule": "mandatory_close_times[%s]" % c.get("id"), "why": "time or timezone missing"})
            continue
        tz = get_tz(c["timezone"])
        at = next_daily(now, c["time"], tz, c.get("weekdays"))
        if at:
            add("mandatory_close", c.get("label") or "Mandatory close", at, tz, "mandatory_close_times[%s]" % c.get("id"),
                "VERIFIED" if c.get("status") == "VERIFIED" else "UNVERIFIED_VALUE",
                applies_to=c.get("applies_to"), includes_pending=c.get("includes_pending_orders"),
                extra={"weekdays": list(c.get("weekdays") or WORKDAYS)},
                last_at=prev_daily(now, c["time"], tz, c.get("weekdays")))

    # session windows: end of the allowed window / start of a blocked window
    ts_state = list_state(profile, "trading_session_restrictions")
    if ts_state == "NOT_ANALYSED":
        unknowns.append({"rule": "trading_session_restrictions", "why": "not analysed: the profile records neither permitted trading "
                                                                        "hours nor a statement that the firm sets none"})
    elif ts_state == "NOT_FOUND":
        notes.append("No trading-hours restriction was found in the firm's official sources (UNVERIFIED): confirm with the firm.")
    elif ts_state == "NONE_STATED":
        notes.append("Trading hours: the firm states no restriction.")
    for s in list_items(profile, "trading_session_restrictions"):
        if not s.get("timezone") or not s.get("start") or not s.get("end"):
            unknowns.append({"rule": "trading_session_restrictions[%s]" % s.get("id"), "why": "start, end or timezone missing"})
            continue
        tz = get_tz(s["timezone"])
        edge = s["end"] if s.get("type") == "allowed_window" else s["start"]
        at = next_daily(now, edge, tz, s.get("weekdays"))
        if at:
            # a trading-hours window limits new entries; it is not by itself a duty to close positions
            entry("session_window", ("Allowed trading window ends" if s.get("type") == "allowed_window"
                                     else "Blocked trading window starts"), at, tz,
                  "trading_session_restrictions[%s]" % s.get("id"),
                  "VERIFIED" if s.get("status") == "VERIFIED" else "UNVERIFIED_VALUE", s.get("applies_to"), [], [],
                  {"window_type": s.get("type"), "window": "%s-%s" % (s["start"], s["end"]),
                   "now_inside_window": _inside_window(now, s, tz)})

    # evaluation deadline
    er = rule(profile, "evaluation_deadline")
    if er.get("value"):
        try:
            at = parse_ts(er["value"])
            minutes = (at - now).total_seconds() / 60.0
            out.append({"kind": "evaluation_deadline", "label": "Evaluation deadline", "rule": "evaluation_deadline",
                        "rule_state": rule_state(er), "at_utc": iso(utc(at)), "at_sharptrader_local": iso(at.astimezone(st_tz)),
                        "minutes_remaining": round(minutes, 1), "days_remaining": round(minutes / 1440.0, 2),
                        "stage": "PAST_DUE" if minutes < 0 else "NOT_DUE",
                        "alert": "CRITICAL" if minutes < 0 else ("WARNING" if minutes < 3 * 1440 else "INFO"),
                        "open_positions_affected": [], "pending_orders_affected": []})
        except ValueError as exc:
            unknowns.append({"rule": "evaluation_deadline", "why": str(exc)})

    # daily reset (information: when the daily loss allowance resets)
    rt, tz, problems = firm_clock(profile)
    reset = None
    if rt and tz:
        ds, de = day_window(now, rt, tz)
        reset = {"current_day_started_utc": iso(utc(ds)), "next_reset_utc": iso(utc(de)),
                 "next_reset_firm_local": iso(de), "next_reset_sharptrader_local": iso(de.astimezone(st_tz)),
                 "minutes_to_reset": round((de - now).total_seconds() / 60.0, 1),
                 "firm_weekday_now": WEEKDAYS[now.astimezone(tz).weekday()]}
    else:
        unknowns.append({"rule": "daily_reset_time / daily_reset_timezone", "why": "; ".join(problems)})

    # DST: any offset change in the zones used above
    zones = {}
    for d in out:
        if d.get("firm_timezone"):
            zones[d["firm_timezone"]] = None
    if tz is not None:
        zones[str(tz)] = None
    dst = []
    for zn in zones:
        try:
            z = get_tz(zn)
        except ValueError:
            continue
        for tr in dst_transitions(z, now, 21):
            tr["timezone"] = zn
            dst.append(tr)
    if dst:
        notes.append("A clock change falls inside the next 21 days in a firm timezone: every deadline shifts by one hour "
                     "against UTC and against SharpTrader's clock. Re-check fixed SharpTrader times (CloseTime, TimeToStopTrade).")

    out.sort(key=lambda d: d["minutes_remaining"])
    alerts = [d["alert"] for d in out] + (["UNKNOWN"] if unknowns else [])
    return {"engine_version": ENGINE_VERSION, "as_of": iso(now), "sharptrader_utc_offset": _fmt_off(now.astimezone(st_tz).utcoffset()),
            "status": _worst(alerts), "deadlines": out, "unknown": unknowns, "daily_reset": reset,
            "dst_transitions_next_21_days": dst, "notes": notes,
            "internal_warning_minutes": cfg["deadline_warning_minutes"], "actions_taken": "none (read-only)"}


def _inside_window(now, s, tz):
    local = now.astimezone(tz)
    if s.get("weekdays") and WEEKDAYS[local.weekday()] not in s["weekdays"]:
        return False
    sh, sm, ss = parse_hhmm(s["start"])
    eh, em, es = parse_hhmm(s["end"])
    cur = local.hour * 3600 + local.minute * 60 + local.second
    a, b = sh * 3600 + sm * 60 + ss, eh * 3600 + em * 60 + es
    return (a <= cur < b) if a <= b else (cur >= a or cur < b)


# --------------------------------------------------------------------------- news

def _affects(symbol, currency, extra_map=None):
    cur = str(currency or "").upper()
    if cur in ("ALL", "*", ""):
        return True
    if cur in norm_symbol(symbol):
        return True
    for k, v in (extra_map or {}).items():
        if sym_match(symbol, k) and cur in [str(x).upper() for x in (v or [])]:
            return True
    return False


def news_check(profile, events_doc, now, symbols=None, positions=None, cfg=None):
    cfg = _cfg(cfg)
    rules_ = [n for n in list_rule(profile, "news_trading_rules") if isinstance(n, dict)]
    events = (events_doc or {}).get("events")
    st_filter = (events_doc or {}).get("sharptrader_filter") or {}
    symbols = list(symbols or [])
    positions = positions or []
    for p in positions:
        if p.get("symbol") and p["symbol"] not in symbols:
            symbols.append(p["symbol"])
    extra_map = (profile or {}).get("instrument_currency_map") or {}
    out = {"engine_version": ENGINE_VERSION, "as_of": iso(now), "rules": [], "unknown": [], "notes": [],
           "actions_taken": "none (read-only)"}
    if not rules_:
        out["status"] = "UNKNOWN"
        out["unknown"].append({"rule": "news_trading_rules", "why": "the profile holds no news rule at all (not even 'no restriction')"})
        return out
    alerts = []
    horizon = timedelta(hours=float(cfg["news_horizon_hours"]))
    for n in rules_:
        st_ = "VERIFIED" if n.get("status") == "VERIFIED" else ("NOT_APPLICABLE" if n.get("status") == "NOT_APPLICABLE" else "UNVERIFIED")
        item = {"id": n.get("id"), "rule_state": st_, "restricted": n.get("restricted"),
                "restricted_actions": n.get("restricted_actions") or [], "event_scope": n.get("event_scope")}
        if n.get("status") == "NOT_APPLICABLE" or n.get("restricted") is False:
            item.update(status="NOT_RESTRICTED", alert="INFO" if st_ != "UNVERIFIED" else "UNKNOWN")
            alerts.append(item["alert"])
            out["rules"].append(item)
            continue
        before, after = _f(n.get("window_before_seconds")), _f(n.get("window_after_seconds"))
        if n.get("restricted") is None or before is None or after is None:
            item.update(status="UNKNOWN", alert="UNKNOWN", why="rule incomplete: restricted flag or window missing")
            out["unknown"].append({"rule": "news_trading_rules[%s]" % n.get("id"), "why": item["why"]})
            alerts.append("UNKNOWN")
            out["rules"].append(item)
            continue
        item["window_before_seconds"], item["window_after_seconds"] = before, after
        # compare SharpTrader's own news window
        sb_, sa_ = _f(st_filter.get("before_seconds")), _f(st_filter.get("after_seconds"))
        if sb_ is not None and sa_ is not None:
            item["sharptrader_window_covers_rule"] = bool(sb_ >= before and sa_ >= after)
            item["sharptrader_window_seconds"] = {"before": sb_, "after": sa_}
        if events is None:
            item.update(status="UNKNOWN", alert="UNKNOWN", why="no economic calendar was supplied")
            out["unknown"].append({"rule": "news_trading_rules[%s]" % n.get("id"), "why": "economic calendar missing (get_news returned nothing usable)"})
            alerts.append("UNKNOWN")
            out["rules"].append(item)
            continue
        if not events:
            item.update(status="UNKNOWN", alert="UNKNOWN",
                        why="SharpTrader's news list is empty: restricted windows cannot be computed until the calendar is loaded")
            out["unknown"].append({"rule": "news_trading_rules[%s]" % n.get("id"), "why": item["why"]})
            alerts.append("UNKNOWN")
            out["rules"].append(item)
            continue
        scope = n.get("event_scope") or "high_impact"
        wins = []
        for e in events:
            try:
                t = parse_ts(e.get("time"))
            except Exception:
                out["unknown"].append({"rule": "news event", "why": "event without a usable time: %r" % (e.get("title"),)})
                continue
            impact = str(e.get("impact") or "").lower()
            if scope == "high_impact" and impact != "high":
                continue
            if scope == "high_and_medium_impact" and impact not in ("high", "medium"):
                continue
            if scope == "firm_list":
                titles = [str(x).lower() for x in (n.get("event_list") or [])]
                if not any(tl in str(e.get("title") or "").lower() for tl in titles):
                    continue
            start, end = t - timedelta(seconds=before), t + timedelta(seconds=after)
            if end < now or start > now + horizon:
                continue
            aff_rule = n.get("affected_instruments") or "currency_match"
            aff = [s for s in symbols if aff_rule == "all" or _affects(s, e.get("currency"), extra_map)]
            wins.append({"event": e.get("title"), "currency": e.get("currency"), "impact": e.get("impact"),
                         "event_time_utc": iso(utc(t)), "window_start_utc": iso(utc(start)), "window_end_utc": iso(utc(end)),
                         "in_window_now": bool(start <= now <= end),
                         "minutes_to_window": round((start - now).total_seconds() / 60.0, 1),
                         "minutes_to_window_end": round((end - now).total_seconds() / 60.0, 1),
                         "symbols_affected": aff,
                         "enabled_in_sharptrader": e.get("enabled"),
                         "positions_affected": [str(p.get("id") or p.get("ticket")) for p in positions if p.get("symbol") in aff]})
        wins.sort(key=lambda w: w["window_start_utc"])
        active = [w for w in wins if w["in_window_now"] and (w["symbols_affected"] or not symbols)]
        soon = [w for w in wins if not w["in_window_now"] and 0 <= w["minutes_to_window"] <= float(cfg["news_prewarning_minutes"])
                and (w["symbols_affected"] or not symbols)]
        item["windows"] = wins
        if active:
            item.update(status="IN_RESTRICTED_WINDOW", alert="CRITICAL" if any(w["positions_affected"] for w in active) and
                        ("close" in item["restricted_actions"] or "hold" in item["restricted_actions"]) else "HIGH RISK")
        elif soon:
            item.update(status="WINDOW_APPROACHING", alert="WARNING")
        else:
            item.update(status="CLEAR", alert="INFO" if st_ == "VERIFIED" else "UNKNOWN")
        alerts.append(item["alert"])
        out["rules"].append(item)
    out["status"] = _worst(alerts)
    if any(a == "UNKNOWN" for a in alerts):
        out["has_unknown"] = True
    return out


# --------------------------------------------------------------------------- progress

def _stats(rows):
    wins = [r["net"] for r in rows if r["net"] > 0]
    losses = [r["net"] for r in rows if r["net"] < 0]
    gp, gl = sum(wins), sum(losses)
    n = len(rows)
    avg_w = gp / len(wins) if wins else None
    avg_l = gl / len(losses) if losses else None
    return {
        "trades": n, "wins": len(wins), "losses": len(losses), "breakeven": n - len(wins) - len(losses),
        "win_rate_percent": _r(100.0 * len(wins) / n) if n else None,
        "net_profit": _r(gp + gl), "gross_profit": _r(gp), "gross_loss": _r(gl),
        "average_win": _r(avg_w), "average_loss": _r(avg_l),
        "profit_factor": _r(gp / abs(gl)) if gl < 0 else None,
        "risk_reward_ratio": _r(avg_w / abs(avg_l)) if avg_w is not None and avg_l else None,
        "expectancy_per_trade": _r((gp + gl) / n) if n else None,
        "largest_win": _r(max(wins)) if wins else None, "largest_loss": _r(min(losses)) if losses else None,
    }


def compute_progress(profile, state, history, now, open_positions=None, cfg=None):
    cfg = _cfg(cfg)
    gaps, notes = [], []
    sb = _f(rule_value(profile, "starting_balance"))
    closed = _closed_orders(history, profile)
    open_positions = open_positions if open_positions is not None else (state or {}).get("open_positions") or []
    rt, tz, clock_problems = firm_clock(profile)
    if clock_problems:
        gaps.append("firm_day_undefined")

    balance = _f((state or {}).get("balance"))
    equity = _f((state or {}).get("equity"))
    if balance is None and sb is not None:
        balance = sb + sum(c["net"] for c in closed)
        notes.append("Balance rebuilt from closed orders (not reported by the broker).")

    # profit target
    tr = rule(profile, "profit_target")
    target, _miss = _resolve_amount(tr.get("value"), {"starting_balance": sb})
    tgt = {"rule_state": rule_state(tr), "target_amount": _r(target)}
    if tr.get("status") == "NOT_APPLICABLE":
        tgt.update(status="NOT_APPLICABLE")
    elif target is None or sb is None or balance is None:
        tgt.update(status="UNKNOWN", missing=[m for m in (["profit_target"] if target is None else []) +
                                              (["starting_balance"] if sb is None else []) +
                                              (["balance"] if balance is None else [])])
    else:
        achieved = balance - sb
        tgt.update(status="COMPUTED", target_balance=_r(sb + target), achieved_closed=_r(achieved),
                   achieved_including_floating=_r(equity - sb) if equity is not None else None,
                   remaining=_r(max(0.0, target - achieved)), progress_percent=_r(100.0 * achieved / target),
                   reached_on_closed_balance=bool(achieved >= target),
                   open_positions=len(open_positions),
                   note="Firms normally confirm a target on closed balance with no open positions; "
                        "the prop firm dashboard decides.")

    # trading days and daily PnL in the firm's own day
    days, daily, weekly = None, [], []
    mr = rule(profile, "minimum_trading_days")
    mv = mr.get("value") if isinstance(mr.get("value"), dict) else {}
    definition = mv.get("definition") or "day_with_trade_opened"
    td = {"rule_state": rule_state(mr), "definition": definition, "required": mv.get("count")}
    if rt and tz:
        per_day = {}
        opened_days, closed_days = set(), set()
        for c in closed:
            d = firm_day_id(c["close_time"], rt, tz)
            per_day.setdefault(d, {"day": d, "net": 0.0, "trades": 0})
            per_day[d]["net"] += c["net"]
            per_day[d]["trades"] += 1
            closed_days.add(d)
            if c["open_time"]:
                opened_days.add(firm_day_id(c["open_time"], rt, tz))
        for p in open_positions:
            ot = p.get("open_time") or p.get("openTime")
            if ot:
                opened_days.add(firm_day_id(parse_ts(ot), rt, tz))
        daily = [dict(day=v["day"], net=_r(v["net"]), trades=v["trades"]) for v in sorted(per_day.values(), key=lambda v: v["day"])]
        wk = {}
        for v in daily:
            y, w, _ = datetime.fromisoformat(v["day"]).isocalendar()
            key = "%04d-W%02d" % (y, w)
            wk.setdefault(key, {"week": key, "net": 0.0, "trades": 0})
            wk[key]["net"] += v["net"]
            wk[key]["trades"] += v["trades"]
        weekly = [dict(week=v["week"], net=_r(v["net"]), trades=v["trades"]) for v in sorted(wk.values(), key=lambda v: v["week"])]
        if definition == "day_with_trade_opened":
            days = sorted(opened_days)
        elif definition == "day_with_trade_closed":
            days = sorted(closed_days)
        elif definition == "day_with_any_trade_activity":
            days = sorted(opened_days | closed_days)
        elif definition == "profitable_day_min_percent":
            thr = (_f(mv.get("min_profit_percent")) or 0.0) / 100.0 * (sb or 0.0)
            days = sorted(d for d, v in per_day.items() if v["net"] >= thr and v["net"] > 0)
        else:
            days = sorted(opened_days)
            notes.append("Unknown trading-day definition %r: counted days with an opened trade." % definition)
        td.update(completed=len(days), days=days)
        if mr.get("status") == "NOT_APPLICABLE":
            td.update(status="NOT_APPLICABLE", remaining=0)
        elif mv.get("count") is None:
            td.update(status="UNKNOWN", remaining=None)
        else:
            td.update(status="COMPUTED", remaining=max(0, int(mv["count"]) - len(days)))
    else:
        td.update(status="UNKNOWN", completed=None, remaining=None, why="; ".join(clock_problems))

    # deadline
    dl = {"status": "UNKNOWN"}
    er, dr = rule(profile, "evaluation_deadline"), rule(profile, "maximum_evaluation_duration")
    dv = dr.get("value") if isinstance(dr.get("value"), dict) else {}
    deadline = None
    if er.get("value"):
        deadline = parse_ts(er["value"])
    elif dv.get("days") and profile.get("challenge_started_at"):
        deadline = parse_ts(profile["challenge_started_at"]) + timedelta(days=float(dv["days"]))
    if deadline is not None:
        dl = {"status": "COMPUTED", "deadline_utc": iso(utc(deadline)),
              "days_remaining": round((deadline - now).total_seconds() / 86400.0, 2)}
    elif dv.get("unlimited") is True or dr.get("status") == "NOT_APPLICABLE":
        dl = {"status": "NOT_APPLICABLE", "note": "No time limit recorded in the profile."}

    # statistics
    stats = _stats(closed)
    running, peak, max_dd = (sb or 0.0), (sb or 0.0), 0.0
    for c in closed:
        running += c["net"]
        peak = max(peak, running)
        max_dd = max(max_dd, peak - running)
    stats["max_drawdown_closed_balance"] = _r(max_dd)
    stats["max_drawdown_note"] = ("Peak-to-trough on closed balance only. Intraday equity drawdown cannot be rebuilt "
                                  "from closed orders and is NOT the firm's drawdown figure.")
    by_strategy = {}
    for c in closed:
        by_strategy.setdefault(c["strategy"] or "unassigned", []).append(c)
    strat_stats = [dict(strategy=k, **_stats(v)) for k, v in sorted(by_strategy.items())]

    # consistency rules
    consistency = []
    total_profit = sum(v["net"] for v in daily) if daily else None
    best_day = max(daily, key=lambda v: v["net"]) if daily else None
    cs_state = list_state(profile, "consistency_rules")
    if cs_state == "NOT_ANALYSED":
        gaps.append("consistency_rules_not_analysed")
        consistency.append({"id": None, "type": None, "threshold_percent": None, "rule_state": "UNVERIFIED", "status": "UNKNOWN",
                            "why": "consistency rules were not analysed: the profile records neither a rule nor a statement "
                                   "that the firm has none"})
    elif cs_state == "NOT_FOUND":
        notes.append("No consistency rule was found in the firm's official sources (UNVERIFIED): confirm with the firm.")
    elif cs_state == "NONE_STATED":
        notes.append("Consistency: the firm states it has no consistency rule.")
    for c in list_items(profile, "consistency_rules"):
        row = {"id": c.get("id"), "type": c.get("type"), "threshold_percent": c.get("threshold_percent"),
               "rule_state": "VERIFIED" if c.get("status") == "VERIFIED" else "UNVERIFIED"}
        thr = _f(c.get("threshold_percent"))
        if c.get("type") == "max_best_day_profit_share":
            if not daily or thr is None:
                row.update(status="UNKNOWN", why="no daily results or no threshold")
            elif total_profit is None or total_profit <= 0 or best_day["net"] <= 0:
                row.update(status="NOT_EVALUABLE", why="total profit is not positive yet")
            else:
                share = 100.0 * best_day["net"] / total_profit
                row.update(status="COMPLIANT" if share <= thr else "VIOLATION", best_day=best_day["day"],
                           best_day_profit=_r(best_day["net"]), best_day_share_percent=_r(share),
                           total_profit_needed_to_comply=_r(best_day["net"] / (thr / 100.0)))
        elif c.get("type") == "max_single_trade_profit_share":
            if not closed or thr is None or stats["net_profit"] is None or stats["net_profit"] <= 0 or not stats["largest_win"]:
                row.update(status="NOT_EVALUABLE" if closed else "UNKNOWN")
            else:
                share = 100.0 * stats["largest_win"] / stats["net_profit"]
                row.update(status="COMPLIANT" if share <= thr else "VIOLATION", largest_trade_share_percent=_r(share))
        else:
            row.update(status="UNKNOWN", why="this consistency type is not computed by the engine; evaluate it by hand")
        consistency.append(row)

    # risk-budget consistency (is the way of trading compatible with the loss allowance?)
    budget = {"status": "UNKNOWN"}
    dlim, _m = _resolve_amount(rule_value(profile, "daily_loss_limit"), _bases(profile, state or {}))
    if dlim and stats["trades"]:
        avg_l, big_l = stats["average_loss"], stats["largest_loss"]
        worst_day = min(daily, key=lambda v: v["net"]) if daily else None
        budget = {
            "status": "COMPUTED", "daily_loss_limit_amount": _r(dlim),
            "average_loss_percent_of_daily_limit": _r(100.0 * abs(avg_l) / dlim) if avg_l else None,
            "largest_loss_percent_of_daily_limit": _r(100.0 * abs(big_l) / dlim) if big_l else None,
            "worst_day_percent_of_daily_limit": _r(100.0 * abs(worst_day["net"]) / dlim) if worst_day and worst_day["net"] < 0 else 0.0,
            "average_losses_that_fit_in_daily_limit": int(dlim // abs(avg_l)) if avg_l else None,
            "note": "Descriptive only. It says how the past losses compare with the allowance; it is not a forecast.",
        }

    pace = None
    if tgt.get("status") == "COMPUTED" and days and tgt["remaining"] and tgt["remaining"] > 0:
        avg_day = (balance - sb) / len(days) if len(days) else None
        if avg_day and avg_day > 0:
            pace = {"average_net_per_trading_day": _r(avg_day),
                    "trading_days_at_that_average": _r(tgt["remaining"] / avg_day, 1),
                    "note": "Arithmetic on past results only: not a prediction and not a guarantee of completion."}

    return {"engine_version": ENGINE_VERSION, "as_of": iso(now), "balance": _r(balance), "equity": _r(equity),
            "starting_balance": _r(sb), "profit_target": tgt, "trading_days": td, "evaluation_deadline": dl,
            "statistics": stats, "by_strategy": strat_stats, "daily_pnl": daily, "weekly_pnl": weekly,
            "consistency": consistency, "risk_budget": budget, "pace_illustration": pace,
            "data_gaps": gaps, "notes": notes, "actions_taken": "none (read-only)"}


# --------------------------------------------------------------------------- preflight

def _chk(n, name, status, detail, required=True, data=None):
    d = {"n": n, "check": name, "status": status, "detail": detail, "required": required}
    if data:
        d.update(data)
    return d


def _policy_for(profile, category):
    for s in list_rule(profile, "restricted_strategies"):
        if isinstance(s, dict) and s.get("category") == category:
            return s
    return None


def preflight(profile, state, trade, now, context=None, cfg=None):
    """15 checks for ONE proposed order. PASS / WARN / BLOCK / UNKNOWN / NA per check."""
    cfg = _cfg(cfg)
    ctx = context or {}
    checks = []
    risk = compute_risk(profile, state, cfg)
    symbol = trade.get("symbol")
    side = str(trade.get("side") or "").upper()

    # 1 instrument permitted
    ir = rule(profile, "instrument_restrictions")
    st_, iv = rule_state(ir), ir.get("value") if isinstance(ir.get("value"), dict) else None
    if st_ == "NOT_APPLICABLE":
        checks.append(_chk(1, "Instrument permitted", "PASS", "The profile records no instrument restriction."))
    elif iv is None:
        checks.append(_chk(1, "Instrument permitted", "WARN" if st_ == "UNVERIFIED_NOT_FOUND" else "UNKNOWN",
                           "No instrument rule was found in the official sources; confirm with the firm."
                           if st_ == "UNVERIFIED_NOT_FOUND" else "The instrument rule is not usable (%s)." % st_))
    else:
        mode = iv.get("mode") or "none"
        listed = any(sym_match(symbol, x) for x in (iv.get("symbols") or []))
        cls_listed = bool(trade.get("asset_class")) and str(trade["asset_class"]).lower() in [str(x).lower() for x in (iv.get("asset_classes") or [])]
        if mode == "allowlist":
            okk = listed or cls_listed
            if not okk and not trade.get("asset_class") and iv.get("asset_classes") and not iv.get("symbols"):
                res = ("UNKNOWN", "The firm allows asset classes %s; the asset class of %s was not supplied." % (iv.get("asset_classes"), symbol))
            else:
                res = ("PASS", "%s is on the allowed list." % symbol) if okk else ("BLOCK", "%s is not on the firm's allowed list." % symbol)
        elif mode == "blocklist":
            res = ("BLOCK", "%s is prohibited by the firm." % symbol) if (listed or cls_listed) else ("PASS", "%s is not on the prohibited list." % symbol)
        else:
            res = ("PASS", "No instrument restriction.")
        if st_ != "VERIFIED" and res[0] == "PASS":
            res = ("WARN", res[1] + " (rule not verified)")
        checks.append(_chk(1, "Instrument permitted", res[0], res[1]))

    # 2 account allowed to trade now
    acct = str((state or {}).get("account_status") or "unknown").lower()
    probs, unk = [], []
    if acct in ("breached", "failed", "disabled", "closed", "passed_pending_review"):
        probs.append("account status is %s" % acct)
    elif acct == "unknown":
        unk.append("account status at the firm was not supplied")
    if risk["daily"].get("breached") or risk["overall"].get("breached"):
        probs.append("a loss limit is already at or beyond its floor")
    ts_state = list_state(profile, "trading_session_restrictions")
    if ts_state == "NOT_ANALYSED":
        unk.append("permitted trading hours were not analysed in the rules profile")
    for s in list_items(profile, "trading_session_restrictions"):
        if not (s.get("start") and s.get("end") and s.get("timezone")):
            unk.append("trading-hours rule %s is incomplete (start, end or timezone missing)" % s.get("id"))
            continue
        if not _applies(s.get("applies_to"), symbol, trade.get("asset_class")):
            continue
        inside = _inside_window(now, s, get_tz(s["timezone"]))
        if s.get("type") == "allowed_window" and not inside:
            probs.append("outside the allowed trading window %s-%s %s" % (s["start"], s["end"], s["timezone"]))
        if s.get("type") == "blocked_window" and inside:
            probs.append("inside the blocked trading window %s-%s %s" % (s["start"], s["end"], s["timezone"]))
    er = rule(profile, "evaluation_deadline")
    if er.get("value"):
        try:
            if parse_ts(er["value"]) < now:
                probs.append("the evaluation deadline has passed")
        except ValueError:
            unk.append("evaluation deadline unreadable")
    if probs:
        checks.append(_chk(2, "Account allowed to trade now", "BLOCK", "; ".join(probs)))
    elif unk:
        checks.append(_chk(2, "Account allowed to trade now", "UNKNOWN", "; ".join(unk)))
    else:
        checks.append(_chk(2, "Account allowed to trade now", "PASS", "Account active, no loss limit breached, %s." % (
            "inside permitted hours" if ts_state == "HAS_ITEMS" else
            "the firm states no trading-hours restriction" if ts_state == "NONE_STATED" else
            "no trading-hours rule was found in the official sources (unverified)")))

    # 3 order size
    pr = rule(profile, "maximum_position_size")
    pst, pv = rule_state(pr), pr.get("value") if isinstance(pr.get("value"), dict) else None
    lots = _f(trade.get("volume_lots"))
    if pst == "NOT_APPLICABLE":
        checks.append(_chk(3, "Order size permitted", "PASS", "The profile records no position size limit."))
    elif pv is None:
        checks.append(_chk(3, "Order size permitted", "WARN" if pst == "UNVERIFIED_NOT_FOUND" else "UNKNOWN",
                           "No position size rule was found in the official sources; confirm with the firm."
                           if pst == "UNVERIFIED_NOT_FOUND" else "The position size rule is not usable."))
    elif lots is None:
        checks.append(_chk(3, "Order size permitted", "UNKNOWN", "The order size in lots was not supplied (convert FIX units to lots first)."))
    else:
        per = None
        for k, v in (pv.get("per_symbol") or {}).items():
            if sym_match(symbol, k):
                per = _f((v or {}).get("max_lots_per_order"))
        cap = per if per is not None else _f(pv.get("max_lots_per_order"))
        if cap is None:
            checks.append(_chk(3, "Order size permitted", "PASS" if pst == "VERIFIED" else "WARN", "No per-order lot limit in the profile."))
        elif lots > cap:
            checks.append(_chk(3, "Order size permitted", "BLOCK", "%.2f lots exceeds the firm's %.2f lots per order." % (lots, cap)))
        else:
            checks.append(_chk(3, "Order size permitted", "PASS" if pst == "VERIFIED" else "WARN",
                               "%.2f lots is within %.2f lots per order%s." % (lots, cap, "" if pst == "VERIFIED" else " (rule not verified)")))

    # 4 leverage
    lr = rule(profile, "maximum_leverage")
    lst, lv = rule_state(lr), lr.get("value") if isinstance(lr.get("value"), dict) else None
    notional = _f(trade.get("notional_account_currency"))
    open_notional = _f(ctx.get("open_notional_account_currency"))
    eq = _f((state or {}).get("equity"))
    max_lev = None
    if lv:
        cls = str(trade.get("asset_class") or "").lower()
        max_lev = _f((lv.get("by_asset_class") or {}).get(cls)) or _f(lv.get("default"))
    free_margin = _f(((state or {}).get("margin") or {}).get("free"))
    need_margin = _f(trade.get("margin_required"))
    required4 = lst == "VERIFIED"
    if need_margin is not None and free_margin is not None:
        ok4 = need_margin <= free_margin
        checks.append(_chk(4, "Leverage / margin sufficient", "PASS" if ok4 else "BLOCK",
                           "Margin needed %.2f, free margin %.2f." % (need_margin, free_margin), required=required4))
    elif max_lev and notional is not None and eq:
        total = notional + (open_notional or 0.0)
        used = total / eq
        if used > max_lev:
            checks.append(_chk(4, "Leverage / margin sufficient", "BLOCK",
                               "Total notional %.0f is %.1fx equity; the firm's maximum leverage is 1:%g." % (total, used, max_lev), required=required4))
        else:
            checks.append(_chk(4, "Leverage / margin sufficient", "PASS" if open_notional is not None else "WARN",
                               "Total notional %.0f is %.1fx equity (maximum 1:%g)%s." % (
                                   total, used, max_lev, "" if open_notional is not None else "; notional of the open positions was not supplied"),
                               required=required4))
    else:
        checks.append(_chk(4, "Leverage / margin sufficient", "UNKNOWN",
                           "Margin and leverage are not exposed by the SharpTrader MCP tools; supply margin_required and free margin "
                           "from the platform, or notional and the firm's leverage.", required=required4))

    # 5 stop-loss
    sr = rule(profile, "stop_loss_requirement")
    sst, sv = rule_state(sr), sr.get("value") if isinstance(sr.get("value"), dict) else {}
    entry, stop = _f(trade.get("entry_price")), _f(trade.get("stop_loss_price"))
    kind = trade.get("stop_kind") or ("none" if stop is None else "unknown")
    if stop is None:
        if sv.get("required") is True:
            checks.append(_chk(5, "Stop-loss appropriate", "BLOCK", "The firm requires a stop-loss and the order has none."))
        else:
            checks.append(_chk(5, "Stop-loss appropriate", "WARN", "No stop-loss: the loss of this trade is not bounded.", required=False))
    elif entry is not None and ((side == "BUY" and stop >= entry) or (side == "SELL" and stop <= entry)):
        checks.append(_chk(5, "Stop-loss appropriate", "WARN", "The stop is on the wrong side of the entry price for a %s." % side))
    elif kind == "hidden" and sv.get("must_be_at_broker") is True:
        checks.append(_chk(5, "Stop-loss appropriate", "BLOCK",
                           "The firm requires the stop at the broker; this stop would be held inside SharpTrader (hidden)."))
    elif kind == "hidden":
        checks.append(_chk(5, "Stop-loss appropriate", "WARN",
                           "Hidden stop: it works only while SharpTrader is connected and the strategy is running.", required=False))
    else:
        checks.append(_chk(5, "Stop-loss appropriate", "PASS" if sst in ("VERIFIED", "NOT_APPLICABLE") else "WARN",
                           "Stop present on the correct side%s." % ("" if sst in ("VERIFIED", "NOT_APPLICABLE") else " (stop-loss rule not verified)"),
                           required=False))

    # 6 maximum expected loss
    max_loss = _f(trade.get("max_loss"))
    vppu = _f(trade.get("value_per_price_unit"))
    costs = (_f(trade.get("estimated_costs")) or 0.0) + (_f(trade.get("stop_slippage_estimate")) or 0.0)
    if max_loss is None and entry is not None and stop is not None and vppu is not None:
        max_loss = abs(entry - stop) * vppu + costs
    rr = rule(profile, "maximum_risk_per_trade")
    rst = rule_state(rr)
    cap6, _m6 = _resolve_amount(rr.get("value"), _bases(profile, state or {}))
    if max_loss is None:
        checks.append(_chk(6, "Maximum expected loss", "UNKNOWN",
                           "Cannot bound the loss: needs entry, stop and the money value of a 1.0 price move for this size."))
    elif cap6 is not None and max_loss > cap6:
        checks.append(_chk(6, "Maximum expected loss", "BLOCK", "Expected loss %.2f exceeds the firm's risk per trade %.2f." % (max_loss, cap6),
                           data={"max_expected_loss": _r(max_loss)}))
    else:
        tail = ""
        stat6 = "PASS"
        if cap6 is not None:
            tail = " (firm limit %.2f%s)" % (cap6, "" if rst == "VERIFIED" else ", not verified")
            stat6 = "PASS" if rst == "VERIFIED" else "WARN"
        elif rst == "UNVERIFIED_NOT_FOUND":
            tail = " (no risk-per-trade rule found in the official sources)"
        checks.append(_chk(6, "Maximum expected loss", stat6, "Expected loss at the stop incl. costs: %.2f%s." % (max_loss, tail),
                           data={"max_expected_loss": _r(max_loss)}))

    # 7 / 8 drawdown limits
    def dd_check(n, label, block):
        if block.get("status") == "NOT_APPLICABLE":
            return _chk(n, label, "PASS", "No such limit in this challenge.")
        if block.get("status") != "COMPUTED":
            return _chk(n, label, "UNKNOWN", "Cannot compute: missing %s." % ", ".join(block.get("missing") or ["data"]))
        if max_loss is None:
            return _chk(n, label, "UNKNOWN", "The trade's maximum loss is unknown.")
        if not risk["open_risk"]["bounded"]:
            return _chk(n, label, "UNKNOWN", "Open positions without an effective stop make the combined worst case unbounded.")
        p = block.get("projection") or {}
        after = (p.get("remaining_after_stops_and_buffer") or 0.0) - max_loss
        alone = block["remaining"] - max_loss
        limit_amount = block["limit_amount"] or 0.0
        proj_consumed = max(0.0, (1.0 - ((p.get("projected_value_if_stops_execute") or block["measured_value"]) - max_loss - block["floor"]) / limit_amount) * 100.0) if limit_amount else None
        data = {"remaining_now": block["remaining"], "remaining_after_all_stops_buffer_and_this_trade": _r(after),
                "projected_consumed_percent": _r(proj_consumed)}
        if alone <= 0:
            return _chk(n, label, "BLOCK", "This trade alone could take the account to the limit (remaining %.2f, loss %.2f)." % (block["remaining"], max_loss), data=data)
        if after <= 0:
            return _chk(n, label, "BLOCK", "With the open positions at their stops, the internal buffer and this trade, the limit would be reached "
                                           "(left: %.2f)." % after, data=data)
        if block.get("provisional") or block.get("floor_is_lower_bound") or risk["confidence"] in ("REDUCED", "LOW"):
            return _chk(n, label, "WARN", "Room left after the worst case: %.2f, but the figures are %s." % (
                after, "provisional (rule not verified)" if block.get("provisional") else
                ("a lower bound for the trailing floor" if block.get("floor_is_lower_bound") else "based on rebuilt, not broker-reported, equity")), data=data)
        if proj_consumed is not None and proj_consumed >= float(cfg["preflight_warn_consumption_percent"]):
            return _chk(n, label, "WARN", "Worst case would consume %.0f%% of the allowance (internal warning level %.0f%%)." % (
                proj_consumed, cfg["preflight_warn_consumption_percent"]), data=data)
        return _chk(n, label, "PASS", "Room left after the worst case: %.2f." % after, data=data)

    checks.append(dd_check(7, "Daily drawdown limit", risk["daily"]))
    checks.append(dd_check(8, "Overall drawdown limit", risk["overall"]))

    # 9 maximum exposure
    orr = rule(profile, "maximum_open_positions")
    ost, ovv = rule_state(orr), orr.get("value") if isinstance(orr.get("value"), dict) else {}
    open_n = len((state or {}).get("open_positions") or [])
    open_lots = sum(_f(p.get("volume_lots")) or 0.0 for p in ((state or {}).get("open_positions") or []))
    lots_known = all(_f(p.get("volume_lots")) is not None for p in ((state or {}).get("open_positions") or []))
    probs9, unk9, verified9 = [], [], True
    if _f(ovv.get("max_positions")) is not None and open_n + 1 > ovv["max_positions"]:
        probs9.append("%d open positions + this one exceeds the firm's maximum of %g" % (open_n, ovv["max_positions"]))
    tot_cap = _f((pv or {}).get("max_total_lots")) if pv else None
    if tot_cap is not None:
        if lots is None or not lots_known:
            unk9.append("total lots cannot be summed (lots missing for the order or an open position)")
        elif open_lots + lots > tot_cap:
            probs9.append("total %.2f lots exceeds the firm's %.2f lots" % (open_lots + lots, tot_cap))
    if ost not in ("VERIFIED", "NOT_APPLICABLE") or pst not in ("VERIFIED", "NOT_APPLICABLE"):
        verified9 = False
    if probs9:
        checks.append(_chk(9, "Maximum exposure", "BLOCK", "; ".join(probs9)))
    elif unk9:
        checks.append(_chk(9, "Maximum exposure", "UNKNOWN", "; ".join(unk9)))
    else:
        checks.append(_chk(9, "Maximum exposure", "PASS" if verified9 else "WARN",
                           "Within the exposure limits in the profile%s." % ("" if verified9 else " (exposure rules not fully verified)")))

    # 10 news
    planned = parse_ts(trade["planned_open_time"]) if trade.get("planned_open_time") else now
    nres = news_check(profile, ctx.get("news"), planned, symbols=[symbol], cfg=cfg)
    hit, soon, unk10, restricted_any = [], [], [], False
    for r_ in nres["rules"]:
        if r_.get("restricted") and "open" in (r_.get("restricted_actions") or ["open"]):
            restricted_any = True
            if r_.get("status") == "IN_RESTRICTED_WINDOW":
                hit += [w["event"] for w in r_.get("windows", []) if w["in_window_now"] and w["symbols_affected"]]
            elif r_.get("status") == "WINDOW_APPROACHING":
                soon += [w["event"] for w in r_.get("windows", []) if w["symbols_affected"]]
            elif r_.get("status") == "UNKNOWN":
                unk10.append(r_.get("why") or "news rule cannot be evaluated")
    if nres.get("status") == "UNKNOWN" and not nres["rules"]:
        checks.append(_chk(10, "News restrictions", "UNKNOWN", "The profile holds no news rule."))
    elif hit:
        checks.append(_chk(10, "News restrictions", "BLOCK", "Inside the restricted news window: %s." % "; ".join(str(h) for h in hit)))
    elif unk10:
        checks.append(_chk(10, "News restrictions", "UNKNOWN", "; ".join(sorted(set(unk10)))))
    elif soon:
        checks.append(_chk(10, "News restrictions", "WARN", "A restricted news window starts within %g minutes: %s." % (
            cfg["news_prewarning_minutes"], "; ".join(str(s) for s in soon))))
    else:
        unverified_news = any(r_.get("rule_state") == "UNVERIFIED" for r_ in nres["rules"])
        checks.append(_chk(10, "News restrictions", "WARN" if unverified_news else "PASS",
                           ("No restricted window now%s." % (" (news rule not verified)" if unverified_news else ""))
                           if restricted_any else "The firm does not restrict opening trades around news%s." % (
                               " (not verified)" if unverified_news else "")))

    # 11 holding time
    hold = _f(trade.get("expected_hold_seconds"))
    dls = compute_deadlines(profile, planned, ctx.get("sharptrader_utc_offset"),
                            positions=[{"id": "proposed", "symbol": symbol, "asset_class": trade.get("asset_class"),
                                        "open_time": iso(planned)}], cfg=cfg)
    probs11, warns11, unk11 = [], [], []
    for d in dls["deadlines"]:
        if d["kind"] not in ("weekend_close", "overnight_close", "mandatory_close") or not d["open_positions_affected"]:
            continue
        if hold is None:
            if d["minutes_remaining"] <= max(cfg["deadline_warning_minutes"]):
                warns11.append("%s in %.0f min and the expected holding time was not supplied" % (d["label"], d["minutes_remaining"]))
        elif hold / 60.0 >= d["minutes_remaining"]:
            probs11.append("expected to be open past '%s' (%s)" % (d["label"], human(d["at_firm_local"])))
    for u in dls["unknown"]:
        if u["rule"].startswith(("weekend", "overnight", "mandatory_close_times")):
            unk11.append(u["why"])
    mh = rule(profile, "minimum_holding_time")
    mhv = mh.get("value") if isinstance(mh.get("value"), dict) else {}
    if _f(mhv.get("seconds")) is not None:
        if hold is None:
            warns11.append("the firm has a minimum holding time of %gs and the expected holding time was not supplied" % mhv["seconds"])
        elif hold < mhv["seconds"]:
            (probs11 if mhv.get("applies", "every_trade") == "every_trade" else warns11).append(
                "expected holding time %gs is below the firm's minimum of %gs" % (hold, mhv["seconds"]))
    if probs11:
        checks.append(_chk(11, "Holding-time restrictions", "BLOCK", _cap("; ".join(probs11)) + "."))
    elif unk11:
        checks.append(_chk(11, "Holding-time restrictions", "UNKNOWN", _cap("; ".join(sorted(set(unk11)))) + "."))
    elif warns11:
        checks.append(_chk(11, "Holding-time restrictions", "WARN", _cap("; ".join(warns11)) + "."))
    else:
        checks.append(_chk(11, "Holding-time restrictions", "PASS", "No holding-time rule is hit by this order as described."))

    # 12 strategy prohibitions
    cats = trade.get("strategy_categories")
    if cats is None:
        checks.append(_chk(12, "Strategy-specific prohibitions", "UNKNOWN",
                           "The strategy category of this order was not supplied (discretionary, latency_arbitrage, ...)."))
    elif list_state(profile, "restricted_strategies") == "NOT_ANALYSED":
        checks.append(_chk(12, "Strategy-specific prohibitions", "UNKNOWN", "The profile holds no list of prohibited strategies."))
    else:
        probs12, warns12 = [], []
        for c in cats:
            pol = _policy_for(profile, c)
            if pol is None:
                if c != "discretionary":
                    warns12.append("%s: not covered by the profile" % c)
                continue
            if pol.get("policy") == "prohibited":
                # an unverified prohibition still blocks: the strictest reading applies until the firm confirms otherwise
                probs12.append("%s is prohibited by the firm%s" % (
                    c, "" if pol.get("status") == "VERIFIED" else " (rule not verified - strictest reading applied)"))
            elif pol.get("policy") == "conditional":
                warns12.append("%s is allowed only under conditions: %s" % (c, pol.get("conditions") or "see the rule"))
            elif pol.get("policy") == "not_mentioned" or pol.get("status") != "VERIFIED":
                warns12.append("%s: the firm's position is not verified" % c)
        if probs12:
            checks.append(_chk(12, "Strategy-specific prohibitions", "BLOCK", "; ".join(probs12)))
        elif warns12:
            checks.append(_chk(12, "Strategy-specific prohibitions", "WARN", "; ".join(warns12)))
        else:
            checks.append(_chk(12, "Strategy-specific prohibitions", "PASS", "No prohibited strategy category applies."))

    # 13 sessions healthy
    sess = None
    for s in ctx.get("sessions") or []:
        if s.get("name") == trade.get("session"):
            sess = s
    if sess is None:
        checks.append(_chk(13, "Quote and trade sessions healthy", "UNKNOWN", "Session status for %r was not supplied." % trade.get("session")))
    else:
        bad = []
        if str(sess.get("quote_status") or sess.get("quoteStatus")) != "CONNECTED":
            bad.append("quotes %s" % (sess.get("quote_status") or sess.get("quoteStatus")))
        if str(sess.get("trade_status") or sess.get("tradeStatus")) != "CONNECTED":
            bad.append("trading %s" % (sess.get("trade_status") or sess.get("tradeStatus")))
        lt = sess.get("last_tick") or sess.get("lastTick")
        if lt:
            age = (now - parse_ts(lt)).total_seconds()
            if age > float(cfg["stale_tick_seconds"]):
                bad.append("last tick %.0fs old" % age)
        if bad:
            checks.append(_chk(13, "Quote and trade sessions healthy", "UNKNOWN",
                               "Session %s is not healthy (%s): market data cannot be trusted and a position could not be managed." % (
                                   trade.get("session"), ", ".join(bad)), data={"operational_failure": True}))
        else:
            checks.append(_chk(13, "Quote and trade sessions healthy", "PASS", "Quotes and trading connected, ticks fresh."))

    # 14 spread
    spread, max_spread = _f(ctx.get("spread_points")), _f(ctx.get("max_acceptable_spread_points"))
    if spread is None:
        checks.append(_chk(14, "Current spread acceptable", "UNKNOWN", "The current spread was not supplied "
                           "(get_strategy_instruments live=true shows it only for instruments a strategy trades).", required=False))
    elif max_spread is None:
        checks.append(_chk(14, "Current spread acceptable", "WARN", "Spread is %g points; no acceptable maximum was given." % spread, required=False))
    elif spread > max_spread:
        checks.append(_chk(14, "Current spread acceptable", "WARN", "Spread %g points is above the acceptable %g points." % (spread, max_spread), required=False))
    else:
        checks.append(_chk(14, "Current spread acceptable", "PASS", "Spread %g points is within %g points." % (spread, max_spread), required=False))

    # 15 correlated positions
    corr = ctx.get("correlated_positions")
    if corr is None:
        same = [p for p in ((state or {}).get("open_positions") or []) if sym_match(p.get("symbol"), symbol)]
        corr = [str(p.get("id") or p.get("ticket")) for p in same]
        basis = "same instrument only (currency overlap was not supplied)"
    else:
        basis = "supplied by the caller"
    tot_risk = (risk["open_risk"]["additional_loss_if_all_effective_stops_execute"] or 0.0) + (max_loss or 0.0)
    if corr:
        checks.append(_chk(15, "Correlated positions", "WARN",
                           "%d open position(s) move with this trade (%s): %s. Combined loss at all stops incl. this trade: %s." % (
                               len(corr), basis, ", ".join(corr), "%.2f" % tot_risk if risk["open_risk"]["bounded"] and max_loss is not None else "not bounded"),
                           required=False))
    else:
        checks.append(_chk(15, "Correlated positions", "PASS", "No open position in the same instrument (%s)." % basis, required=False))

    statuses = [c["status"] for c in checks]
    if "BLOCK" in statuses:
        verdict = "BLOCKED — RULE VIOLATION"
    elif any(c["status"] == "UNKNOWN" and c["required"] for c in checks):
        verdict = "UNKNOWN — INSUFFICIENT DATA"
    elif any(s in ("WARN", "UNKNOWN") for s in statuses):
        verdict = "WARNING — MANUAL REVIEW REQUIRED"
    else:
        verdict = "APPROVED FOR CONSIDERATION"
    return {"engine_version": ENGINE_VERSION, "as_of": iso(now), "trade": trade, "verdict": verdict, "checks": checks,
            "counts": {s: statuses.count(s) for s in ("PASS", "WARN", "BLOCK", "UNKNOWN")},
            "meaning": VERDICT_MEANING[verdict],
            "risk_snapshot": {"daily_remaining": risk["daily"].get("remaining"), "overall_remaining": risk["overall"].get("remaining"),
                              "confidence": risk["confidence"]},
            "actions_taken": "none (read-only; no order was sent)"}


# --------------------------------------------------------------------------- settings matrix

def _row(rule_key, rule_name, requirement, setting, status, action, strategy=None, source=None, limitation=None):
    return {"rule_key": rule_key, "rule": rule_name, "requirement": requirement, "setting": setting, "status": status,
            "required_action": action, "strategy": strategy, "source_tools": source or [], "limitation": limitation}


def _hhmm_to_sec(s):
    h, m, sec = parse_hhmm(s)
    return h * 3600 + m * 60 + sec


def settings_matrix(profile, facts, now, cfg=None):
    cfg = _cfg(cfg)
    rows = []
    st_off = (facts.get("sharptrader") or {}).get("local_utc_offset")
    st_tz = parse_offset(st_off)
    acct_sessions = set(profile.get("sharptrader_sessions") or [])
    strategies = [s for s in (facts.get("strategies") or [])
                  if not acct_sessions or acct_sessions & set(s.get("trade_sessions") or [])]
    news = facts.get("news") or {}
    T_SET, T_INS, T_NEWS = ["get_strategy_settings"], ["get_strategy_instruments"], ["get_news"]

    if not strategies:
        rows.append(_row("-", "Strategies on this account", "-", "No SharpTrader strategy trades on the session(s) linked to this profile.",
                         "NOT APPLICABLE", "Nothing to validate. Manual trades are checked by the Trade Preflight skill.",
                         source=["list_strategies"]))

    # ---- news
    nrules = [n for n in list_rule(profile, "news_trading_rules") if isinstance(n, dict)]
    if not nrules:
        rows.append(_row("news_trading_rules", "News trading", "UNKNOWN - no news rule in the profile",
                         "News filter: %s" % _news_setting_text(news, strategies), "UNKNOWN",
                         "Verify the firm's news rule (Rules Analyzer) before relying on any news setting.", source=T_NEWS + T_SET))
    for n in nrules:
        if n.get("status") == "NOT_APPLICABLE" or n.get("restricted") is False:
            rows.append(_row("news_trading_rules", "News trading", "No restriction%s" % ("" if n.get("status") != "UNVERIFIED" else " (UNVERIFIED)"),
                             "News filter: %s" % _news_setting_text(news, strategies),
                             "NOT APPLICABLE" if n.get("status") != "UNVERIFIED" else "UNKNOWN",
                             "None." if n.get("status") != "UNVERIFIED" else "Confirm with the firm that news trading is unrestricted.",
                             source=T_NEWS + T_SET))
            continue
        before, after = _f(n.get("window_before_seconds")), _f(n.get("window_after_seconds"))
        req = "No %s from %s s before to %s s after %s events%s" % (
            " / ".join(n.get("restricted_actions") or ["trading"]), _g(before), _g(after),
            (n.get("event_scope") or "restricted").replace("_", " "), "" if n.get("status") == "VERIFIED" else " (UNVERIFIED)")
        if n.get("restricted") is None or before is None or after is None:
            rows.append(_row("news_trading_rules", "News trading", "UNKNOWN - rule incomplete", _news_setting_text(news, strategies),
                             "UNKNOWN", "Complete the news rule with the firm before trading around news.", source=T_NEWS + T_SET))
            continue
        for s in strategies:
            label = s.get("label")
            setting = "UseNewsFilter=%s, NewsAction=%s; News tab window %s s before / %s s after; %s events loaded, %s enabled" % (
                s.get("use_news_filter"), s.get("news_action"), _g(news.get("before_seconds")), _g(news.get("after_seconds")),
                _g(news.get("event_count")), _g(news.get("enabled_count")))
            if not s.get("use_news_filter"):
                rows.append(_row("news_trading_rules", "News trading", req, setting, "VIOLATION",
                                 "Set UseNewsFilter=true and NewsAction=1 ('don't trade on news') on this strategy, window at least %s s / %s s, "
                                 "and load the calendar. Needs approval; the strategy must be stopped to change it." % (_g(before), _g(after)),
                                 strategy=label, source=T_SET + T_NEWS))
            elif s.get("news_action") == 0:
                rows.append(_row("news_trading_rules", "News trading", req, setting, "VIOLATION",
                                 "NewsAction=0 means 'trade ONLY in the news window' - the opposite of the rule. Change to NewsAction=1. Needs approval.",
                                 strategy=label, source=T_SET + T_NEWS))
            else:
                problems = []
                if _f(news.get("before_seconds")) is None or _f(news.get("after_seconds")) is None:
                    problems.append("News tab window not read")
                else:
                    if news["before_seconds"] < before:
                        problems.append("window before the event is %s s, the rule needs %s s" % (_g(news["before_seconds"]), _g(before)))
                    if news["after_seconds"] < after:
                        problems.append("window after the event is %s s, the rule needs %s s" % (_g(news["after_seconds"]), _g(after)))
                if not _f(news.get("event_count")):
                    problems.append("the news list is empty, so the filter has nothing to act on")
                elif not _f(news.get("enabled_count")):
                    problems.append("no event is enabled")
                if (n.get("event_scope") or "high_impact") in ("high_impact", "high_and_medium_impact") and news.get("include_high") is False:
                    problems.append("high-impact events are filtered out of the list")
                too_short = [p for p in problems if "the rule needs" in p]
                exits = [a for a in (n.get("restricted_actions") or []) if a != "open"]
                lim = None
                if exits:
                    lim = ("SharpTrader's news filter only stops NEW entries. The rule also restricts %s, which no setting prevents: "
                           "stops and take-profits can still execute inside the window." % " / ".join(exits))
                if too_short:
                    rows.append(_row("news_trading_rules", "News trading", req, setting, "VIOLATION",
                                     "Widen the News tab window: %s. Needs approval (update_news_settings)." % "; ".join(too_short),
                                     strategy=label, source=T_SET + T_NEWS, limitation=lim))
                elif problems or lim or n.get("status") != "VERIFIED":
                    acts = []
                    if problems:
                        acts.append("Fix: %s." % "; ".join(problems))
                    if lim:
                        acts.append("Add a pre-news check (Session Guardian) for open positions.")
                    if n.get("status") != "VERIFIED":
                        acts.append("Verify the news rule with the firm.")
                    rows.append(_row("news_trading_rules", "News trading", req, setting, "WARNING", " ".join(acts),
                                     strategy=label, source=T_SET + T_NEWS, limitation=lim))
                else:
                    rows.append(_row("news_trading_rules", "News trading", req, setting, "COMPLIANT", "None.",
                                     strategy=label, source=T_SET + T_NEWS))

    # ---- weekend / overnight / mandatory closes
    try:
        dls = compute_deadlines(profile, now, st_off, cfg=cfg)
    except ValueError as exc:
        dls = {"deadlines": [], "unknown": [{"rule": "deadlines", "why": str(exc)}], "dst_transitions_next_21_days": []}
    margin = float(cfg["close_before_deadline_margin_minutes"])

    def compare_deadline(rule_key, name, d, rs):
        """One closure deadline against every strategy's CloseOn<Day> / CloseTime, on SharpTrader's clock."""
        at_st = parse_ts(d["at_sharptrader_local"])
        verified = rs == "VERIFIED"
        req = "Positions closed by %s (%s) = %s on SharpTrader's clock%s" % (
            human(d["at_firm_local"]), d["firm_timezone"], at_st.strftime("%a %H:%M:%S"), "" if verified else " (UNVERIFIED)")
        need_days = [WEEKDAYS[at_st.weekday()]]
        if d.get("weekdays"):
            # a recurring deadline: move each firm weekday by the day shift the next occurrence shows on SharpTrader's clock
            shift = (at_st.weekday() - parse_ts(d["at_firm_local"]).weekday()) % 7
            need_days = [WEEKDAYS[(WEEKDAYS.index(w) + shift) % 7] for w in d["weekdays"] if w in WEEKDAYS]
            req += "; applies on %s (firm weekdays)" % ", ".join(d["weekdays"])
        limit_sec = at_st.hour * 3600 + at_st.minute * 60 + at_st.second - margin * 60
        if limit_sec < 0:
            rows.append(_row(rule_key, name, req, "Not compared", "UNKNOWN",
                             "The deadline falls within %g minutes after midnight on SharpTrader's clock, so the safe close time is on the "
                             "previous SharpTrader day. Compare the strategies' CloseOn<Day> / CloseTime by hand." % margin, source=T_SET))
            return
        for s in strategies:
            label = s.get("label")
            cod = s.get("close_on_days")
            if cod is None:
                stop = s.get("time_to_stop")
                rows.append(_row(rule_key, name, req, "No close-by-weekday setting for strategy type %s; TimeToStopTrade=%s" % (s.get("type"), stop),
                                 "WARNING", "No SharpTrader setting closes this strategy's positions at the deadline. Use the Session Guardian "
                                            "warnings (60 and 15 minutes before) and close by hand, or stop new entries earlier with TimeToStopTrade.",
                                 strategy=label, source=T_SET,
                                 limitation="No corresponding parameter for this strategy type: external monitoring is the control."))
                continue
            missing = [w for w in need_days if not cod.get(w)]
            ct = s.get("close_time")
            setting = "%s, CloseTime=%s (SharpTrader clock, UTC%s)" % (
                ", ".join("CloseOn%s=%s" % (w.title(), bool(cod.get(w))) for w in need_days), ct, st_off or "+00:00")
            if missing:
                rows.append(_row(rule_key, name, req, setting, "WARNING",
                                 "Auto-close is off for %s. Enable %s with CloseTime no later than %s. Needs approval; strategy must be stopped." % (
                                     ", ".join(missing), ", ".join("CloseOn%s" % w.title() for w in missing), _sec_to_hhmm(limit_sec)),
                                 strategy=label, source=T_SET))
            elif ct is None:
                rows.append(_row(rule_key, name, req, setting, "UNKNOWN", "CloseTime was not read.", strategy=label, source=T_SET))
            elif _hhmm_to_sec(ct) > limit_sec + margin * 60:
                rows.append(_row(rule_key, name, req, setting, "VIOLATION",
                                 "CloseTime %s is AFTER the firm deadline %s. Set it to %s or earlier. Needs approval." % (
                                     ct, at_st.strftime("%H:%M:%S"), _sec_to_hhmm(limit_sec)), strategy=label, source=T_SET))
            elif _hhmm_to_sec(ct) > limit_sec:
                rows.append(_row(rule_key, name, req, setting, "WARNING",
                                 "CloseTime %s leaves less than the internal %g-minute margin before the deadline %s." % (
                                     ct, margin, at_st.strftime("%H:%M:%S")), strategy=label, source=T_SET))
            else:
                extra = ""
                stat = "COMPLIANT" if verified else "WARNING"
                if dls.get("dst_transitions_next_21_days"):
                    stat, extra = "WARNING", " A clock change in the firm's timezone is due within 21 days: CloseTime is a fixed SharpTrader time and must be re-checked then."
                rows.append(_row(rule_key, name, req, setting, stat,
                                 ("None." if stat == "COMPLIANT" else ("Verify the rule with the firm." if not verified else "Re-check on the clock-change date.")) + extra,
                                 strategy=label, source=T_SET))

    def close_rows(kind, rule_key, name):
        r_ = rule(profile, rule_key)
        rs, v = rule_state(r_), r_.get("value") if isinstance(r_.get("value"), dict) else None
        if rs == "NOT_APPLICABLE" or (v and v.get("allowed") is True):
            rows.append(_row(rule_key, name, "Allowed%s" % ("" if rs in ("VERIFIED", "NOT_APPLICABLE") else " (UNVERIFIED)"),
                             "Auto-close settings not required", "NOT APPLICABLE" if rs in ("VERIFIED", "NOT_APPLICABLE") else "UNKNOWN",
                             "None." if rs in ("VERIFIED", "NOT_APPLICABLE") else "Confirm with the firm.", source=T_SET))
            return
        dl = [d for d in dls["deadlines"] if d["kind"] == kind and d.get("stage") != "PAST_DUE"]
        if not v or v.get("allowed") is None or not dl:
            why = "; ".join(u["why"] for u in dls["unknown"] if u["rule"].startswith(rule_key)) or "rule not in the profile"
            rows.append(_row(rule_key, name, "UNKNOWN - %s" % why, "Not compared", "UNKNOWN",
                             "Get the exact deadline (day, time, timezone) confirmed by the firm.", source=T_SET))
            return
        compare_deadline(rule_key, name, dl[0], rs)

    close_rows("weekend_close", "weekend_holding_allowed", "Weekend holding")
    close_rows("overnight_close", "overnight_holding_allowed", "Overnight holding")

    # ---- mandatory close times (list rule: an empty list is "not analysed")
    mc_state = list_state(profile, "mandatory_close_times")
    if mc_state == "NOT_ANALYSED":
        rows.append(_row("mandatory_close_times", "Mandatory close times", "UNKNOWN - not analysed", "Not compared", "UNKNOWN",
                         "Run the Rules Analyzer: record the firm's mandatory close times, or that it has none.", source=T_SET))
    elif mc_state == "NOT_FOUND":
        rows.append(_row("mandatory_close_times", "Mandatory close times", "Not found in the official sources (UNVERIFIED)", "Not compared",
                         "UNKNOWN", "Confirm with the firm whether positions must be closed at set times.", source=T_SET))
    elif mc_state == "NONE_STATED":
        rows.append(_row("mandatory_close_times", "Mandatory close times", "None stated by the firm", "Auto-close settings not required",
                         "NOT APPLICABLE", "None.", source=T_SET))
    for d in dls["deadlines"]:
        if d["kind"] == "mandatory_close" and d.get("stage") != "PAST_DUE":
            compare_deadline("mandatory_close_times", d.get("label") or "Mandatory close", d, d.get("rule_state"))
    for u in dls["unknown"]:
        if u["rule"].startswith("mandatory_close_times["):
            rows.append(_row("mandatory_close_times", "Mandatory close times", "UNKNOWN - %s (%s)" % (u["why"], u["rule"]), "Not compared",
                             "UNKNOWN", "Get the exact time and timezone confirmed by the firm.", source=T_SET))

    # ---- trading session windows (list rule: an empty list is "not analysed")
    def _windows_text():
        parts = []
        for s in strategies:
            ts, te, ivs = s.get("time_to_start"), s.get("time_to_stop"), s.get("trading_intervals") or []
            free = ts in (None, "00:00:00") and te in (None, "00:00:00") and not ivs
            parts.append("%s: %s" % (s.get("label"), "no time restriction" if free else (", ".join(ivs) if ivs else "%s-%s" % (ts, te))))
        return "; ".join(parts) or "no strategies"

    ts_state = list_state(profile, "trading_session_restrictions")
    if ts_state in ("NOT_ANALYSED", "NOT_FOUND"):
        rows.append(_row("trading_session_restrictions", "Trading hours",
                         "UNKNOWN - not analysed" if ts_state == "NOT_ANALYSED" else "Not found in the official sources (UNVERIFIED)",
                         "Trading windows (SharpTrader clock): %s" % _windows_text(), "UNKNOWN",
                         "Run the Rules Analyzer: record the firm's permitted trading hours, or that it sets none." if ts_state == "NOT_ANALYSED"
                         else "Confirm with the firm whether trading hours are restricted.", source=T_SET + T_INS))
    elif ts_state == "NONE_STATED":
        rows.append(_row("trading_session_restrictions", "Trading hours", "No restriction stated by the firm",
                         "Trading windows (SharpTrader clock): %s" % _windows_text(), "NOT APPLICABLE", "None.", source=T_SET + T_INS))
    for sres in list_items(profile, "trading_session_restrictions"):
        req = "%s %s-%s %s%s" % ("Trade only" if sres.get("type") == "allowed_window" else "No trading", sres.get("start"), sres.get("end"),
                                 sres.get("timezone"), "" if sres.get("status") == "VERIFIED" else " (UNVERIFIED)")
        for s in strategies:
            ts, te = s.get("time_to_start"), s.get("time_to_stop")
            ivs = s.get("trading_intervals") or []
            unrestricted = (ts in (None, "00:00:00") and te in (None, "00:00:00")) and not ivs
            setting = "TimeToStartTrade=%s, TimeToStopTrade=%s, TradingIntervals=%s" % (ts, te, ivs or "none")
            if unrestricted:
                rows.append(_row("trading_session_restrictions", "Trading hours", req, setting + " (no time restriction set)", "VIOLATION",
                                 "The strategy may trade at any hour. Set its trading window inside the firm's permitted hours "
                                 "(convert to SharpTrader's clock, UTC%s). Needs approval." % (st_off or "+00:00"),
                                 strategy=s.get("label"), source=T_SET + T_INS))
            else:
                rows.append(_row("trading_session_restrictions", "Trading hours", req, setting, "WARNING",
                                 "A window is set; compare it with the firm's hours on SharpTrader's clock and re-check at every clock change.",
                                 strategy=s.get("label"), source=T_SET + T_INS))

    # ---- instruments, size, stops, risk per trade
    ir = rule(profile, "instrument_restrictions")
    ist, iv = rule_state(ir), ir.get("value") if isinstance(ir.get("value"), dict) else None
    pr = rule(profile, "maximum_position_size")
    pst, pv = rule_state(pr), pr.get("value") if isinstance(pr.get("value"), dict) else None
    sr = rule(profile, "stop_loss_requirement")
    sst, sv = rule_state(sr), sr.get("value") if isinstance(sr.get("value"), dict) else None
    rr = rule(profile, "maximum_risk_per_trade")
    rst = rule_state(rr)
    risk_cap, _mm = _resolve_amount(rr.get("value"), {"starting_balance": _f(rule_value(profile, "starting_balance")),
                                                     "current_balance": _f(facts.get("balance")), "current_equity": _f(facts.get("equity"))})
    for s in strategies:
        label = s.get("label")
        ins = [i for i in (s.get("instruments") or []) if i.get("enabled")]
        if not ins:
            rows.append(_row("instrument_restrictions", "Instruments", "-", "No enabled instrument row", "NOT APPLICABLE",
                             "None.", strategy=label, source=T_INS))
            continue
        # instruments
        syms = sorted(set(i.get("symbol") for i in ins))
        if ist == "NOT_APPLICABLE":
            rows.append(_row("instrument_restrictions", "Instruments", "No restriction", "Enabled: %s" % ", ".join(syms), "COMPLIANT", "None.", strategy=label, source=T_INS))
        elif iv is None:
            rows.append(_row("instrument_restrictions", "Instruments", "UNKNOWN - rule not verified", "Enabled: %s" % ", ".join(syms), "UNKNOWN",
                             "Verify which instruments the firm permits.", strategy=label, source=T_INS))
        else:
            mode, listed = iv.get("mode") or "none", iv.get("symbols") or []
            bad = [y for y in syms if (mode == "allowlist" and listed and not any(sym_match(y, x) for x in listed))
                   or (mode == "blocklist" and any(sym_match(y, x) for x in listed))]
            req = {"allowlist": "Only: %s" % ", ".join(listed + (iv.get("asset_classes") or [])),
                   "blocklist": "Not: %s" % ", ".join(listed + (iv.get("asset_classes") or [])), "none": "No restriction"}.get(mode, mode)
            if bad:
                rows.append(_row("instrument_restrictions", "Instruments", req, "Enabled: %s" % ", ".join(syms), "VIOLATION",
                                 "Disable %s on this strategy (Enabled=false). Needs approval." % ", ".join(bad), strategy=label, source=T_INS))
            elif mode == "allowlist" and not listed and iv.get("asset_classes"):
                rows.append(_row("instrument_restrictions", "Instruments", req, "Enabled: %s" % ", ".join(syms), "UNKNOWN",
                                 "The firm lists asset classes, not symbols: confirm each enabled symbol belongs to a permitted class.", strategy=label, source=T_INS))
            else:
                rows.append(_row("instrument_restrictions", "Instruments", req, "Enabled: %s" % ", ".join(syms),
                                 "COMPLIANT" if ist == "VERIFIED" else "WARNING", "None." if ist == "VERIFIED" else "Verify the rule with the firm.",
                                 strategy=label, source=T_INS))
        # size
        if pst == "NOT_APPLICABLE":
            rows.append(_row("maximum_position_size", "Position size", "No limit", _lots_text(ins), "COMPLIANT", "None.", strategy=label, source=T_INS))
        elif pv is None:
            rows.append(_row("maximum_position_size", "Position size", "UNKNOWN - rule not verified", _lots_text(ins), "UNKNOWN",
                             "Verify the firm's maximum position size.", strategy=label, source=T_INS))
        else:
            cap = _f(pv.get("max_lots_per_order"))
            over, unknown_units = [], []
            for i in ins:
                l_ = _f(i.get("volume_lots"))
                per = cap
                for k, v2 in (pv.get("per_symbol") or {}).items():
                    if sym_match(i.get("symbol"), k) and _f((v2 or {}).get("max_lots_per_order")) is not None:
                        per = _f(v2["max_lots_per_order"])
                if l_ is None:
                    unknown_units.append(i.get("symbol"))
                elif per is not None and l_ > per:
                    over.append("%s %.2f lots > %.2f" % (i.get("symbol"), l_, per))
            req = "Max %s lots per order%s" % (_g(cap), "" if pst == "VERIFIED" else " (UNVERIFIED)")
            if over:
                rows.append(_row("maximum_position_size", "Position size", req, _lots_text(ins), "VIOLATION",
                                 "Reduce: %s. Needs approval (update_strategy_instruments)." % "; ".join(over), strategy=label, source=T_INS))
            elif unknown_units:
                rows.append(_row("maximum_position_size", "Position size", req, _lots_text(ins), "UNKNOWN",
                                 "Volume units for %s could not be converted to lots (FIX sessions trade in units). Confirm the contract size." % ", ".join(sorted(set(unknown_units))),
                                 strategy=label, source=T_INS, limitation="SharpTrader MCP does not expose contract sizes."))
            else:
                grow = s.get("flags", {}).get("lot_growth")
                rows.append(_row("maximum_position_size", "Position size", req, _lots_text(ins) + (" - lot growth settings active: %s" % grow if grow else ""),
                                 ("COMPLIANT" if pst == "VERIFIED" else "WARNING") if not grow else "WARNING",
                                 ("None." if pst == "VERIFIED" else "Verify the rule with the firm.") if not grow else
                                 "Lots can grow beyond the base size (%s): compute the largest possible order and compare it with the limit." % grow,
                                 strategy=label, source=T_INS))
        # stops
        no_stop = [i.get("symbol") for i in ins if not (_f(i.get("stop_loss_points")) or 0) > 0]
        kinds = sorted(set(i.get("stop_kind") or "unknown" for i in ins))
        setting = "StopLoss points: %s; stop kind: %s" % (", ".join("%s=%s" % (i.get("symbol"), _g(i.get("stop_loss_points"))) for i in ins), "/".join(kinds))
        if sv is None and sst != "NOT_APPLICABLE":
            rows.append(_row("stop_loss_requirement", "Protective stop", "UNKNOWN - rule not verified", setting,
                             "WARNING" if (no_stop or "hidden" in kinds) else "UNKNOWN",
                             ("Instruments without a stop: %s. " % ", ".join(no_stop) if no_stop else "") +
                             ("Stops are hidden (held in SharpTrader, not at the broker). " if "hidden" in kinds else "") +
                             "Verify whether the firm requires a stop and where it must sit.", strategy=label, source=T_INS))
        else:
            required = bool((sv or {}).get("required"))
            at_broker = (sv or {}).get("must_be_at_broker") is True
            req = ("Stop-loss required%s" % (" at the broker" if at_broker else "")) if required else "No stop-loss requirement"
            if required and no_stop:
                rows.append(_row("stop_loss_requirement", "Protective stop", req, setting, "VIOLATION",
                                 "Set StopLoss on: %s. Needs approval." % ", ".join(no_stop), strategy=label, source=T_INS))
            elif required and at_broker and "hidden" in kinds:
                rows.append(_row("stop_loss_requirement", "Protective stop", req, setting, "VIOLATION",
                                 "The strategy's stops are hidden inside SharpTrader; this session cannot place them at the broker. "
                                 "The requirement cannot be met with this setup.", strategy=label, source=T_INS + ["list_non_toxic_orders"],
                                 limitation="sessionsWithBrokerStopLoss does not list this session."))
            elif no_stop or "hidden" in kinds:
                rows.append(_row("stop_loss_requirement", "Protective stop", req, setting, "WARNING",
                                 ("No stop on: %s. " % ", ".join(no_stop) if no_stop else "") +
                                 ("Hidden stops protect only while SharpTrader is connected and the strategy is running." if "hidden" in kinds else ""),
                                 strategy=label, source=T_INS))
            else:
                rows.append(_row("stop_loss_requirement", "Protective stop", req, setting, "COMPLIANT", "None.", strategy=label, source=T_INS))
        # risk per trade
        worst = [(i.get("symbol"), _f(i.get("worst_case_loss_per_trade"))) for i in ins]
        setting = "Loss at the stop per trade: %s" % ", ".join("%s=%s" % (a, _m(b)) for a, b in worst)
        if rst == "NOT_APPLICABLE":
            rows.append(_row("maximum_risk_per_trade", "Risk per trade", "No limit", setting, "NOT APPLICABLE", "None.", strategy=label, source=T_INS))
        elif risk_cap is None:
            rows.append(_row("maximum_risk_per_trade", "Risk per trade", "UNKNOWN - %s" % ("no such rule found" if rst == "UNVERIFIED_NOT_FOUND" else "rule not usable"),
                             setting, "UNKNOWN", "Confirm with the firm whether a maximum risk per trade applies.", strategy=label, source=T_INS))
        else:
            over = ["%s %.2f > %.2f" % (a, b, risk_cap) for a, b in worst if b is not None and b > risk_cap]
            unk = [a for a, b in worst if b is None]
            req = "Max %.2f per trade%s" % (risk_cap, "" if rst == "VERIFIED" else " (UNVERIFIED)")
            if over:
                rows.append(_row("maximum_risk_per_trade", "Risk per trade", req, setting, "VIOLATION",
                                 "Reduce lots or the stop distance: %s. Needs approval." % "; ".join(over), strategy=label, source=T_INS))
            elif unk:
                rows.append(_row("maximum_risk_per_trade", "Risk per trade", req, setting, "UNKNOWN",
                                 "Loss per trade could not be computed for %s (no stop or unknown contract value)." % ", ".join(unk), strategy=label, source=T_INS))
            else:
                rows.append(_row("maximum_risk_per_trade", "Risk per trade", req, setting, "COMPLIANT" if rst == "VERIFIED" else "WARNING",
                                 "None." if rst == "VERIFIED" else "Verify the rule with the firm.", strategy=label, source=T_INS))

    # ---- loss guards (outcome rules: settings can only back them up)
    for rule_key, name in (("daily_loss_limit", "Daily loss limit"), ("maximum_loss_limit", "Overall loss limit")):
        r_ = rule(profile, rule_key)
        rs = rule_state(r_)
        if rs == "NOT_APPLICABLE":
            continue
        v = r_.get("value") if isinstance(r_.get("value"), dict) else None
        req = ("%s %s%s" % (_g(v.get("amount")), "%" if v.get("unit") == "percent" else profile.get("account_currency", ""),
                            "" if rs == "VERIFIED" else " (UNVERIFIED)")) if v else "UNKNOWN - rule not verified"
        for s in strategies:
            em, ec = s.get("equity_manager") or {}, s.get("equity_control") or {}
            guards = []
            if em.get("enabled"):
                guards.append("equity manager on, maxLoss=%s %s" % (_g(em.get("max_loss")), em.get("units")))
            if ec.get("enabled"):
                guards.append("equity control on, MaxEquityLossPercent=%s, MaxEquityLossValue=%s, EquityLowBarrrier=%s" % (
                    _g(ec.get("max_loss_percent")), _g(ec.get("max_loss_value")), _g(ec.get("low_barrier"))))
            lim = ("SharpTrader's guards are per strategy and use the strategy's own equity baseline; they do not apply the firm's "
                   "method (reset time, day-start reference, trailing peak) and their behaviour at the trigger is not described by the MCP tools.")
            if not guards:
                rows.append(_row(rule_key, name, req, "equity manager off%s" % ("; equity control off" if "enabled" in ec else ""), "WARNING",
                                 "No native guard backs this limit. The Risk Guardian's monitoring is the control; consider an equity-manager "
                                 "maxLoss well inside the firm limit as a backstop (needs approval).", strategy=s.get("label"), source=T_SET, limitation=lim))
            else:
                rows.append(_row(rule_key, name, req, "; ".join(guards), "WARNING",
                                 "A native guard exists but is not the firm's calculation: keep the Risk Guardian's monitoring and confirm "
                                 "in SharpTrader what the guard does when it triggers.", strategy=s.get("label"), source=T_SET, limitation=lim))

    # ---- prohibited strategies, EA, hedging
    restricted = list_items(profile, "restricted_strategies")
    rs_state = list_state(profile, "restricted_strategies")
    for s in strategies:
        label = s.get("label")
        cats = s.get("categories")
        setting = "type %s; categories: %s; evidence: %s" % (s.get("type"), ", ".join(cats) if cats else "not classified",
                                                              "; ".join(s.get("category_evidence") or []) or "none recorded")
        if rs_state == "NONE_STATED":
            rows.append(_row("restricted_strategies", "Prohibited strategies", "The firm states it prohibits no strategy type", setting,
                             "NOT APPLICABLE", "None.", strategy=label, source=["list_strategies"] + T_SET))
        elif rs_state == "NOT_FOUND":
            rows.append(_row("restricted_strategies", "Prohibited strategies", "Not found in the official sources (UNVERIFIED)", setting, "UNKNOWN",
                             "Confirm with the firm which strategy types are prohibited before running this strategy.",
                             strategy=label, source=["list_strategies"] + T_SET))
        elif not restricted:
            rows.append(_row("restricted_strategies", "Prohibited strategies", "UNKNOWN - the profile has no list", setting, "UNKNOWN",
                             "Run the Rules Analyzer: the firm's prohibited-strategy list is required before this strategy may be called compliant.",
                             strategy=label, source=["list_strategies"] + T_SET))
        elif not cats:
            rows.append(_row("restricted_strategies", "Prohibited strategies", "%d categories recorded" % len(restricted), setting, "UNKNOWN",
                             "Classify the strategy from its settings (references/strategy-classification.md).", strategy=label, source=["list_strategies"] + T_SET))
        else:
            hits, cond, unver = [], [], []
            for c in cats:
                pol = _policy_for(profile, c)
                if not pol:
                    unver.append("%s (not covered by the profile)" % c)
                elif pol.get("policy") == "prohibited":
                    hits.append("%s%s" % (c, "" if pol.get("status") == "VERIFIED" else " (UNVERIFIED rule)"))
                elif pol.get("policy") == "conditional":
                    cond.append("%s: %s" % (c, pol.get("conditions") or "conditions apply"))
                elif pol.get("policy") == "not_mentioned" or pol.get("status") != "VERIFIED":
                    unver.append("%s (firm's position not verified)" % c)
            req = "Prohibited: %s" % (", ".join(x.get("category") for x in restricted if x.get("policy") == "prohibited") or "none recorded")
            if hits:
                rows.append(_row("restricted_strategies", "Prohibited strategies", req, setting, "VIOLATION",
                                 "This strategy falls under a prohibited category (%s). Do not run it on this account. There is no setting that makes a "
                                 "prohibited strategy compliant; the only routes are a permitted strategy or written permission from the firm." % ", ".join(hits),
                                 strategy=label, source=["list_strategies"] + T_SET))
            elif cond or unver:
                rows.append(_row("restricted_strategies", "Prohibited strategies", req, setting, "WARNING" if cond else "UNKNOWN",
                                 " ".join((["Conditions: %s." % "; ".join(cond)] if cond else []) +
                                          (["Confirm with the firm: %s." % "; ".join(unver)] if unver else [])),
                                 strategy=label, source=["list_strategies"] + T_SET))
            else:
                rows.append(_row("restricted_strategies", "Prohibited strategies", req, setting, "COMPLIANT", "None.", strategy=label,
                                 source=["list_strategies"] + T_SET))
        masking = s.get("flags", {}).get("masking")
        if masking:
            rows.append(_row("restricted_strategies", "Order-flow altering options", "Not a compliance control",
                             "Active: %s" % ", ".join(masking), "WARNING",
                             "These options change how the order flow looks. They never make a prohibited strategy compliant and must not be "
                             "used to hide activity from the firm.", strategy=label, source=T_SET))

    ear = rule(profile, "expert_advisor_rules")
    eas, eav = rule_state(ear), ear.get("value") if isinstance(ear.get("value"), dict) else None
    running = [s.get("label") for s in strategies if str(s.get("status")).lower() == "running"]
    setting = "%d automated strateg%s on the account (%d running)" % (len(strategies), "y" if len(strategies) == 1 else "ies", len(running))
    if strategies:
        if eav is None:
            rows.append(_row("expert_advisor_rules", "Automated trading", "UNKNOWN - rule not verified", setting, "UNKNOWN",
                             "Verify that the firm permits automated trading on this account type.", source=["list_strategies"]))
        elif eav.get("allowed") is False:
            rows.append(_row("expert_advisor_rules", "Automated trading", "Not allowed%s" % ("" if eas == "VERIFIED" else " (UNVERIFIED)"), setting, "VIOLATION",
                             "The firm does not permit automated trading: SharpTrader strategies must not trade this account.", source=["list_strategies"]))
        elif eav.get("allowed") == "conditional":
            rows.append(_row("expert_advisor_rules", "Automated trading", "Conditional: %s" % (eav.get("conditions") or "see the rule"), setting, "WARNING",
                             "Check each condition against the strategies above.", source=["list_strategies"]))
        else:
            rows.append(_row("expert_advisor_rules", "Automated trading", "Allowed%s" % ("" if eas == "VERIFIED" else " (UNVERIFIED)"), setting,
                             "COMPLIANT" if eas == "VERIFIED" else "WARNING", "None." if eas == "VERIFIED" else "Verify with the firm.", source=["list_strategies"]))

    hr = rule(profile, "hedging_rules")
    hs, hv = rule_state(hr), hr.get("value") if isinstance(hr.get("value"), dict) else None
    for s in strategies:
        if not (s.get("two_leg") or s.get("opens_opposite_positions")):
            continue
        same = s.get("single_session") is True
        setting = "two-leg strategy (%s); legs on %s" % (s.get("type"), "the same account" if same else "different accounts: %s" % ", ".join(s.get("trade_sessions") or []))
        key = "same_account" if same else "across_accounts"
        pol = (hv or {}).get(key)
        if hv is None or pol in (None, "not_mentioned"):
            rows.append(_row("hedging_rules", "Hedging", "UNKNOWN - rule not verified", setting, "UNKNOWN",
                             "Verify the firm's hedging rule (same account and across accounts).", strategy=s.get("label"), source=T_SET))
        elif pol == "prohibited":
            rows.append(_row("hedging_rules", "Hedging", "%s hedging prohibited%s" % (key.replace("_", " "), "" if hs == "VERIFIED" else " (UNVERIFIED)"), setting, "VIOLATION",
                             "This strategy opens opposite positions %s, which the firm prohibits. Do not run it on this account." % ("on one account" if same else "across accounts"),
                             strategy=s.get("label"), source=T_SET))
        else:
            rows.append(_row("hedging_rules", "Hedging", "%s hedging %s" % (key.replace("_", " "), pol), setting,
                             "COMPLIANT" if (pol == "allowed" and hs == "VERIFIED") else "WARNING",
                             "None." if (pol == "allowed" and hs == "VERIFIED") else "Check the conditions / verify with the firm.", strategy=s.get("label"), source=T_SET))

    # ---- minimum holding time
    mh = rule(profile, "minimum_holding_time")
    ms, mv = rule_state(mh), mh.get("value") if isinstance(mh.get("value"), dict) else None
    flow = facts.get("flow") or {}
    if ms != "NOT_APPLICABLE":
        if mv is None or _f(mv.get("seconds")) is None:
            rows.append(_row("minimum_holding_time", "Minimum holding time", "UNKNOWN - %s" % ("no such rule found" if ms == "UNVERIFIED_NOT_FOUND" else "rule not verified"),
                             _flow_text(flow), "UNKNOWN", "Confirm with the firm whether a minimum holding time or a short-trade share limit applies.",
                             source=["get_flow_profile"] + T_SET))
        else:
            need = float(mv["seconds"])
            req = "Trades held at least %s s%s" % (_g(need), "" if ms == "VERIFIED" else " (UNVERIFIED)")
            p10, med = _f(flow.get("hold_p10_seconds")), _f(flow.get("hold_median_seconds"))
            measured_short = (p10 is not None and p10 < need)
            for s in strategies:
                mol = _f(s.get("min_order_lifetime_seconds"))
                setting = "MinOrdLifetime=%s s; measured: %s" % (_g(mol), _flow_text(flow))
                if measured_short:
                    rows.append(_row("minimum_holding_time", "Minimum holding time", req, setting, "VIOLATION",
                                     "At least 10%% of the account's closed trades were shorter than %s s (10th percentile %.0f s). "
                                     "Raise the minimum order lifetime to %s s or more. Needs approval." % (_g(need), p10, _g(need)),
                                     strategy=s.get("label"), source=["get_flow_profile"] + T_SET))
                elif mol is None:
                    rows.append(_row("minimum_holding_time", "Minimum holding time", req, setting, "UNKNOWN",
                                     "This strategy type shows no minimum-lifetime setting; holding time can only be checked after the fact (get_flow_profile).",
                                     strategy=s.get("label"), source=["get_flow_profile"] + T_SET, limitation="No corresponding parameter."))
                elif mol < need:
                    rows.append(_row("minimum_holding_time", "Minimum holding time", req, setting, "VIOLATION",
                                     "MinOrdLifetime %s s is below the firm's %s s. Needs approval." % (_g(mol), _g(need)), strategy=s.get("label"), source=T_SET))
                else:
                    rows.append(_row("minimum_holding_time", "Minimum holding time", req, setting,
                                     "COMPLIANT" if ms == "VERIFIED" and p10 is not None else "WARNING",
                                     "None." if ms == "VERIFIED" and p10 is not None else "Keep checking the measured holding times; stops can close a trade earlier than the minimum lifetime.",
                                     strategy=s.get("label"), source=["get_flow_profile"] + T_SET))

    # ---- rules no SharpTrader setting represents
    lvr = rule(profile, "maximum_leverage")
    if rule_state(lvr) != "NOT_APPLICABLE":
        rows.append(_row("maximum_leverage", "Leverage", _short(lvr), "Not exposed by the SharpTrader MCP tools", "UNKNOWN",
                         "Read the account leverage and margin from the trading platform.", source=[],
                         limitation="Missing read tool: account information (leverage, margin)."))
    cpr = rule(profile, "copy_trading_rules")
    if rule_state(cpr) != "NOT_APPLICABLE":
        rows.append(_row("copy_trading_rules", "Copy trading", _short(cpr), "Cannot be determined from SharpTrader (it sees one installation only)", "UNKNOWN",
                         "State to the firm how the account is traded; identical trades across accounts are visible to the firm, not to this tool.", source=[]))
    for key, nm in (("profit_target", "Profit target"), ("minimum_trading_days", "Minimum trading days")):
        rows.append(_row(key, nm, _short(rule(profile, key)), "Outcome rule: no setting applies", "NOT APPLICABLE",
                         "Tracked by the Challenge Performance Tracker.", source=["get_order_history", "get_performance"]))
    cs_state = list_state(profile, "consistency_rules")
    if cs_state == "HAS_ITEMS":
        rows.append(_row("consistency_rules", "Consistency", "%d rule(s) in the profile" % len(list_items(profile, "consistency_rules")),
                         "Outcome rule: no setting applies", "NOT APPLICABLE", "Tracked by the Challenge Performance Tracker.", source=["get_order_history"]))
    elif cs_state == "NONE_STATED":
        rows.append(_row("consistency_rules", "Consistency", "The firm states it has no consistency rule", "Outcome rule: no setting applies",
                         "NOT APPLICABLE", "None.", source=["get_order_history"]))
    else:
        rows.append(_row("consistency_rules", "Consistency",
                         "UNKNOWN - not analysed" if cs_state == "NOT_ANALYSED" else "Not found in the official sources (UNVERIFIED)",
                         "Outcome rule: no setting applies", "UNKNOWN",
                         "Run the Rules Analyzer: record the firm's consistency rules, or that it has none." if cs_state == "NOT_ANALYSED"
                         else "Confirm with the firm whether a consistency rule applies.", source=["get_order_history"]))

    counts = {}
    for r_ in rows:
        counts[r_["status"]] = counts.get(r_["status"], 0) + 1
    if counts.get("VIOLATION"):
        overall = "VIOLATION"
    elif counts.get("UNKNOWN"):
        overall = "UNKNOWN"
    elif counts.get("WARNING"):
        overall = "WARNING"
    else:
        overall = "COMPLIANT"
    return {"engine_version": ENGINE_VERSION, "as_of": iso(now), "overall": overall, "counts": counts, "rows": rows,
            "sharptrader_utc_offset": st_off or "+00:00",
            "note": "COMPLIANT overall is reported only when no row is UNKNOWN, WARNING or VIOLATION. "
                    "No setting was changed: every required action needs the user's explicit approval.",
            "actions_taken": "none (read-only)"}


def _g(x):
    v = _f(x)
    if v is None:
        return "n/a" if x is None else str(x)
    return ("%d" % v) if v == int(v) else ("%g" % v)


def _sec_to_hhmm(sec):
    sec = int(max(0, sec))
    return "%02d:%02d:%02d" % (sec // 3600, (sec % 3600) // 60, sec % 60)


def _lots_text(ins):
    def one(i):
        t = "%s=%s%s" % (i.get("symbol"), _g(i.get("volume")), " %s" % i.get("volume_units") if i.get("volume_units") else "")
        lots = _f(i.get("volume_lots"))
        if lots is not None and i.get("volume_units") != "lots":
            t += " (%s lots)" % (("%.4g" % lots) if lots >= 0.0001 else "under 0.0001")
        return t
    return "Volume per order: %s" % ", ".join(one(i) for i in ins)


def _m(x):
    """Money for a sentence: two decimals, and never a misleading 0.00 for a tiny amount."""
    v = _f(x)
    if v is None:
        return "n/a"
    return "under 0.01" if 0 < abs(v) < 0.005 else "%.2f" % v


def _news_setting_text(news, strategies):
    on = [s.get("label") for s in strategies if s.get("use_news_filter")]
    return "%d of %d strategies use the news filter; window %s s / %s s; %s events loaded" % (
        len(on), len(strategies), _g(news.get("before_seconds")), _g(news.get("after_seconds")), _g(news.get("event_count")))


def _flow_text(flow):
    if not flow:
        return "no measured holding times supplied"
    return "median hold %s s, 10th percentile %s s, %s%% closed within 60 s (%s trades, %s)" % (
        _g(flow.get("hold_median_seconds")), _g(flow.get("hold_p10_seconds")), _g(flow.get("held_under_60s_percent")),
        _g(flow.get("trades")), flow.get("period") or "period not stated")


def _short(r):
    st = rule_state(r)
    v = r.get("value")
    if st == "NOT_APPLICABLE":
        return "No such rule"
    if v is None:
        return "UNKNOWN - %s" % ("not found in official sources" if st == "UNVERIFIED_NOT_FOUND" else "not verified")
    txt = json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v)
    if len(txt) > 110:
        txt = txt[:107] + "..."
    return txt + ("" if st == "VERIFIED" else " (UNVERIFIED)")


# --------------------------------------------------------------------------- alerts

def _alert(aid, category, kind, title, rule_=None, measured=None, allowed=None, buffer_=None, time_left=None,
           action=None, source=None, detail=None):
    return {"id": aid, "category": category, "type": kind, "title": title, "applicable_rule": rule_,
            "current_measured_value": measured, "maximum_allowed_value": allowed, "remaining_buffer": buffer_,
            "time_until_deadline_minutes": time_left, "recommended_action": action, "source_tools": source or [],
            "detail": detail}


def build_alerts(profile, risk=None, deadlines=None, news=None, matrix=None, facts=None, validation=None, now=None):
    facts = facts or {}
    out = []
    head = {"account": (profile or {}).get("account_id") or ", ".join((profile or {}).get("sharptrader_sessions") or []) or None,
            "prop_firm": (profile or {}).get("prop_firm"), "challenge_type": (profile or {}).get("challenge_type"),
            "phase": (profile or {}).get("phase")}

    if not profile:
        out.append(_alert("profile:missing", "UNKNOWN", "missing_rules", "No verified prop firm rules profile",
                          action="Name the prop firm, challenge type and phase so the Rules Analyzer can build and verify the profile. "
                                 "Until then no compliance statement can be made.", detail="Compliance cannot be assessed without the firm's rules."))
    elif validation:
        if validation.get("errors"):
            out.append(_alert("profile:invalid", "UNKNOWN", "missing_rules", "The rules profile has %d error(s)" % len(validation["errors"]),
                              action="Fix the profile with the Rules Analyzer.", detail="; ".join(validation["errors"][:6])))
        if validation.get("unverified_count"):
            out.append(_alert("profile:unverified", "UNKNOWN", "manual_verification", "%d rule(s) are UNVERIFIED" % validation["unverified_count"],
                              action="Confirm these rules with the firm before trading: %s." % ", ".join(u["rule"] for u in validation["unverified"][:12]),
                              detail="The account cannot be called fully compliant while a rule is unverified."))
        if validation.get("rule_review_due"):
            out.append(_alert("profile:stale", "WARNING", "rule_review_due", "Official rule verification is due",
                              measured="%s days since verification" % validation.get("rules_age_days"),
                              action="Re-run the Rules Analyzer to compare the stored rules with the firm's current pages."))

    if risk:
        for key, name in (("daily", "Daily loss"), ("overall", "Overall loss")):
            b = risk.get(key) or {}
            if b.get("status") == "COMPUTED":
                if b.get("alert") not in ("INFO",):
                    trailing = key == "overall" and str(b.get("drawdown_type", "")).startswith("trailing")
                    title = ("%s limit reached or passed" % name) if b.get("breached") else (
                        "%s%s allowance %s%% consumed" % ("Trailing " if trailing else "", name.lower() if trailing else name, _g(b.get("consumed_percent"))))
                    out.append(_alert("risk:%s" % key, b["alert"], "drawdown", title, rule_=b.get("rule"),
                                      measured="%s %s" % (b.get("measured_on"), _g(b.get("measured_value"))),
                                      allowed="floor %s (limit %s)" % (_g(b.get("floor")), _g(b.get("limit_amount"))),
                                      buffer_=b.get("remaining"), source=["list_sessions", "get_orders", "get_order_history"],
                                      action="; ".join(risk.get("recommendations") or []) or "Review exposure.",
                                      detail=b.get("provisional_note") or b.get("lower_bound_note")))
            elif b.get("status") == "UNKNOWN":
                out.append(_alert("risk:%s:unknown" % key, "UNKNOWN", "missing_data", "%s limit cannot be computed" % name, rule_=b.get("rule"),
                                  action="Supply: %s." % ", ".join(b.get("missing") or []), source=["list_sessions", "get_order_history"],
                                  detail="Missing data is never treated as 'no risk'."))
        orisk = risk.get("open_risk") or {}
        for u in orisk.get("unbounded_positions") or []:
            out.append(_alert("position:unprotected:%s" % u["id"], "HIGH RISK", "missing_protective_stop",
                              "Position %s %s has no effective protective stop" % (u["id"], u.get("symbol")),
                              measured=u.get("reason"), buffer_=None, source=["get_orders", "list_strategies"],
                              action="Decide now: restart the managing strategy, place a stop at the broker, or close the position. "
                                     "Nothing is done automatically.", detail="Floating PnL %s." % _m(u.get("floating_pnl"))))
        for key in ("daily", "overall"):
            p = (risk.get(key) or {}).get("projection") or {}
            if p.get("open_positions_could_breach"):
                out.append(_alert("risk:%s:projection" % key, "HIGH RISK", "open_risk",
                                  "Open positions could reach the %s loss limit if every stop executes" % key,
                                  measured="projected %s" % _g(p.get("projected_value_if_stops_execute")),
                                  allowed="floor %s" % _g((risk.get(key) or {}).get("floor")),
                                  buffer_=p.get("remaining_after_stops_and_buffer"), source=["get_orders"],
                                  action="Recommend reducing exposure and suspending new entries."))
        for g in risk.get("data_gaps") or []:
            out.append(_alert("data:%s" % g, "UNKNOWN", "missing_data", "Data gap: %s" % g.replace("_", " "),
                              action="See references/mcp-tool-mapping.md for where this value can come from.", source=[]))
        if risk.get("equity_source") == "reconstructed":
            out.append(_alert("data:equity_reconstructed", "WARNING", "data_quality", "Equity is rebuilt from closed orders, not reported by the broker",
                              action="Enter balance and equity from the prop firm dashboard for an exact reading.", source=["list_sessions", "get_order_history"]))

    if deadlines:
        for d in deadlines.get("deadlines") or []:
            if d.get("alert") in ("WARNING", "HIGH RISK", "CRITICAL"):
                n_aff = len(d.get("open_positions_affected") or []) + len(d.get("pending_orders_affected") or [])
                out.append(_alert("deadline:%s:%s" % (d["kind"], d["at_utc"]), d["alert"], d["kind"],
                                  "%s in %s min" % (d["label"], _g(d["minutes_remaining"])) if d["minutes_remaining"] >= 0
                                  else "%s passed %s min ago with positions open" % (d["label"], _g(-d["minutes_remaining"])),
                                  rule_=d.get("rule"), measured="%d position(s) / order(s) affected" % n_aff,
                                  allowed="closed by %s" % human(d.get("at_firm_local")), time_left=d.get("minutes_remaining"),
                                  source=["get_orders", "get_overview"],
                                  action="Close or cancel the affected positions and orders before the deadline (needs your decision; nothing is closed automatically)."))
        for u in deadlines.get("unknown") or []:
            out.append(_alert("deadline:unknown:%s" % u["rule"], "UNKNOWN", "missing_rules", "Deadline cannot be computed: %s" % u["rule"],
                              action="Confirm with the firm: %s." % u["why"]))
        if deadlines.get("dst_transitions_next_21_days"):
            t = deadlines["dst_transitions_next_21_days"][0]
            out.append(_alert("deadline:dst:%s" % t["at_utc"], "INFO", "clock_change", "Clock change in %s on %s" % (t.get("timezone"), t["at_utc"]),
                              action="Fixed SharpTrader times (CloseTime, TimeToStopTrade) must be re-checked on that date."))

    if news:
        for r_ in news.get("rules") or []:
            if r_.get("status") in ("IN_RESTRICTED_WINDOW", "WINDOW_APPROACHING"):
                w = [x for x in r_.get("windows", []) if x["in_window_now"]] or r_.get("windows", [])[:1]
                w = w[0] if w else {}
                is_open = r_["status"] == "IN_RESTRICTED_WINDOW"
                out.append(_alert("news:%s:%s" % (r_.get("id"), w.get("event_time_utc")), r_["alert"], "news_restriction",
                                  "Restricted news window %s: %s" % ("is open" if is_open else "approaching", w.get("event")),
                                  rule_="news_trading_rules[%s]" % r_.get("id"), measured="%s %s" % (w.get("currency"), w.get("impact")),
                                  allowed="no %s from %s to %s" % (" / ".join(r_.get("restricted_actions") or []),
                                                                   human(w.get("window_start_utc"), True), human(w.get("window_end_utc"), True)),
                                  time_left=w.get("minutes_to_window_end") if is_open else w.get("minutes_to_window"),
                                  detail=("The restricted window ends in %s min." % _g(w.get("minutes_to_window_end"))) if is_open
                                  else ("The restricted window starts in %s min." % _g(w.get("minutes_to_window"))), source=["get_news"],
                                  action="Do not open positions in the affected instruments during the window; review open positions if exits are restricted too."))
        for u in news.get("unknown") or []:
            out.append(_alert("news:unknown:%s" % u["rule"], "UNKNOWN", "missing_data", "News restriction cannot be checked", rule_=u["rule"],
                              action=u["why"], source=["get_news"]))

    if matrix:
        for r_ in matrix.get("rows") or []:
            if r_["status"] == "VIOLATION":
                out.append(_alert("settings:%s:%s" % (r_["rule_key"], r_.get("strategy") or "account"), "CRITICAL" if r_["rule_key"] in (
                    "restricted_strategies", "hedging_rules", "expert_advisor_rules") else "HIGH RISK", "settings_violation",
                                  "Setting conflicts with the firm's rule: %s" % r_["rule"], rule_=r_["rule_key"], measured=r_["setting"],
                                  allowed=r_["requirement"], action=r_["required_action"], source=r_.get("source_tools")))

    # operational facts (independent of any firm rule)
    for s in facts.get("strategies") or []:
        if str(s.get("status")).lower() != "running" and (s.get("open_orders") or 0) > 0:
            out.append(_alert("strategy:stopped_with_positions:%s" % s.get("label"), "HIGH RISK", "unmanaged_position",
                              "Stopped strategy still holds %s open position(s)" % _g(s.get("open_orders")),
                              measured="%s (%s) is %s" % (s.get("label"), s.get("type"), s.get("status")), source=["list_strategies", "get_orders"],
                              action="A stopped strategy no longer manages its positions: hidden stops and take-profits are not enforced. "
                                     "Decide whether to restart it or close the position.",
                              detail="SharpTrader: 'Open positions stay open but are no longer managed by the strategy until it starts again.'"))
        if (s.get("errors") or 0) > 0:
            out.append(_alert("strategy:errors:%s" % s.get("label"), "WARNING", "strategy_errors", "Strategy error counter is %s" % _g(s.get("errors")),
                              measured=s.get("label"), source=["list_strategies", "get_strategy_log"], action="Read the strategy log for the cause."))
    acct_sessions = set((profile or {}).get("sharptrader_sessions") or [])
    for s in facts.get("sessions") or []:
        name = s.get("name")
        down = [k for k in ("quote_status", "trade_status") if str(s.get(k)) != "CONNECTED"]
        if down:
            has_pos = (s.get("open_orders") or 0) > 0
            in_window = bool(facts.get("in_mandatory_closure_window"))
            cat = "CRITICAL" if (has_pos and in_window) else ("HIGH RISK" if has_pos else ("WARNING" if (name in acct_sessions or s.get("is_trading_account")) else "INFO"))
            out.append(_alert("session:down:%s" % name, cat, "broker_connection", "Session %s is disconnected (%s)" % (name, ", ".join(d.replace("_status", "") for d in down)),
                              measured="open orders: %s; last tick %s" % (_g(s.get("open_orders")), s.get("last_tick")), source=["list_sessions", "get_session_log"],
                              action="Positions on a disconnected session cannot be managed or closed from SharpTrader. Reconnect (needs approval) or use the broker platform."
                              if has_pos else "Reconnect if this session is needed (needs approval)."))
        if s.get("is_trading_account") and s.get("equity_reported") is False:
            out.append(_alert("data:equity_not_reported:%s" % name, "UNKNOWN", "missing_data", "Session %s reports no balance or equity" % name,
                              measured="balance 0.0 / equity 0.0 on a connected %s session" % (s.get("connection_type") or ""), source=["list_sessions"],
                              action="Drawdown cannot be read from the broker here. Supply the starting balance (profile) so it can be rebuilt from orders, "
                                     "or enter balance and equity from the prop firm dashboard."))
    nw = facts.get("news") or {}
    if nw and not _f(nw.get("event_count")):
        out.append(_alert("news:calendar_empty", "WARNING", "missing_data", "SharpTrader's economic calendar is empty",
                          measured="0 events loaded", source=["get_news"],
                          action="Load this week's events in SharpTrader's News tab (refresh_news changes the list strategies use, so it needs approval)."))
    for c in facts.get("settings_changes") or []:
        out.append(_alert("settings:changed:%s:%s" % (c.get("strategy"), c.get("parameter")), "WARNING", "unexpected_setting_change",
                          "Setting changed since the last snapshot: %s" % c.get("parameter"),
                          measured="%s -> %s" % (c.get("old"), c.get("new")), source=["get_strategy_settings", "get_strategy_instruments"],
                          action="Confirm the change was intended and re-run the Settings Validator."))
    if _f(facts.get("rejected_orders")):
        out.append(_alert("orders:rejected", "WARNING", "rejected_orders", "%s rejected order(s) in this run" % _g(facts["rejected_orders"]),
                          measured=facts.get("rejected_reason"), source=["get_orders"], action="Fix the cause before the strategy trades again."))
    for g in facts.get("data_gaps") or []:
        out.append(_alert("data:%s" % g.get("id", g) if isinstance(g, dict) else "data:%s" % g, "UNKNOWN", "missing_data",
                          (g.get("title") if isinstance(g, dict) else "Data gap: %s" % g), source=(g.get("tools") if isinstance(g, dict) else []),
                          action=(g.get("action") if isinstance(g, dict) else None), detail=(g.get("detail") if isinstance(g, dict) else None)))
    if facts.get("scheduler_operational") is False:
        out.append(_alert("automation:not_running", "UNKNOWN", "monitoring_gap", "No scheduled monitoring is running",
                          action="Alerts exist only when a check is run. Approve the scheduled tasks or run the checks by hand.",
                          detail=facts.get("scheduler_note")))

    seen, uniq = set(), []
    for a in out:
        if a["id"] in seen:
            continue
        seen.add(a["id"])
        a.update(head)
        a["raised_at"] = iso(now) if now else None
        uniq.append(a)
    uniq.sort(key=lambda a: (-SEVERITY.get(a["category"], 0), a["id"]))
    counts = {}
    for a in uniq:
        counts[a["category"]] = counts.get(a["category"], 0) + 1
    return {"engine_version": ENGINE_VERSION, "as_of": iso(now) if now else None, "alerts": uniq, "counts": counts,
            "highest": _worst([a["category"] for a in uniq]) if uniq else "INFO",
            "note": "UNKNOWN alerts are data or rule gaps: they are reported, never dropped.", "actions_taken": "none (read-only)"}


# --------------------------------------------------------------------------- diff-profiles

def diff_profiles(old, new):
    changes = []

    def cmp_rule(key, a, b):
        if a == b:
            return
        fields = []
        for f_ in ("value", "status", "unverified_reason", "restricted", "policy", "window_before_seconds", "window_after_seconds",
                   "restricted_actions", "time", "timezone", "weekdays", "start", "end", "threshold_percent", "conditions"):
            if (a or {}).get(f_) != (b or {}).get(f_):
                fields.append({"field": f_, "old": (a or {}).get(f_), "new": (b or {}).get(f_)})
        if not fields and (a is None or b is None):
            fields.append({"field": "(rule)", "old": a, "new": b})
        if not fields:
            return  # only provenance (dates / notes / sources) moved
        base = key.split("[")[0]
        material = any(f_["field"] not in ("status", "unverified_reason") for f_ in fields) or \
            any(f_["field"] == "status" and "VERIFIED" in (f_["old"], f_["new"]) for f_ in fields)
        changes.append({"rule": key, "changes": fields, "material": bool(material),
                        "sharptrader_settings_affected": RULE_TO_SETTINGS.get(base, []),
                        "skills_to_rerun": _skills_for(base)})

    for k in RULE_KEYS:
        cmp_rule(k, old.get(k), new.get(k))
    for k in LIST_RULE_KEYS:
        oa = {(i.get("id") if isinstance(i, dict) else str(n)): i for n, i in enumerate(old.get(k) or [])}
        nb = {(i.get("id") if isinstance(i, dict) else str(n)): i for n, i in enumerate(new.get(k) or [])}
        for i in sorted(set(oa) | set(nb), key=str):
            cmp_rule("%s[%s]" % (k, i), oa.get(i), nb.get(i))
    src_old = {s.get("id"): s for s in old.get("official_sources") or []}
    src_new = {s.get("id"): s for s in new.get("official_sources") or []}
    src_changes = []
    for i in sorted(set(src_old) | set(src_new), key=str):
        a, b = src_old.get(i), src_new.get(i)
        if a is None or b is None:
            src_changes.append({"source": i, "change": "added" if a is None else "removed", "url": (b or a).get("url")})
        elif a.get("content_sha256") and b.get("content_sha256") and a["content_sha256"] != b["content_sha256"]:
            src_changes.append({"source": i, "change": "content changed", "url": b.get("url")})
        elif a.get("document_version") != b.get("document_version"):
            src_changes.append({"source": i, "change": "document version %r -> %r" % (a.get("document_version"), b.get("document_version")), "url": b.get("url")})
    material = [c for c in changes if c["material"]]
    return {"engine_version": ENGINE_VERSION, "old_profile_version": old.get("profile_version"), "new_profile_version": new.get("profile_version"),
            "rule_changes": changes, "material_changes": len(material), "source_changes": src_changes,
            "settings_to_recheck": sorted(set(s for c in material for s in c["sharptrader_settings_affected"])),
            "manual_verification_required": bool(material),
            "note": "A material change means the stored compliance results are out of date: re-run the Settings Validator and tell the user what changed."}


def _skills_for(rule_key):
    m = {"news_trading_rules": ["prop-firm-session-guardian", "prop-firm-settings-validator", "prop-firm-trade-preflight"],
         "weekend_holding_allowed": ["prop-firm-session-guardian", "prop-firm-settings-validator"],
         "overnight_holding_allowed": ["prop-firm-session-guardian", "prop-firm-settings-validator"],
         "mandatory_close_times": ["prop-firm-session-guardian", "prop-firm-settings-validator"],
         "trading_session_restrictions": ["prop-firm-session-guardian", "prop-firm-settings-validator"],
         "profit_target": ["prop-firm-performance-tracker"], "minimum_trading_days": ["prop-firm-performance-tracker"],
         "consistency_rules": ["prop-firm-performance-tracker"], "evaluation_deadline": ["prop-firm-performance-tracker"],
         "maximum_evaluation_duration": ["prop-firm-performance-tracker"]}
    if rule_key in m:
        return m[rule_key]
    if rule_key in ("daily_loss_limit", "daily_loss_method", "daily_reset_time", "daily_reset_timezone", "maximum_loss_limit",
                    "drawdown_type", "maximum_loss_method", "floating_pnl_treatment", "starting_balance"):
        return ["prop-firm-risk-guardian", "prop-firm-trade-preflight", "prop-firm-violation-alerts"]
    return ["prop-firm-settings-validator", "prop-firm-trade-preflight"]


# --------------------------------------------------------------------------- state-update

def state_update(rolling, profile, snapshot, alerts=None, run=None, cfg=None):
    """Merge one snapshot into the rolling state kept between runs.
    Keeps: observed equity / balance peaks, the balance and equity seen at each daily reset, the alert ledger, the run log."""
    cfg = _cfg(cfg)
    r = dict(rolling or {})
    r.setdefault("schema", 1)
    r["profile_id"] = (profile or {}).get("profile_id")
    r.setdefault("hwm", {})
    r.setdefault("days", {})
    r.setdefault("alerts", {})
    r.setdefault("runs", [])
    r.setdefault("snapshots", [])
    now = parse_ts(snapshot["as_of"])
    eq, bal = _f(snapshot.get("equity")), _f(snapshot.get("balance"))
    h = r["hwm"]
    if eq is not None:
        h["equity_intraday_observed"] = max(_f(h.get("equity_intraday_observed")) or eq, eq)
    if bal is not None:
        h["closed_balance_observed"] = max(_f(h.get("closed_balance_observed")) or bal, bal)
    h["note"] = "Peaks seen at snapshot times only. Between snapshots the real peak can be higher."
    rt, tz, problems = firm_clock(profile or {})
    if rt and tz:
        ds, de = day_window(now, rt, tz)
        did = ds.date().isoformat()
        lag = (now - ds).total_seconds() / 60.0
        if did not in r["days"]:
            r["days"][did] = {"start_utc": iso(utc(ds)), "day_start_balance": bal, "day_start_equity": eq,
                              "captured_at": iso(now), "capture_lag_minutes": round(lag, 1),
                              "exact": lag <= float(cfg["day_start_capture_tolerance_minutes"]),
                              "source": snapshot.get("equity_source")}
        # end-of-day marks for the previous day are whatever the first snapshot of this day shows
        prev = sorted(d for d in r["days"] if d < did)
        if prev and "eod_balance" not in r["days"][prev[-1]]:
            r["days"][prev[-1]]["eod_balance"] = r["days"][did]["day_start_balance"]
            r["days"][prev[-1]]["eod_equity"] = r["days"][did]["day_start_equity"]
        eods_b = [_f(v.get("eod_balance")) for v in r["days"].values() if _f(v.get("eod_balance")) is not None]
        eods_e = [_f(v.get("eod_equity")) for v in r["days"].values() if _f(v.get("eod_equity")) is not None]
        if eods_b:
            h["eod_balance_observed"] = max(eods_b)
        if eods_e:
            h["eod_equity_observed"] = max(eods_e)
    r["snapshots"] = (r["snapshots"] + [{"as_of": iso(now), "balance": bal, "equity": eq,
                                         "source": snapshot.get("equity_source")}])[-500:]
    if alerts is not None:
        current = {a["id"]: a for a in alerts}
        for aid, a in current.items():
            led = r["alerts"].get(aid)
            if led and led.get("status") == "active":
                led.update(last_seen=iso(now), category=a["category"], title=a["title"])
                led["seen_count"] = led.get("seen_count", 1) + 1
            else:
                r["alerts"][aid] = {"id": aid, "status": "active", "first_seen": iso(now), "last_seen": iso(now), "seen_count": 1,
                                    "category": a["category"], "type": a["type"], "title": a["title"],
                                    "recommended_action": a.get("recommended_action")}
        for aid, led in r["alerts"].items():
            if led.get("status") == "active" and aid not in current:
                led.update(status="resolved", resolved_at=iso(now))
    if run:
        r["runs"] = (r["runs"] + [dict(run, at=iso(now))])[-300:]
    r["updated_at"] = iso(now)
    return r


# --------------------------------------------------------------------------- CLI

def _out(obj, pretty):
    json.dump(obj, sys.stdout, indent=2 if pretty else None, ensure_ascii=False, sort_keys=False)
    sys.stdout.write("\n")


def _now(args):
    return parse_ts(args.now) if getattr(args, "now", None) else datetime.now(timezone.utc)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="propfirm_engine.py", description="Read-only calculations for prop-firm challenge compliance.")
    ap.add_argument("--version", action="version", version=ENGINE_VERSION)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p, profile=True):
        if profile:
            p.add_argument("--profile", required=True, help="rules profile JSON")
        p.add_argument("--now", help="ISO time with offset (default: the computer's clock, UTC). Prefer SharpTrader's localTime.")
        p.add_argument("--config", help="JSON with internal monitoring overrides")
        p.add_argument("--pretty", action="store_true")

    p = sub.add_parser("validate-profile"); common(p)
    p = sub.add_parser("day-window"); common(p)
    p = sub.add_parser("derive-state"); common(p)
    p.add_argument("--history", required=True, help="JSON with closed_orders (get_order_history rows) and complete_since_start")
    p.add_argument("--open", help="JSON list of open positions (get_orders state=open rows)")
    p = sub.add_parser("risk"); common(p)
    p.add_argument("--state", required=True)
    p = sub.add_parser("deadlines"); common(p)
    p.add_argument("--state", help="state JSON with open_positions / pending_orders")
    p.add_argument("--sharptrader-offset", default="+00:00", help="UTC offset of SharpTrader's localTime, e.g. +00:00")
    p = sub.add_parser("news-check"); common(p)
    p.add_argument("--events", required=True, help="JSON {events:[...], sharptrader_filter:{before_seconds, after_seconds}}")
    p.add_argument("--symbols", default="", help="comma-separated symbols")
    p.add_argument("--state")
    p = sub.add_parser("preflight"); common(p)
    p.add_argument("--state", required=True)
    p.add_argument("--trade", required=True)
    p.add_argument("--context", help="JSON {sessions, news, spread_points, max_acceptable_spread_points, correlated_positions, sharptrader_utc_offset}")
    p = sub.add_parser("progress"); common(p)
    p.add_argument("--history", required=True)
    p.add_argument("--state")
    p = sub.add_parser("matrix"); common(p)
    p.add_argument("--facts", required=True, help="normalised SharpTrader settings facts")
    p = sub.add_parser("alerts"); common(p, profile=False)
    p.add_argument("--profile")
    for name in ("risk", "deadlines", "news", "matrix", "facts", "validation"):
        p.add_argument("--" + name)
    p = sub.add_parser("diff-profiles")
    p.add_argument("--old", required=True); p.add_argument("--new", required=True); p.add_argument("--pretty", action="store_true")
    p = sub.add_parser("state-update"); common(p)
    p.add_argument("--rolling", help="existing rolling state JSON (omit on the first run)")
    p.add_argument("--snapshot", required=True)
    p.add_argument("--alerts")
    p.add_argument("--run", help="JSON describing this run {task, status, summary}")

    a = ap.parse_args(argv)
    try:
        cfg = _load(a.config) if getattr(a, "config", None) else None
        if a.cmd == "diff-profiles":
            return _out(diff_profiles(_load(a.old), _load(a.new)), a.pretty)
        now = _now(a)
        profile = _load(a.profile) if getattr(a, "profile", None) else None
        if a.cmd == "validate-profile":
            res = validate_profile(profile, now, cfg)
        elif a.cmd == "day-window":
            rt, tz, problems = firm_clock(profile)
            if problems:
                res = {"status": "UNKNOWN", "why": problems}
            else:
                ds, de = day_window(now, rt, tz)
                res = {"status": "COMPUTED", "day_id": ds.date().isoformat(), "start_firm_local": iso(ds), "end_firm_local": iso(de),
                       "start_utc": iso(utc(ds)), "end_utc": iso(utc(de)), "minutes_to_reset": round((de - now).total_seconds() / 60.0, 1),
                       "firm_timezone": str(tz), "dst_transitions_next_21_days": dst_transitions(tz, now, 21)}
        elif a.cmd == "derive-state":
            res = derive_state(profile, _load(a.history), _load(a.open) if a.open else None, now)
        elif a.cmd == "risk":
            res = compute_risk(profile, _load(a.state), cfg)
        elif a.cmd == "deadlines":
            st = _load(a.state) if a.state else {}
            res = compute_deadlines(profile, now, a.sharptrader_offset, st.get("open_positions"), st.get("pending_orders"), cfg)
        elif a.cmd == "news-check":
            st = _load(a.state) if a.state else {}
            res = news_check(profile, _load(a.events), now, [s for s in a.symbols.split(",") if s], st.get("open_positions"), cfg)
        elif a.cmd == "preflight":
            res = preflight(profile, _load(a.state), _load(a.trade), now, _load(a.context) if a.context else None, cfg)
        elif a.cmd == "progress":
            res = compute_progress(profile, _load(a.state) if a.state else {}, _load(a.history), now, cfg=cfg)
        elif a.cmd == "matrix":
            res = settings_matrix(profile, _load(a.facts), now, cfg)
        elif a.cmd == "alerts":
            res = build_alerts(profile, *[(_load(getattr(a, n)) if getattr(a, n) else None) for n in ("risk", "deadlines", "news", "matrix", "facts", "validation")], now=now)
        elif a.cmd == "state-update":
            res = state_update(_load(a.rolling) if a.rolling else None, profile, _load(a.snapshot),
                               (_load(a.alerts).get("alerts") if a.alerts else None), _load(a.run) if a.run else None, cfg)
        else:  # pragma: no cover
            ap.error("unknown command")
        _out(res, a.pretty)
    except (ValueError, KeyError, FileNotFoundError, json.JSONDecodeError) as exc:
        _out({"error": "%s: %s" % (type(exc).__name__, exc),
              "hint": "Input problem. Nothing was computed; do not treat this as a pass."}, True)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
