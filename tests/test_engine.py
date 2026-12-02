#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests for shared/scripts/propfirm_engine.py.

Every profile here is SYNTHETIC ("TEST FIXTURE FIRM"). None of these numbers is a rule of a real
prop firm; they exist to exercise each calculation method: static drawdown, the trailing variants,
daily-reset arithmetic across clock changes, weekend deadlines, news windows, preflight verdicts.

Run:  python3 tests/test_engine.py            (from the plugin root)
"""
import copy
import json
import os
import sys
import unittest
from datetime import timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "shared", "scripts"))
import propfirm_engine as E  # noqa: E402


def _jload(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as fh:
        return json.load(fh)


def _write(path, text):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


# --------------------------------------------------------------------------- builders

def R(value, status="VERIFIED", reason=None, src=("s1",), **extra):
    r = {"value": value, "status": status, "unverified_reason": reason,
         "source_ids": list(src) if (status != "UNVERIFIED" or value is not None) else [],
         "source_locator": None, "verified_at": "2026-12-01" if status == "VERIFIED" else None, "note": None}
    r.update(extra)
    return r


def NF():
    return R(None, "UNVERIFIED", "NOT_FOUND", src=())


def NA():
    return R(None, "NOT_APPLICABLE")


def item(id_, status="VERIFIED", **fields):
    d = {"id": id_, "status": status, "unverified_reason": None if status != "UNVERIFIED" else "AMBIGUOUS",
         "source_ids": ["s1"], "verified_at": "2026-12-01" if status == "VERIFIED" else None, "note": None}
    d.update(fields)
    return d


def none_stated(id_="none"):
    """List entry: the firm states it has no such rule."""
    return {"id": id_, "status": "NOT_APPLICABLE", "unverified_reason": None, "source_ids": ["s1"], "verified_at": None,
            "note": "synthetic: the firm states it has none"}


def not_found(id_="none"):
    """List entry: analysed, the official sources say nothing."""
    return {"id": id_, "status": "UNVERIFIED", "unverified_reason": "NOT_FOUND", "source_ids": [], "verified_at": None, "note": None}


def base_profile():
    """Static max loss, daily loss from day-start balance measured on equity, reset 00:00 Europe/Prague."""
    return {
        "schema_version": "1.0", "profile_id": "fixture-static-100k-p1", "profile_version": 1,
        "supersedes_profile_version": None,
        "prop_firm": "TEST FIXTURE FIRM (synthetic - not a real firm)", "challenge_type": "Two-step (synthetic)",
        "phase": "evaluation_1", "account_variant": None, "platform": "cTrader", "account_id": "****0001",
        "sharptrader_sessions": ["PropAcct"], "account_currency": "USD",
        "challenge_started_at": "2026-11-23T00:00:00+01:00",
        "rules_verified_at": "2026-12-01", "next_rule_review_due": "2026-12-08",
        "official_sources": [{"id": "s1", "url": "https://example.invalid/rules", "title": "Synthetic rules page",
                              "type": "rules_page", "document_version": None, "published_or_updated": None,
                              "retrieved_at": "2026-12-01T10:00:00Z", "content_sha256": None, "official": True}],
        "instrument_currency_map": {"US30": ["USD"]},
        "starting_balance": R(100000),
        "profit_target": R({"amount": 10, "unit": "percent", "percent_of": "starting_balance", "requires_positions_closed": True}),
        "daily_loss_limit": R({"amount": 5, "unit": "percent", "percent_of": "starting_balance"}),
        "daily_loss_method": R({"reference": "day_start_balance", "measured_on": "equity", "breach_when": "at_or_below"}),
        "daily_reset_time": R("00:00"), "daily_reset_timezone": R("Europe/Prague"),
        "maximum_loss_limit": R({"amount": 10, "unit": "percent", "percent_of": "starting_balance"}),
        "drawdown_type": R("static"),
        "maximum_loss_method": R({"measured_on": "equity", "trailing_lock": {"type": "none"}, "breach_when": "at_or_below"}),
        "floating_pnl_treatment": R({"daily_loss": "included", "max_loss": "included", "profit_target": "closed_only"}),
        "minimum_trading_days": R({"count": 4, "definition": "day_with_trade_opened"}),
        "maximum_evaluation_duration": R({"days": None, "unlimited": True}),
        "evaluation_deadline": NA(),
        "maximum_position_size": R({"max_lots_per_order": 5, "max_total_lots": 10, "per_symbol": {}}),
        "maximum_leverage": R({"default": 100, "by_asset_class": {"metals": 30}}),
        "maximum_risk_per_trade": NF(),
        "maximum_open_positions": NF(),
        "stop_loss_requirement": R({"required": False, "must_be_at_broker": None}),
        "minimum_holding_time": NF(),
        "weekend_holding_allowed": R({"allowed": False,
                                      "close_deadline": {"weekday": "FRI", "time": "21:45", "timezone": "Europe/Prague"},
                                      "applies_to": "all", "exceptions": [], "pending_orders_must_be_cancelled": True,
                                      "reopen_after": None}),
        "overnight_holding_allowed": R({"allowed": True, "close_deadline": None}),
        "instrument_restrictions": R({"mode": "blocklist", "symbols": ["BTCUSD"], "asset_classes": []}),
        "expert_advisor_rules": R({"allowed": True, "conditions": None}),
        "arbitrage_latency_rules": R({"policy": "prohibited", "text": None}),
        "copy_trading_rules": NF(),
        "hedging_rules": R({"same_account": "allowed", "across_accounts": "prohibited", "across_firms": "prohibited"}),
        "inactivity_rule": NF(),
        "payout_rules": NA(),
        "funded_account_differences": NF(),
        "news_trading_rules": [item("n1", restricted=True, event_scope="high_impact", window_before_seconds=120,
                                    window_after_seconds=120, restricted_actions=["open", "close"],
                                    affected_instruments="currency_match", applies_to_phase=None)],
        "mandatory_close_times": [none_stated()], "trading_session_restrictions": [none_stated()],
        "restricted_strategies": [item("r1", category="latency_arbitrage", policy="prohibited", conditions=None),
                                  item("r2", category="martingale", policy="conditional", conditions="max 3 steps"),
                                  item("r3", category="cross_account_hedging", policy="prohibited", conditions=None)],
        "consistency_rules": [item("c1", type="max_best_day_profit_share", threshold_percent=40, evaluated_at="phase_completion")],
        "other_rules": [], "unverified_items": [], "change_log": [],
    }


def fully_verified_profile():
    p = base_profile()
    p["profile_id"] = "fixture-static-100k-p1-verified"
    for k in ("maximum_risk_per_trade", "maximum_open_positions", "minimum_holding_time", "copy_trading_rules",
              "inactivity_rule", "funded_account_differences"):
        p[k] = NA()
    return p


def trailing_intraday_profile():
    """Trailing max loss on the intraday equity peak, locking at the starting balance; reset 17:00 New York."""
    p = base_profile()
    p.update({
        "profile_id": "fixture-trailing-intraday-50k", "challenge_type": "One-step trailing (synthetic)",
        "starting_balance": R(50000),
        "daily_loss_limit": R({"amount": 1500, "unit": "currency"}),
        "daily_loss_method": R({"reference": "day_start_balance", "measured_on": "equity"}),
        "daily_reset_time": R("17:00"), "daily_reset_timezone": R("America/New_York"),
        "maximum_loss_limit": R({"amount": 6, "unit": "percent", "percent_of": "starting_balance"}),
        "drawdown_type": R("trailing_intraday_equity"),
        "maximum_loss_method": R({"measured_on": "equity", "trailing_lock": {"type": "at_starting_balance"}}),
        "weekend_holding_allowed": R({"allowed": True, "close_deadline": None}),
        "news_trading_rules": [item("n1", restricted=False)],
    })
    return p


def trailing_eod_profile():
    """Trailing on end-of-day balance; daily loss from the higher of day-start balance and equity."""
    p = base_profile()
    p.update({
        "profile_id": "fixture-trailing-eod-100k", "challenge_type": "EOD trailing (synthetic)",
        "daily_loss_limit": R({"amount": 4, "unit": "percent", "percent_of": "day_start_higher_of_balance_equity"}),
        "daily_loss_method": R({"reference": "day_start_higher_of_balance_equity", "measured_on": "equity"}),
        "drawdown_type": R("trailing_eod_balance"),
        "maximum_loss_method": R({"measured_on": "equity", "trailing_lock": {"type": "none"}}),
    })
    return p


HISTORY = {"complete_since_start": True, "closed_orders": [
    {"session": "PropAcct", "strategy": "s-a", "symbol": "XAUUSD", "openTime": "2026-11-30T09:00:00+00:00",
     "closeTime": "2026-11-30T10:00:00+00:00", "profit": 500.0, "commission": 0.0, "swap": 0.0, "volume": 1},
    {"session": "PropAcct", "strategy": "s-a", "symbol": "XAUUSD", "openTime": "2026-12-01T14:00:00+00:00",
     "closeTime": "2026-12-01T15:00:00+00:00", "profit": -300.0, "commission": 0.0, "swap": 0.0, "volume": 1},
    {"session": "PropAcct", "strategy": "s-b", "symbol": "EURUSD", "openTime": "2026-12-02T08:00:00+00:00",
     "closeTime": "2026-12-02T09:00:00+00:00", "profit": 205.0, "commission": -5.0, "swap": 0.0, "volume": 1},
    {"session": "PropAcct", "strategy": "s-b", "symbol": "EURUSD", "openTime": "2026-12-02T17:00:00+00:00",
     "closeTime": "2026-12-02T18:00:00+00:00", "profit": -150.0, "commission": 0.0, "swap": 0.0, "volume": 1},
    {"session": "OtherAcct", "strategy": "x", "symbol": "EURUSD", "openTime": "2026-12-02T08:00:00+00:00",
     "closeTime": "2026-12-02T09:00:00+00:00", "profit": 9999.0, "commission": 0.0, "swap": 0.0, "volume": 1},
    {"session": "PropAcct", "strategy": "old", "symbol": "EURUSD", "openTime": "2026-11-20T08:00:00+00:00",
     "closeTime": "2026-11-20T09:00:00+00:00", "profit": 7777.0, "commission": 0.0, "swap": 0.0, "volume": 1},
]}
NOW = E.parse_ts("2026-12-02T20:30:00+00:00")  # Wednesday, 21:30 in Prague (winter time)


def good_state(**over):
    s = {"as_of": "2026-12-02T20:30:00+00:00", "equity_source": "broker_reported", "account_status": "active",
         "balance": 100250.0, "equity": 100150.0, "floating_pnl": -100.0, "day_start_balance": 100200.0,
         "day_start_equity": None, "hwm": {}, "open_positions": [], "data_gaps": []}
    s.update(over)
    return s


def good_trade(**over):
    t = {"symbol": "XAUUSD", "side": "BUY", "volume_lots": 0.5, "order_type": "MARKET", "entry_price": 3664.5,
         "stop_loss_price": 3654.5, "stop_kind": "broker", "value_per_price_unit": 50.0, "expected_hold_seconds": 3600,
         "strategy_categories": ["discretionary"], "session": "PropAcct", "asset_class": "metals",
         "notional_account_currency": 183225.0}
    t.update(over)
    return t


def good_context(now=NOW, **over):
    c = {"sessions": [{"name": "PropAcct", "quote_status": "CONNECTED", "trade_status": "CONNECTED",
                       "last_tick": E.iso(now - timedelta(seconds=5))}],
         "news": {"events": [{"time": "2026-12-04T13:30:00+00:00", "currency": "USD", "impact": "High",
                              "title": "Synthetic payrolls", "enabled": True}],
                  "sharptrader_filter": {"before_seconds": 10, "after_seconds": 10}},
         "spread_points": 13, "max_acceptable_spread_points": 30, "open_notional_account_currency": 0.0,
         "sharptrader_utc_offset": "+00:00"}
    c.update(over)
    return c


# --------------------------------------------------------------------------- tests

class TimeTests(unittest.TestCase):
    def test_reset_midnight_prague_before_spring_clock_change(self):
        tz = E.get_tz("Europe/Prague")
        ds, de = E.day_window(E.parse_ts("2026-03-28T22:30:00+00:00"), "00:00", tz)
        self.assertEqual(E.iso(E.utc(ds)), "2026-03-27T23:00:00+00:00")
        self.assertEqual(E.iso(E.utc(de)), "2026-03-28T23:00:00+00:00")

    def test_reset_day_is_23h_on_spring_clock_change(self):
        tz = E.get_tz("Europe/Prague")
        ds, de = E.day_window(E.parse_ts("2026-03-29T12:00:00+00:00"), "00:00", tz)
        self.assertEqual(E.iso(E.utc(ds)), "2026-03-28T23:00:00+00:00")
        self.assertEqual(E.iso(E.utc(de)), "2026-03-29T22:00:00+00:00")
        self.assertEqual((E.utc(de) - E.utc(ds)).total_seconds(), 23 * 3600)   # compare instants, not wall clocks

    def test_reset_17_new_york_is_25h_on_autumn_clock_change(self):
        tz = E.get_tz("America/New_York")
        ds, de = E.day_window(E.parse_ts("2026-11-01T20:00:00+00:00"), "17:00", tz)
        self.assertEqual(E.iso(E.utc(ds)), "2026-10-31T21:00:00+00:00")
        self.assertEqual(E.iso(E.utc(de)), "2026-11-01T22:00:00+00:00")
        self.assertEqual((E.utc(de) - E.utc(ds)).total_seconds(), 25 * 3600)   # compare instants, not wall clocks

    def test_fixed_offset_zone(self):
        tz = E.get_tz("UTC+02:00")
        ds, de = E.day_window(E.parse_ts("2026-06-01T21:59:00+00:00"), "00:00", tz)
        self.assertEqual(E.iso(E.utc(ds)), "2026-05-31T22:00:00+00:00")
        self.assertEqual(E.iso(E.utc(de)), "2026-06-01T22:00:00+00:00")

    def test_naive_timestamp_is_refused(self):
        with self.assertRaises(ValueError):
            E.parse_ts("2026-12-02T20:30:00")

    def test_sharptrader_millisecond_timestamps(self):
        self.assertEqual(E.iso(E.parse_ts("2026-12-02T20:33:09.367+00:00")), "2026-12-02T20:33:09+00:00")
        self.assertEqual(E.iso(E.parse_ts("2026-12-02T20:33:09Z")), "2026-12-02T20:33:09+00:00")

    def test_unknown_timezone_is_an_error_not_a_guess(self):
        with self.assertRaises(ValueError):
            E.get_tz("Mars/Olympus")

    def test_prev_weekly_finds_last_friday(self):
        tz = E.get_tz("Europe/Prague")
        last = E.prev_weekly(E.parse_ts("2026-12-05T10:00:00+00:00"), "FRI", "21:45", tz)
        self.assertEqual(E.iso(E.utc(last)), "2026-12-04T20:45:00+00:00")


class ValidateTests(unittest.TestCase):
    def test_base_profile_is_valid_but_not_fully_verified(self):
        v = E.validate_profile(base_profile(), NOW)
        self.assertTrue(v["valid"], v["errors"])
        self.assertEqual(v["unverified_count"], 6)
        self.assertTrue(v["manual_verification_required"])
        self.assertFalse(v["fully_verified"])
        self.assertTrue(v["ready_for"]["daily_loss_monitoring"])

    def test_fully_verified_profile(self):
        v = E.validate_profile(fully_verified_profile(), NOW)
        self.assertTrue(v["valid"], v["errors"])
        self.assertTrue(v["fully_verified"])
        self.assertFalse(v["manual_verification_required"])

    def test_verified_rule_needs_a_source(self):
        p = base_profile()
        p["profit_target"]["source_ids"] = []
        v = E.validate_profile(p, NOW)
        self.assertFalse(v["valid"])
        self.assertTrue(any("VERIFIED without a source" in e for e in v["errors"]))

    def test_source_must_exist(self):
        p = base_profile()
        p["profit_target"]["source_ids"] = ["nope"]
        self.assertFalse(E.validate_profile(p, NOW)["valid"])

    def test_bad_timezone_and_contradiction_are_errors(self):
        p = base_profile()
        p["daily_reset_timezone"] = R("CET-ish")
        p["floating_pnl_treatment"] = R({"daily_loss": "excluded", "max_loss": "included"})
        v = E.validate_profile(p, NOW)
        self.assertFalse(v["valid"])
        self.assertTrue(any("unknown timezone" in e for e in v["errors"]))
        self.assertTrue(any("contradicts" in e for e in v["errors"]))

    def test_unverified_needs_a_reason(self):
        p = base_profile()
        p["maximum_leverage"] = R({"default": 100}, "UNVERIFIED", None)
        self.assertFalse(E.validate_profile(p, NOW)["valid"])

    def test_stale_rules_trigger_review(self):
        p = base_profile()
        p["rules_verified_at"] = "2026-11-01"
        v = E.validate_profile(p, NOW)
        self.assertTrue(v["rule_review_due"])

    def test_weekend_ban_without_deadline_warns(self):
        p = base_profile()
        p["weekend_holding_allowed"] = R({"allowed": False, "close_deadline": None})
        v = E.validate_profile(p, NOW)
        self.assertTrue(any("close_deadline" in w for w in v["warnings"]))

    def test_template_and_schema(self):
        tpl = _jload(ROOT, "shared", "references", "rules-profile.template.json")
        v = E.validate_profile(tpl, NOW)
        self.assertFalse(v["valid"])  # identity fields are empty in a template
        self.assertTrue(all("is empty" in e for e in v["errors"]), v["errors"])
        self.assertTrue(v["manual_verification_required"])
        try:
            import jsonschema
        except ImportError:  # pragma: no cover
            self.skipTest("jsonschema not installed")
        schema = _jload(ROOT, "shared", "references", "prop-firm-rules.schema.json")
        jsonschema.Draft202012Validator.check_schema(schema)
        val = jsonschema.Draft202012Validator(schema)
        for doc in (tpl, base_profile(), fully_verified_profile(), trailing_intraday_profile(), trailing_eod_profile()):
            errs = sorted(val.iter_errors(doc), key=lambda e: list(e.path))
            self.assertEqual([("/".join(map(str, e.path)), e.message) for e in errs], [])
        bad = base_profile()
        bad["drawdown_type"]["value"] = "elastic"
        bad["daily_loss_limit"]["status"] = "PROBABLY"
        self.assertEqual(len(list(val.iter_errors(bad))), 2)


class DeriveStateTests(unittest.TestCase):
    def test_rebuild_from_closed_orders(self):
        s = E.derive_state(base_profile(), HISTORY, [{"ticket": "1", "profit": -100.0}], NOW)
        self.assertEqual(s["closed_orders_used"], 4)          # other session and pre-challenge trades are excluded
        self.assertEqual(s["balance"], 100250.0)
        self.assertEqual(s["realized_pnl_today"], 50.0)
        self.assertEqual(s["day_start_balance"], 100200.0)
        self.assertEqual(s["equity"], 100150.0)
        self.assertEqual(s["hwm"]["closed_balance"], 100500.0)
        self.assertEqual(s["hwm"]["eod_balance"], 100500.0)
        self.assertTrue(s["hwm"]["equity_intraday_is_lower_bound"])
        self.assertEqual(s["day"]["start_utc"], "2026-12-01T23:00:00+00:00")
        self.assertEqual(s["equity_source"], "reconstructed")
        self.assertEqual(s["data_gaps"], [])

    def test_fees_all_zero_is_flagged(self):
        h = {"complete_since_start": False, "closed_orders": [
            {"session": "PropAcct", "openTime": "2026-12-02T0%d:00:00+00:00" % i, "closeTime": "2026-12-02T0%d:30:00+00:00" % i,
             "profit": 1.0, "commission": 0.0, "swap": 0.0} for i in range(1, 7)]}
        s = E.derive_state(base_profile(), h, [], NOW)
        self.assertIn("commission_and_swap_all_zero", s["data_gaps"])
        self.assertIn("history_completeness_not_confirmed", s["data_gaps"])

    def test_no_starting_balance_no_numbers(self):
        p = base_profile()
        p["starting_balance"] = NF()
        self.assertIn("error", E.derive_state(p, HISTORY, [], NOW))


class StaticDrawdownTests(unittest.TestCase):
    def test_low_usage(self):
        r = E.compute_risk(base_profile(), good_state())
        d, o = r["daily"], r["overall"]
        self.assertEqual((d["limit_amount"], d["floor"], d["remaining"], d["consumed_percent"]), (5000.0, 95200.0, 4950.0, 1.0))
        self.assertEqual((o["floor"], o["remaining"], o["consumed_percent"]), (90000.0, 10150.0, 0.0))
        self.assertEqual(r["status"], "INFO")
        self.assertEqual(r["binding_limit"]["limit"], "daily")
        self.assertEqual(r["actions_taken"], "none (read-only)")

    def test_internal_thresholds(self):
        for equity, level, alert in ((98700, 50.0, "WARNING"), (97500, 70.0, "WARNING"), (96950, 85.0, "HIGH RISK"),
                                     (96440, 95.0, "CRITICAL")):
            r = E.compute_risk(base_profile(), good_state(equity=equity, day_start_balance=101200.0))
            self.assertEqual(r["daily"]["internal_threshold_reached"], level, equity)
            self.assertEqual(r["daily"]["alert"], alert, equity)
            self.assertFalse(r["daily"]["breached"])

    def test_breach_is_inclusive(self):
        r = E.compute_risk(base_profile(), good_state(equity=96200.0, day_start_balance=101200.0))
        self.assertTrue(r["daily"]["breached"])
        self.assertEqual(r["status"], "CRITICAL")

    def test_firm_dashboard_floor_wins(self):
        r = E.compute_risk(base_profile(), good_state(equity=97500.0, day_start_balance=101200.0,
                                                      firm_reported={"daily_loss_floor": 96500.0}))
        self.assertEqual(r["daily"]["floor"], 96500.0)
        self.assertEqual(r["daily"]["computed_floor"], 96200.0)
        self.assertEqual(r["daily"]["floor_discrepancy"], 300.0)
        self.assertEqual(r["daily"]["remaining"], 1000.0)

    def test_missing_equity_is_unknown_not_zero(self):
        r = E.compute_risk(base_profile(), good_state(equity=None))
        self.assertEqual(r["daily"]["status"], "UNKNOWN")
        self.assertIn("current equity", r["daily"]["missing"])
        self.assertEqual(r["status"], "UNKNOWN")
        self.assertEqual(r["confidence"], "NONE")

    def test_sharptrader_zero_equity_must_not_be_passed_as_a_number(self):
        # the caller converts "0.0 on a FIX session" to None; a literal 0 would read as a total loss
        r = E.compute_risk(base_profile(), good_state(equity=0.0))
        self.assertTrue(r["daily"]["breached"])

    def test_unverified_rule_gives_provisional_numbers_only(self):
        p = base_profile()
        p["daily_loss_limit"] = R({"amount": 5, "unit": "percent", "percent_of": "starting_balance"}, "UNVERIFIED", "AMBIGUOUS")
        r = E.compute_risk(p, good_state())
        self.assertTrue(r["daily"]["provisional"])
        self.assertEqual(r["daily"]["alert"], "UNKNOWN")
        self.assertEqual(r["daily"]["remaining"], 4950.0)

    def test_no_daily_limit_challenge(self):
        p = base_profile()
        p["daily_loss_limit"] = NA()
        r = E.compute_risk(p, good_state())
        self.assertEqual(r["daily"]["status"], "NOT_APPLICABLE")
        self.assertEqual(r["binding_limit"]["limit"], "overall")

    def test_balance_based_daily_method(self):
        p = base_profile()
        p["daily_loss_method"] = R({"reference": "day_start_balance", "measured_on": "balance"})
        p["floating_pnl_treatment"] = R({"daily_loss": "excluded", "max_loss": "included"})
        r = E.compute_risk(p, good_state(balance=98000.0, equity=90500.0, day_start_balance=100200.0))
        self.assertEqual(r["daily"]["measured_value"], 98000.0)   # floating loss is ignored by this firm's daily rule
        self.assertEqual(r["daily"]["consumed_percent"], 44.0)
        self.assertEqual(r["overall"]["consumed_percent"], 95.0)  # but not by its overall rule


class TrailingDrawdownTests(unittest.TestCase):
    def test_intraday_trailing(self):
        st = good_state(balance=50200.0, equity=50100.0, day_start_balance=50200.0,
                        hwm={"equity_intraday": 52500.0, "equity_intraday_is_lower_bound": False})
        o = E.compute_risk(trailing_intraday_profile(), st)["overall"]
        self.assertEqual((o["limit_amount"], o["floor"], o["remaining"], o["consumed_percent"]), (3000.0, 49500.0, 600.0, 80.0))
        self.assertEqual(o["alert"], "WARNING")
        self.assertFalse(o["trailing_locked"])

    def test_trailing_locks_at_starting_balance(self):
        st = good_state(balance=50200.0, equity=50100.0, day_start_balance=50200.0,
                        hwm={"equity_intraday": 54000.0, "equity_intraday_is_lower_bound": False})
        o = E.compute_risk(trailing_intraday_profile(), st)["overall"]
        self.assertTrue(o["trailing_locked"])
        self.assertEqual((o["floor"], o["remaining"]), (50000.0, 100.0))
        self.assertEqual(o["alert"], "CRITICAL")

    def test_unobserved_peak_is_a_lower_bound(self):
        st = good_state(balance=50400.0, equity=50400.0, day_start_balance=50400.0,
                        hwm={"equity_intraday": 50500.0, "equity_intraday_is_lower_bound": True})
        o = E.compute_risk(trailing_intraday_profile(), st)["overall"]
        self.assertTrue(o["floor_is_lower_bound"])
        self.assertEqual(o["alert"], "UNKNOWN")     # low usage on a lower bound is not a clean bill of health
        self.assertEqual(o["remaining"], 2900.0)

    def test_dashboard_floor_removes_the_uncertainty(self):
        st = good_state(balance=50400.0, equity=50400.0, day_start_balance=50400.0,
                        hwm={"equity_intraday": 50500.0, "equity_intraday_is_lower_bound": True},
                        firm_reported={"max_loss_floor": 48000.0})
        o = E.compute_risk(trailing_intraday_profile(), st)["overall"]
        self.assertNotIn("floor_is_lower_bound", o)
        self.assertEqual((o["floor"], o["remaining"]), (48000.0, 2400.0))
        self.assertEqual(o["alert"], "INFO")

    def test_missing_peak_is_unknown(self):
        st = good_state(balance=50400.0, equity=50400.0, day_start_balance=50400.0, hwm={})
        o = E.compute_risk(trailing_intraday_profile(), st)["overall"]
        self.assertEqual(o["status"], "UNKNOWN")
        self.assertTrue(any("high-water mark" in m for m in o["missing"]))

    def test_currency_daily_limit(self):
        st = good_state(balance=50200.0, equity=49300.0, day_start_balance=50200.0,
                        hwm={"equity_intraday": 50200.0, "equity_intraday_is_lower_bound": False})
        d = E.compute_risk(trailing_intraday_profile(), st)["daily"]
        self.assertEqual((d["limit_amount"], d["floor"], d["consumed_percent"]), (1500.0, 48700.0, 60.0))

    def test_eod_trailing_uses_end_of_day_peak(self):
        s = E.derive_state(trailing_eod_profile(), HISTORY, [{"ticket": "1", "profit": -100.0}], NOW)
        s["day_start_equity"] = 100200.0
        o = E.compute_risk(trailing_eod_profile(), s)["overall"]
        self.assertEqual(o["reference"], "high_water_mark.eod_balance")
        self.assertEqual((o["reference_value"], o["floor"], o["remaining"]), (100500.0, 90500.0, 9650.0))

    def test_daily_loss_from_higher_of_balance_and_equity(self):
        st = good_state(balance=100000.0, equity=99000.0, day_start_balance=100000.0, day_start_equity=100800.0,
                        hwm={"eod_balance": 100000.0})
        d = E.compute_risk(trailing_eod_profile(), st)["daily"]
        self.assertEqual(d["reference_value"], 100800.0)
        self.assertEqual((d["limit_amount"], d["floor"], d["remaining"], d["consumed_percent"]), (4032.0, 96768.0, 2232.0, 44.64))

    def test_higher_of_needs_the_day_start_equity_snapshot(self):
        st = good_state(balance=100000.0, equity=99000.0, day_start_balance=100000.0, day_start_equity=None,
                        hwm={"eod_balance": 100000.0})
        d = E.compute_risk(trailing_eod_profile(), st)["daily"]
        self.assertEqual(d["status"], "UNKNOWN")


class OpenRiskTests(unittest.TestCase):
    P1 = {"id": "1", "symbol": "XAUUSD", "strategy": "s-a", "strategy_status": "Running", "floating_pnl": -300.0,
          "pnl_at_stop": -700.0, "stop_kind": "broker", "stop_slippage_estimate": 20.0}
    P2 = {"id": "2", "symbol": "EURUSD", "strategy": "s-b", "strategy_status": "Stopped", "floating_pnl": -200.0,
          "pnl_at_stop": -500.0, "stop_kind": "hidden", "stop_price": 1.05}

    def test_hidden_stop_on_a_stopped_strategy_does_not_count(self):
        st = good_state(balance=98000.0, equity=97500.0, day_start_balance=101200.0, open_positions=[self.P1, self.P2])
        r = E.compute_risk(base_profile(), st)
        self.assertFalse(r["open_risk"]["bounded"])
        self.assertEqual(r["open_risk"]["unbounded_positions"][0]["id"], "2")
        self.assertIn("not enforced", r["open_risk"]["unbounded_positions"][0]["reason"])
        self.assertIsNone(r["remaining_allowable_new_risk"])
        self.assertEqual(r["status"], "HIGH RISK")

    def test_all_stops_projection_and_buffer(self):
        p2 = dict(self.P2, strategy_status="Running")
        st = good_state(balance=98000.0, equity=97500.0, day_start_balance=101200.0, open_positions=[self.P1, p2])
        r = E.compute_risk(base_profile(), st)
        self.assertTrue(r["open_risk"]["bounded"])
        self.assertEqual(r["open_risk"]["additional_loss_if_all_effective_stops_execute"], 700.0)
        pr = r["daily"]["projection"]
        self.assertEqual(pr["projected_value_if_stops_execute"], 96780.0)
        self.assertEqual(pr["internal_safety_buffer"], 250.0)
        self.assertEqual(pr["remaining_after_stops_and_buffer"], 330.0)
        self.assertFalse(pr["open_positions_could_breach"])
        self.assertEqual(r["remaining_allowable_new_risk"], 330.0)
        self.assertEqual(r["open_risk"]["by_strategy"][0]["strategy"], "s-a")

    def test_open_positions_could_breach(self):
        p1 = dict(self.P1, pnl_at_stop=-1100.0)
        p2 = dict(self.P2, strategy_status="Running")
        st = good_state(balance=98000.0, equity=97500.0, day_start_balance=101200.0, open_positions=[p1, p2])
        r = E.compute_risk(base_profile(), st)
        self.assertTrue(r["daily"]["projection"]["open_positions_could_breach"])
        self.assertEqual(r["remaining_allowable_new_risk"], 0.0)
        self.assertEqual(r["status"], "HIGH RISK")

    def test_hidden_stop_needs_a_connected_session(self):
        p2 = dict(self.P2, strategy_status="Running", session_connected=False)
        st = good_state(open_positions=[p2])
        self.assertFalse(E.compute_risk(base_profile(), st)["open_risk"]["bounded"])


class DeadlineTests(unittest.TestCase):
    POS = [{"id": "77", "symbol": "XAUUSD", "strategy": "s-a", "open_time": "2026-12-04T18:00:00+00:00"}]

    def test_friday_deadline_in_winter(self):
        d = E.compute_deadlines(base_profile(), E.parse_ts("2026-12-04T19:50:00+00:00"), "+00:00", self.POS)
        w = [x for x in d["deadlines"] if x["kind"] == "weekend_close"][0]
        self.assertEqual(w["at_utc"], "2026-12-04T20:45:00+00:00")
        self.assertEqual(w["at_firm_local"], "2026-12-04T21:45:00+01:00")
        self.assertEqual((w["minutes_remaining"], w["stage"], w["alert"]), (55.0, "WARN_60", "WARNING"))
        self.assertEqual(w["open_positions_affected"][0]["id"], "77")

    def test_fifteen_minute_stage(self):
        d = E.compute_deadlines(base_profile(), E.parse_ts("2026-12-04T20:35:00+00:00"), "+00:00", self.POS)
        w = [x for x in d["deadlines"] if x["kind"] == "weekend_close"][0]
        self.assertEqual((w["stage"], w["alert"]), ("WARN_15", "HIGH RISK"))

    def test_friday_deadline_in_summer_is_an_hour_earlier_in_utc(self):
        d = E.compute_deadlines(base_profile(), E.parse_ts("2026-07-03T18:00:00+00:00"), "+00:00")
        w = [x for x in d["deadlines"] if x["kind"] == "weekend_close"][0]
        self.assertEqual(w["at_utc"], "2026-07-03T19:45:00+00:00")

    def test_position_held_through_the_deadline_is_critical(self):
        d = E.compute_deadlines(base_profile(), E.parse_ts("2026-12-05T10:00:00+00:00"), "+00:00", self.POS)
        past = [x for x in d["deadlines"] if x["stage"] == "PAST_DUE"]
        self.assertEqual(len(past), 1)
        self.assertEqual(past[0]["alert"], "CRITICAL")
        self.assertEqual(past[0]["at_utc"], "2026-12-04T20:45:00+00:00")
        self.assertEqual(d["status"], "CRITICAL")

    def test_position_opened_after_the_weekend_is_not_past_due(self):
        pos = [{"id": "78", "symbol": "XAUUSD", "open_time": "2026-12-07T08:00:00+00:00"}]
        d = E.compute_deadlines(base_profile(), E.parse_ts("2026-12-07T09:00:00+00:00"), "+00:00", pos)
        self.assertEqual([x for x in d["deadlines"] if x["stage"] == "PAST_DUE"], [])

    def test_position_without_open_time_is_reported_unknown(self):
        d = E.compute_deadlines(base_profile(), E.parse_ts("2026-12-05T10:00:00+00:00"), "+00:00", [{"id": "9", "symbol": "XAUUSD"}])
        self.assertTrue(any("open time missing" in u["why"] for u in d["unknown"]))

    def test_no_universal_friday_rule(self):
        d = E.compute_deadlines(trailing_intraday_profile(), E.parse_ts("2026-12-04T19:50:00+00:00"), "+00:00", self.POS)
        self.assertEqual([x for x in d["deadlines"] if x["kind"] == "weekend_close"], [])
        self.assertTrue(any("allowed" in n for n in d["notes"]))

    def test_weekend_ban_without_time_is_unknown(self):
        p = base_profile()
        p["weekend_holding_allowed"] = R({"allowed": False, "close_deadline": None})
        d = E.compute_deadlines(p, NOW, "+00:00", self.POS)
        self.assertTrue(any(u["rule"] == "weekend_holding_allowed" for u in d["unknown"]))
        self.assertEqual(d["status"], "UNKNOWN")

    def test_clock_change_is_announced(self):
        d = E.compute_deadlines(base_profile(), E.parse_ts("2026-03-20T12:00:00+00:00"), "+00:00")
        self.assertEqual(d["dst_transitions_next_21_days"][0]["at_utc"], "2026-03-29T01:00:00+00:00")

    def test_daily_reset_on_sharptrader_clock(self):
        d = E.compute_deadlines(trailing_intraday_profile(), NOW, "+00:00")
        self.assertEqual(d["daily_reset"]["next_reset_utc"], "2026-12-02T22:00:00+00:00")   # 17:00 New York, winter
        self.assertEqual(d["daily_reset"]["minutes_to_reset"], 90.0)

    def test_overnight_cut_off(self):
        p = base_profile()
        p["overnight_holding_allowed"] = R({"allowed": False, "close_deadline": {"time": "16:50", "timezone": "America/New_York"}})
        d = E.compute_deadlines(p, E.parse_ts("2026-12-02T21:40:00+00:00"), "+00:00", self.POS)
        o = [x for x in d["deadlines"] if x["kind"] == "overnight_close" and x["stage"] != "PAST_DUE"][0]
        self.assertEqual((o["at_utc"], o["stage"]), ("2026-12-02T21:50:00+00:00", "WARN_15"))


class NewsTests(unittest.TestCase):
    EV = {"events": [{"time": "2026-12-04T13:30:00+00:00", "currency": "USD", "impact": "High", "title": "Synthetic payrolls", "enabled": True},
                     {"time": "2026-12-04T15:00:00+00:00", "currency": "EUR", "impact": "Medium", "title": "Synthetic survey", "enabled": True}],
          "sharptrader_filter": {"before_seconds": 10, "after_seconds": 10}}

    def test_inside_window(self):
        n = E.news_check(base_profile(), self.EV, E.parse_ts("2026-12-04T13:29:00+00:00"), ["XAUUSD", "EURGBP", "US30"])
        r = n["rules"][0]
        self.assertEqual(r["status"], "IN_RESTRICTED_WINDOW")
        w = r["windows"][0]
        self.assertEqual((w["window_start_utc"], w["window_end_utc"]), ("2026-12-04T13:28:00+00:00", "2026-12-04T13:32:00+00:00"))
        self.assertEqual(w["symbols_affected"], ["XAUUSD", "US30"])   # US30 through the profile's currency map
        self.assertEqual(len(r["windows"]), 1)                        # the medium-impact event is outside the rule's scope
        self.assertFalse(r["sharptrader_window_covers_rule"])

    def test_open_position_in_window_is_critical_when_exits_are_restricted(self):
        n = E.news_check(base_profile(), self.EV, E.parse_ts("2026-12-04T13:29:00+00:00"), [], [{"id": "5", "symbol": "XAUUSD"}])
        self.assertEqual(n["rules"][0]["alert"], "CRITICAL")
        self.assertEqual(n["rules"][0]["windows"][0]["positions_affected"], ["5"])

    def test_approaching_and_clear(self):
        n = E.news_check(base_profile(), self.EV, E.parse_ts("2026-12-04T13:10:00+00:00"), ["XAUUSD"])
        self.assertEqual((n["rules"][0]["status"], n["rules"][0]["alert"]), ("WINDOW_APPROACHING", "WARNING"))
        n = E.news_check(base_profile(), self.EV, E.parse_ts("2026-12-04T12:00:00+00:00"), ["XAUUSD"])
        self.assertEqual((n["rules"][0]["status"], n["status"]), ("CLEAR", "INFO"))

    def test_unaffected_symbol(self):
        n = E.news_check(base_profile(), self.EV, E.parse_ts("2026-12-04T13:29:00+00:00"), ["EURGBP"])
        self.assertEqual(n["rules"][0]["status"], "CLEAR")

    def test_empty_calendar_is_unknown(self):
        for doc in ({"events": []}, {"events": None}, None):
            n = E.news_check(base_profile(), doc, NOW, ["XAUUSD"])
            self.assertEqual(n["status"], "UNKNOWN")
            self.assertTrue(n["unknown"])

    def test_firm_without_news_restriction(self):
        n = E.news_check(trailing_intraday_profile(), {"events": []}, NOW, ["XAUUSD"])
        self.assertEqual((n["rules"][0]["status"], n["status"]), ("NOT_RESTRICTED", "INFO"))

    def test_profile_without_any_news_rule(self):
        p = base_profile()
        p["news_trading_rules"] = []
        self.assertEqual(E.news_check(p, self.EV, NOW)["status"], "UNKNOWN")


class PreflightTests(unittest.TestCase):
    def run_pf(self, profile=None, state=None, trade=None, now=NOW, context=None):
        return E.preflight(profile or fully_verified_profile(), state or good_state(), trade or good_trade(), now,
                           context or good_context(now))

    def test_fifteen_checks_and_approval(self):
        r = self.run_pf()
        self.assertEqual([c["n"] for c in r["checks"]], list(range(1, 16)))
        self.assertEqual(r["verdict"], "APPROVED FOR CONSIDERATION", [(c["n"], c["status"], c["detail"]) for c in r["checks"]])
        self.assertIn("not permission to execute", r["meaning"])
        self.assertEqual(r["checks"][5]["max_expected_loss"], 500.0)
        self.assertIn("no order was sent", r["actions_taken"])

    def test_unverified_rules_give_manual_review(self):
        r = self.run_pf(profile=base_profile())
        self.assertEqual(r["verdict"], "WARNING — MANUAL REVIEW REQUIRED")

    def test_blocked_by_daily_limit(self):
        r = self.run_pf(trade=good_trade(stop_loss_price=3564.5))   # 100 price units * 50 = 5000
        self.assertEqual(r["verdict"], "BLOCKED — RULE VIOLATION")
        self.assertEqual(r["checks"][6]["status"], "BLOCK")

    def test_blocked_by_combined_open_risk(self):
        pos = [{"id": "1", "symbol": "EURUSD", "strategy": "s", "strategy_status": "Running", "floating_pnl": -500.0,
                "pnl_at_stop": -4500.0, "stop_kind": "broker", "volume_lots": 1.0}]
        r = self.run_pf(state=good_state(open_positions=pos), trade=good_trade(stop_loss_price=3650.5))  # 700
        self.assertEqual(r["checks"][6]["status"], "BLOCK")
        self.assertIn("open positions at their stops", r["checks"][6]["detail"])

    def test_blocked_instrument_size_and_strategy(self):
        self.assertEqual(self.run_pf(trade=good_trade(symbol="BTCUSD.x"))["checks"][0]["status"], "BLOCK")
        self.assertEqual(self.run_pf(trade=good_trade(volume_lots=6))["checks"][2]["status"], "BLOCK")
        r = self.run_pf(trade=good_trade(strategy_categories=["latency_arbitrage"]))
        self.assertEqual((r["checks"][11]["status"], r["verdict"]), ("BLOCK", "BLOCKED — RULE VIOLATION"))

    def test_unknown_when_equity_is_missing(self):
        r = self.run_pf(state=good_state(equity=None))
        self.assertEqual(r["verdict"], "UNKNOWN — INSUFFICIENT DATA")
        self.assertEqual(r["checks"][6]["status"], "UNKNOWN")

    def test_unknown_when_session_is_down(self):
        ctx = good_context()
        ctx["sessions"][0]["trade_status"] = "DISCONNECTED"
        r = self.run_pf(context=ctx)
        self.assertEqual(r["checks"][12]["status"], "UNKNOWN")
        self.assertEqual(r["verdict"], "UNKNOWN — INSUFFICIENT DATA")

    def test_news_window_blocks(self):
        now = E.parse_ts("2026-12-04T13:29:00+00:00")
        r = self.run_pf(now=now, context=good_context(now), trade=good_trade(expected_hold_seconds=600))
        self.assertEqual(r["checks"][9]["status"], "BLOCK")

    def test_empty_calendar_cannot_approve(self):
        ctx = good_context()
        ctx["news"] = {"events": []}
        r = self.run_pf(context=ctx)
        self.assertEqual(r["checks"][9]["status"], "UNKNOWN")
        self.assertEqual(r["verdict"], "UNKNOWN — INSUFFICIENT DATA")

    def test_holding_past_the_weekend_deadline_blocks(self):
        now = E.parse_ts("2026-12-04T19:50:00+00:00")
        ctx = good_context(now)
        r = self.run_pf(now=now, context=ctx, trade=good_trade(expected_hold_seconds=7200))
        self.assertEqual(r["checks"][10]["status"], "BLOCK")
        r = self.run_pf(now=now, context=ctx, trade=good_trade(expected_hold_seconds=1200))
        self.assertEqual(r["checks"][10]["status"], "PASS")

    def test_hidden_stop_when_firm_wants_it_at_the_broker(self):
        p = fully_verified_profile()
        p["stop_loss_requirement"] = R({"required": True, "must_be_at_broker": True})
        r = self.run_pf(profile=p, trade=good_trade(stop_kind="hidden"))
        self.assertEqual(r["checks"][4]["status"], "BLOCK")
        r = self.run_pf(profile=p, trade=good_trade(stop_loss_price=None))
        self.assertEqual(r["checks"][4]["status"], "BLOCK")

    def test_missing_stop_makes_loss_unbounded(self):
        r = self.run_pf(trade=good_trade(stop_loss_price=None))
        self.assertEqual(r["checks"][5]["status"], "UNKNOWN")
        self.assertEqual(r["verdict"], "UNKNOWN — INSUFFICIENT DATA")

    def test_leverage_cap(self):
        r = self.run_pf(trade=good_trade(notional_account_currency=4000000.0))
        self.assertEqual(r["checks"][3]["status"], "BLOCK")

    def test_reconstructed_equity_is_only_a_warning_level_pass(self):
        r = self.run_pf(state=good_state(equity_source="reconstructed"))
        self.assertEqual(r["checks"][6]["status"], "WARN")
        self.assertEqual(r["verdict"], "WARNING — MANUAL REVIEW REQUIRED")


class ProgressTests(unittest.TestCase):
    def test_progress(self):
        s = E.derive_state(base_profile(), HISTORY, [], NOW)
        p = E.compute_progress(base_profile(), s, HISTORY, NOW)
        t = p["profit_target"]
        self.assertEqual((t["target_amount"], t["achieved_closed"], t["remaining"], t["progress_percent"]), (10000.0, 250.0, 9750.0, 2.5))
        self.assertEqual(p["trading_days"]["days"], ["2026-11-30", "2026-12-01", "2026-12-02"])
        self.assertEqual((p["trading_days"]["completed"], p["trading_days"]["remaining"]), (3, 1))
        self.assertEqual([d["net"] for d in p["daily_pnl"]], [500.0, -300.0, 50.0])
        st = p["statistics"]
        self.assertEqual((st["trades"], st["wins"], st["losses"], st["win_rate_percent"]), (4, 2, 2, 50.0))
        self.assertEqual((st["gross_profit"], st["gross_loss"], st["profit_factor"]), (700.0, -450.0, 1.56))
        self.assertEqual((st["average_win"], st["average_loss"], st["risk_reward_ratio"]), (350.0, -225.0, 1.56))
        self.assertEqual(st["max_drawdown_closed_balance"], 300.0)
        self.assertEqual(p["evaluation_deadline"]["status"], "NOT_APPLICABLE")
        self.assertEqual(len(p["by_strategy"]), 2)
        self.assertEqual(p["weekly_pnl"][0]["week"], "2026-W49")

    def test_consistency_rule(self):
        s = E.derive_state(base_profile(), HISTORY, [], NOW)
        c = E.compute_progress(base_profile(), s, HISTORY, NOW)["consistency"][0]
        self.assertEqual(c["status"], "VIOLATION")
        self.assertEqual((c["best_day_share_percent"], c["total_profit_needed_to_comply"]), (200.0, 1250.0))

    def test_trading_day_follows_the_firm_day_not_utc(self):
        h = {"complete_since_start": True, "closed_orders": [
            {"session": "PropAcct", "openTime": "2026-12-01T23:30:00+00:00", "closeTime": "2026-12-01T23:40:00+00:00",
             "profit": 10.0, "commission": -1.0, "swap": 0.0}]}
        p = E.compute_progress(base_profile(), {}, h, NOW)
        self.assertEqual(p["trading_days"]["days"], ["2026-12-02"])   # 00:30 in Prague is already the next firm day

    def test_profitable_day_definition(self):
        prof = base_profile()
        prof["minimum_trading_days"] = R({"count": 3, "definition": "profitable_day_min_percent", "min_profit_percent": 0.5})
        p = E.compute_progress(prof, {}, HISTORY, NOW)
        self.assertEqual(p["trading_days"]["days"], ["2026-11-30"])   # only +500 reaches 0.5% of 100k

    def test_risk_budget_and_no_prediction(self):
        s = E.derive_state(base_profile(), HISTORY, [], NOW)
        p = E.compute_progress(base_profile(), s, HISTORY, NOW)
        self.assertEqual(p["risk_budget"]["average_loss_percent_of_daily_limit"], 4.5)
        self.assertEqual(p["risk_budget"]["average_losses_that_fit_in_daily_limit"], 22)
        self.assertIn("not a prediction", p["pace_illustration"]["note"])

    def test_deadline_from_duration(self):
        prof = base_profile()
        prof["maximum_evaluation_duration"] = R({"days": 30, "unlimited": False})
        p = E.compute_progress(prof, {}, HISTORY, NOW)
        self.assertEqual(p["evaluation_deadline"]["deadline_utc"], "2026-12-22T23:00:00+00:00")


def facts(now_news_events=5):
    return {
        "as_of": "2026-12-02T20:30:00+00:00", "sharptrader": {"local_utc_offset": "+00:00"},
        "news": {"event_count": now_news_events, "enabled_count": now_news_events, "before_seconds": 10, "after_seconds": 10,
                 "include_high": True},
        "flow": {"hold_median_seconds": 111.8, "hold_p10_seconds": 46.2, "held_under_60s_percent": 19.4, "trades": 36, "period": "week"},
        "strategies": [
            {"id": 1, "label": "trend", "type": "TrendPulse", "status": "Stopped", "trade_sessions": ["PropAcct"],
             "use_news_filter": False, "news_action": 0, "time_to_start": "00:00:00", "time_to_stop": "00:00:00",
             "close_on_days": None, "equity_manager": {"enabled": False}, "categories": ["momentum_fast_feed"],
             "category_evidence": ["FastSessionName set"], "open_orders": 0,
             "instruments": [{"symbol": "XAUUSD", "enabled": True, "volume": 1.0, "volume_units": "units", "volume_lots": 0.01,
                              "stop_loss_points": 150, "stop_kind": "hidden", "worst_case_loss_per_trade": 1.5}]},
            {"id": 2, "label": "lock", "type": "LockCL2", "status": "Stopped", "trade_sessions": ["PropAcct", "Other"],
             "use_news_filter": True, "news_action": 1, "time_to_start": "00:00:00", "time_to_stop": "00:00:00",
             "close_on_days": {"MON": False, "TUE": False, "WED": False, "THU": False, "FRI": True, "SAT": False},
             "close_time": "20:29:59", "equity_manager": {"enabled": False}, "equity_control": {"enabled": False},
             "two_leg": True, "single_session": False, "min_order_lifetime_seconds": 600,
             "categories": ["latency_arbitrage", "cross_account_hedging"], "category_evidence": ["allowArbitrage1=true"],
             "open_orders": 0,
             "instruments": [{"symbol": "EURUSD", "enabled": True, "volume": 0.5, "volume_units": "lots", "volume_lots": 0.5,
                              "stop_loss_points": 40, "stop_kind": "hidden", "worst_case_loss_per_trade": 20.0}]},
            {"id": 3, "label": "elsewhere", "type": "Hedge", "status": "Running", "trade_sessions": ["NotThisAccount"],
             "use_news_filter": False, "instruments": []},
        ],
    }


class MatrixTests(unittest.TestCase):
    def rows(self, m, key, strategy=None):
        return [r for r in m["rows"] if r["rule_key"] == key and (strategy is None or r["strategy"] == strategy)]

    def test_only_strategies_on_the_account_are_judged(self):
        m = E.settings_matrix(base_profile(), facts(), NOW)
        self.assertNotIn("elsewhere", [r["strategy"] for r in m["rows"]])

    def test_news_filter_rows(self):
        m = E.settings_matrix(base_profile(), facts(), NOW)
        self.assertEqual(self.rows(m, "news_trading_rules", "trend")[0]["status"], "VIOLATION")      # filter off
        lock = self.rows(m, "news_trading_rules", "lock")[0]
        self.assertEqual(lock["status"], "VIOLATION")                                               # 10 s window vs 120 s
        self.assertIn("120", lock["required_action"])
        self.assertIn("only stops NEW entries", lock["limitation"])

    def test_news_action_zero_is_the_opposite_of_the_rule(self):
        f = facts()
        f["strategies"][1]["news_action"] = 0
        m = E.settings_matrix(base_profile(), f, NOW)
        self.assertIn("ONLY in the news window", self.rows(m, "news_trading_rules", "lock")[0]["required_action"])

    def test_wide_window_with_empty_calendar_is_a_warning(self):
        f = facts(0)
        f["news"].update(before_seconds=300, after_seconds=300)
        m = E.settings_matrix(base_profile(), f, NOW)
        row = self.rows(m, "news_trading_rules", "lock")[0]
        self.assertEqual(row["status"], "WARNING")
        self.assertIn("empty", row["required_action"])

    def test_friday_close_time_winter_and_summer(self):
        m = E.settings_matrix(base_profile(), facts(), NOW)
        self.assertEqual(self.rows(m, "weekend_holding_allowed", "lock")[0]["status"], "COMPLIANT")   # 20:29:59 vs 20:45 UTC
        self.assertEqual(self.rows(m, "weekend_holding_allowed", "trend")[0]["status"], "WARNING")    # no such parameter
        m = E.settings_matrix(base_profile(), facts(), E.parse_ts("2026-07-01T12:00:00+00:00"))
        row = self.rows(m, "weekend_holding_allowed", "lock")[0]
        self.assertEqual(row["status"], "VIOLATION")                                                 # deadline is 19:45 UTC in summer
        self.assertIn("19:35:00", row["required_action"])

    def test_clock_change_downgrades_a_compliant_close_time(self):
        m = E.settings_matrix(base_profile(), facts(), E.parse_ts("2026-03-20T12:00:00+00:00"))
        row = self.rows(m, "weekend_holding_allowed", "lock")[0]
        self.assertEqual(row["status"], "WARNING")
        self.assertIn("clock change", row["required_action"])

    def test_prohibited_strategy_and_hedging(self):
        m = E.settings_matrix(base_profile(), facts(), NOW)
        row = self.rows(m, "restricted_strategies", "lock")[0]
        self.assertEqual(row["status"], "VIOLATION")
        self.assertIn("no setting that makes a prohibited strategy compliant", row["required_action"])
        self.assertEqual(self.rows(m, "restricted_strategies", "trend")[0]["status"], "UNKNOWN")
        self.assertEqual(self.rows(m, "hedging_rules", "lock")[0]["status"], "VIOLATION")
        self.assertEqual(m["overall"], "VIOLATION")

    def test_size_stop_and_holding_rows(self):
        prof = base_profile()
        prof["minimum_holding_time"] = R({"seconds": 60, "applies": "every_trade"})
        m = E.settings_matrix(prof, facts(), NOW)
        self.assertEqual(self.rows(m, "maximum_position_size", "trend")[0]["status"], "COMPLIANT")
        self.assertEqual(self.rows(m, "stop_loss_requirement", "trend")[0]["status"], "WARNING")     # hidden stops
        self.assertEqual(self.rows(m, "minimum_holding_time", "lock")[0]["status"], "VIOLATION")     # p10 46 s < 60 s
        self.assertEqual(self.rows(m, "daily_loss_limit", "trend")[0]["status"], "WARNING")
        self.assertEqual(self.rows(m, "maximum_leverage")[0]["status"], "UNKNOWN")
        self.assertEqual(self.rows(m, "profit_target")[0]["status"], "NOT APPLICABLE")

    def test_oversized_lots_and_unknown_units(self):
        f = facts()
        f["strategies"][0]["instruments"][0].update(volume=600, volume_lots=6.0)
        m = E.settings_matrix(base_profile(), f, NOW)
        self.assertEqual(self.rows(m, "maximum_position_size", "trend")[0]["status"], "VIOLATION")
        f["strategies"][0]["instruments"][0].update(volume_lots=None)
        m = E.settings_matrix(base_profile(), f, NOW)
        self.assertEqual(self.rows(m, "maximum_position_size", "trend")[0]["status"], "UNKNOWN")

    def test_never_compliant_on_assumptions(self):
        p = base_profile()
        p["news_trading_rules"] = []
        m = E.settings_matrix(p, facts(), NOW)
        self.assertEqual(self.rows(m, "news_trading_rules")[0]["status"], "UNKNOWN")
        self.assertNotEqual(m["overall"], "COMPLIANT")


class AlertTests(unittest.TestCase):
    def test_no_profile_and_operational_facts(self):
        f = {"strategies": [{"label": "trendpulse_x", "type": "TrendPulse", "status": "Stopped", "open_orders": 1, "errors": 0},
                            {"label": "phantom", "type": "PhantomDrift", "status": "Stopped", "open_orders": 0, "errors": 8}],
             "sessions": [{"name": "cTrader", "quote_status": "CONNECTED", "trade_status": "CONNECTED", "is_trading_account": True,
                           "equity_reported": False, "connection_type": "FIX", "open_orders": 1},
                          {"name": "Feed", "quote_status": "DISCONNECTED", "trade_status": "DISCONNECTED", "open_orders": 0}],
             "news": {"event_count": 0}, "rejected_orders": 43, "rejected_reason": "TRADING_BAD_VOLUME",
             "scheduler_operational": False, "scheduler_note": "no task registered"}
        a = E.build_alerts(None, facts=f, now=NOW)
        ids = {x["id"]: x for x in a["alerts"]}
        self.assertEqual(ids["profile:missing"]["category"], "UNKNOWN")
        self.assertEqual(ids["strategy:stopped_with_positions:trendpulse_x"]["category"], "HIGH RISK")
        self.assertEqual(ids["data:equity_not_reported:cTrader"]["category"], "UNKNOWN")
        self.assertEqual(ids["news:calendar_empty"]["category"], "WARNING")
        self.assertEqual(ids["session:down:Feed"]["category"], "INFO")
        self.assertEqual(ids["strategy:errors:phantom"]["category"], "WARNING")
        self.assertEqual(ids["automation:not_running"]["category"], "UNKNOWN")
        self.assertEqual(a["highest"], "HIGH RISK")
        self.assertEqual(a["alerts"][0]["category"], "HIGH RISK")   # most severe first

    def test_alert_fields_required_by_the_spec(self):
        st = good_state(equity=96950.0, day_start_balance=101200.0)
        risk = E.compute_risk(base_profile(), st)
        a = E.build_alerts(base_profile(), risk=risk, validation=E.validate_profile(base_profile(), NOW), now=NOW)
        x = [al for al in a["alerts"] if al["id"] == "risk:daily"][0]
        for k in ("account", "prop_firm", "challenge_type", "applicable_rule", "current_measured_value", "maximum_allowed_value",
                  "remaining_buffer", "time_until_deadline_minutes", "recommended_action"):
            self.assertIn(k, x)
        self.assertEqual((x["category"], x["remaining_buffer"]), ("HIGH RISK", 750.0))
        self.assertIn("profile:unverified", [al["id"] for al in a["alerts"]])

    def test_missing_data_is_never_dropped(self):
        risk = E.compute_risk(base_profile(), good_state(equity=None, data_gaps=["commission_and_swap_all_zero"]))
        a = E.build_alerts(base_profile(), risk=risk, now=NOW)
        ids = [x["id"] for x in a["alerts"]]
        self.assertIn("risk:daily:unknown", ids)
        self.assertIn("data:commission_and_swap_all_zero", ids)

    def test_deadline_and_settings_alerts(self):
        d = E.compute_deadlines(base_profile(), E.parse_ts("2026-12-05T10:00:00+00:00"), "+00:00", DeadlineTests.POS)
        m = E.settings_matrix(base_profile(), facts(), NOW)
        a = E.build_alerts(base_profile(), deadlines=d, matrix=m, now=NOW)
        cats = {x["type"]: x["category"] for x in a["alerts"]}
        self.assertEqual(cats["weekend_close"], "CRITICAL")
        self.assertEqual(a["highest"], "CRITICAL")
        self.assertTrue(any(x["type"] == "settings_violation" for x in a["alerts"]))

    def test_disconnect_in_closure_window_is_critical(self):
        f = {"sessions": [{"name": "PropAcct", "quote_status": "CONNECTED", "trade_status": "DISCONNECTED", "open_orders": 2}],
             "in_mandatory_closure_window": True}
        a = E.build_alerts(base_profile(), facts=f, now=NOW)
        self.assertEqual([x for x in a["alerts"] if x["type"] == "broker_connection"][0]["category"], "CRITICAL")


class DiffAndStateTests(unittest.TestCase):
    def test_rule_change_is_material(self):
        old, new = base_profile(), base_profile()
        new["profile_version"] = 2
        new["daily_loss_limit"]["value"]["amount"] = 4
        new["news_trading_rules"][0]["window_before_seconds"] = 300
        new["official_sources"][0]["content_sha256"] = "bbb"
        old["official_sources"][0]["content_sha256"] = "aaa"
        d = E.diff_profiles(old, new)
        self.assertEqual(d["material_changes"], 2)
        self.assertEqual(sorted(c["rule"] for c in d["rule_changes"]), ["daily_loss_limit", "news_trading_rules[n1]"])
        self.assertIn("UseNewsFilter", d["settings_to_recheck"])
        self.assertIn("prop-firm-risk-guardian", d["rule_changes"][0]["skills_to_rerun"])
        self.assertEqual(d["source_changes"][0]["change"], "content changed")
        self.assertTrue(d["manual_verification_required"])

    def test_reverification_alone_is_not_a_change(self):
        old, new = base_profile(), base_profile()
        new["daily_loss_limit"]["verified_at"] = "2026-12-08"
        self.assertEqual(E.diff_profiles(old, new)["rule_changes"], [])

    def test_removed_rule_and_status_flip(self):
        old, new = base_profile(), base_profile()
        new["restricted_strategies"] = new["restricted_strategies"][:2]
        new["maximum_leverage"] = R({"default": 100, "by_asset_class": {"metals": 30}}, "UNVERIFIED", "STALE")
        d = E.diff_profiles(old, new)
        self.assertEqual(sorted(c["rule"] for c in d["rule_changes"]), ["maximum_leverage", "restricted_strategies[r3]"])
        self.assertEqual(d["material_changes"], 2)

    def test_rolling_state(self):
        p = base_profile()
        a1 = [{"id": "a", "category": "WARNING", "type": "t", "title": "x"}]
        r = E.state_update(None, p, {"as_of": "2026-12-02T23:05:00+00:00", "balance": 100250.0, "equity": 100150.0,
                                     "equity_source": "broker_reported"}, a1, {"task": "risk", "status": "OK"})
        day = r["days"]["2026-12-03"]
        self.assertEqual((day["day_start_balance"], day["day_start_equity"], day["capture_lag_minutes"], day["exact"]),
                         (100250.0, 100150.0, 5.0, True))
        r = E.state_update(r, p, {"as_of": "2026-12-03T10:00:00+00:00", "balance": 100900.0, "equity": 101400.0}, a1)
        self.assertEqual(r["hwm"]["equity_intraday_observed"], 101400.0)
        self.assertEqual(r["alerts"]["a"]["seen_count"], 2)
        r = E.state_update(r, p, {"as_of": "2026-12-03T23:20:00+00:00", "balance": 100700.0, "equity": 100700.0}, [])
        self.assertFalse(r["days"]["2026-12-04"]["exact"])                       # 20 minutes after the reset
        self.assertEqual(r["days"]["2026-12-03"]["eod_balance"], 100700.0)
        self.assertEqual(r["hwm"]["eod_balance_observed"], 100700.0)
        self.assertEqual(r["hwm"]["equity_intraday_observed"], 101400.0)         # the peak is kept
        self.assertEqual(r["alerts"]["a"]["status"], "resolved")
        self.assertEqual(len(r["runs"]), 1)
        self.assertEqual(len(r["snapshots"]), 3)


class ListRuleTests(unittest.TestCase):
    """A list rule with nothing recorded is 'not analysed'. It must never pass as 'the firm has no such rule'."""

    def rows(self, m, key, strategy=None):
        return [r for r in m["rows"] if r["rule_key"] == key and (strategy is None or r["strategy"] == strategy)]

    def test_list_state(self):
        p = base_profile()
        self.assertEqual(E.list_state(p, "mandatory_close_times"), "NONE_STATED")
        self.assertEqual(E.list_state(p, "consistency_rules"), "HAS_ITEMS")
        p["mandatory_close_times"] = []
        self.assertEqual(E.list_state(p, "mandatory_close_times"), "NOT_ANALYSED")
        p["mandatory_close_times"] = [not_found()]
        self.assertEqual(E.list_state(p, "mandatory_close_times"), "NOT_FOUND")
        self.assertEqual(E.list_items(p, "mandatory_close_times"), [])
        self.assertEqual(E.list_state({}, "consistency_rules"), "NOT_ANALYSED")

    def test_empty_lists_block_full_verification(self):
        p = fully_verified_profile()
        self.assertTrue(E.validate_profile(p, NOW)["fully_verified"])       # other_rules may stay empty
        for key in ("mandatory_close_times", "trading_session_restrictions", "consistency_rules", "news_trading_rules",
                    "restricted_strategies"):
            q = fully_verified_profile()
            q[key] = []
            v = E.validate_profile(q, NOW)
            self.assertTrue(v["valid"], v["errors"])
            self.assertFalse(v["fully_verified"], key)
            self.assertIn((key, "NOT_ANALYSED"), [(u["rule"], u["reason"]) for u in v["unverified"]])

    def test_not_found_placeholder_is_valid_and_stays_unverified(self):
        p = fully_verified_profile()
        p["trading_session_restrictions"] = [not_found()]
        p["restricted_strategies"] = [not_found()]
        v = E.validate_profile(p, NOW)
        self.assertTrue(v["valid"], v["errors"])
        self.assertFalse(v["fully_verified"])
        self.assertIn(("trading_session_restrictions[none]", "NOT_FOUND"), [(u["rule"], u["reason"]) for u in v["unverified"]])

    def test_deadlines_report_unanalysed_lists(self):
        p = base_profile()
        d = E.compute_deadlines(p, NOW, "+00:00")
        self.assertEqual([u["rule"] for u in d["unknown"]], [])
        self.assertTrue(any("states it has none" in n for n in d["notes"]))
        p["mandatory_close_times"], p["trading_session_restrictions"] = [], []
        d = E.compute_deadlines(p, NOW, "+00:00")
        self.assertEqual(sorted(u["rule"] for u in d["unknown"]), ["mandatory_close_times", "trading_session_restrictions"])
        p["mandatory_close_times"], p["trading_session_restrictions"] = [not_found()], [not_found()]
        d = E.compute_deadlines(p, NOW, "+00:00")
        self.assertEqual(d["unknown"], [])
        self.assertEqual(len([n for n in d["notes"] if "confirm with the firm" in n]), 2)

    def test_preflight_is_unknown_without_analysed_hours_or_close_times(self):
        p = fully_verified_profile()
        p["trading_session_restrictions"] = []
        r = E.preflight(p, good_state(), good_trade(), NOW, good_context(NOW))
        self.assertEqual((r["checks"][1]["status"], r["verdict"]), ("UNKNOWN", "UNKNOWN — INSUFFICIENT DATA"))
        self.assertIn("could not be evaluated", r["meaning"])
        p = fully_verified_profile()
        p["mandatory_close_times"] = []
        r = E.preflight(p, good_state(), good_trade(), NOW, good_context(NOW))
        self.assertEqual(r["checks"][10]["status"], "UNKNOWN")
        p["mandatory_close_times"] = [not_found()]
        p["trading_session_restrictions"] = [not_found()]
        r = E.preflight(p, good_state(), good_trade(), NOW, good_context(NOW))
        self.assertEqual((r["checks"][1]["status"], r["checks"][10]["status"]), ("PASS", "PASS"))
        self.assertIn("unverified", r["checks"][1]["detail"])

    def test_progress_reports_unanalysed_consistency(self):
        p = base_profile()
        p["consistency_rules"] = []
        pr = E.compute_progress(p, good_state(), HISTORY, NOW)
        self.assertEqual(pr["consistency"][0]["status"], "UNKNOWN")
        self.assertIn("consistency_rules_not_analysed", pr["data_gaps"])
        p["consistency_rules"] = [none_stated()]
        pr = E.compute_progress(p, good_state(), HISTORY, NOW)
        self.assertEqual(pr["consistency"], [])
        self.assertTrue(any("no consistency rule" in n for n in pr["notes"]))

    def test_matrix_rows_for_unanalysed_lists(self):
        p = base_profile()
        m = E.settings_matrix(p, facts(), NOW)
        self.assertEqual(self.rows(m, "mandatory_close_times")[0]["status"], "NOT APPLICABLE")
        self.assertEqual(self.rows(m, "trading_session_restrictions")[0]["status"], "NOT APPLICABLE")
        for key in ("mandatory_close_times", "trading_session_restrictions", "consistency_rules"):
            p[key] = []
        m = E.settings_matrix(p, facts(), NOW)
        for key in ("mandatory_close_times", "trading_session_restrictions", "consistency_rules"):
            self.assertEqual([r["status"] for r in self.rows(m, key)], ["UNKNOWN"], key)
        self.assertNotEqual(m["overall"], "COMPLIANT")

    def test_mandatory_close_is_compared_on_every_weekday(self):
        p = base_profile()
        p["mandatory_close_times"] = [item("m1", label="Daily close", weekdays=["MON", "TUE", "WED", "THU", "FRI"], time="21:00",
                                           timezone="Europe/Prague", applies_to="all", includes_pending_orders=True)]
        d = E.compute_deadlines(p, NOW, "+00:00")
        mc = [x for x in d["deadlines"] if x["kind"] == "mandatory_close"][0]
        self.assertEqual((mc["at_utc"], mc["weekdays"]), ("2026-12-03T20:00:00+00:00", ["MON", "TUE", "WED", "THU", "FRI"]))
        f = facts()                                             # 'lock' closes on Friday only, at 20:29:59
        row = self.rows(E.settings_matrix(p, f, NOW), "mandatory_close_times", "lock")[0]
        self.assertEqual(row["status"], "WARNING")
        self.assertIn("MON, TUE, WED, THU", row["required_action"])
        f["strategies"][1]["close_on_days"] = {k: True for k in ("MON", "TUE", "WED", "THU", "FRI")}
        row = self.rows(E.settings_matrix(p, f, NOW), "mandatory_close_times", "lock")[0]
        self.assertEqual(row["status"], "VIOLATION")            # 20:29:59 is after 21:00 Prague = 20:00 UTC
        f["strategies"][1]["close_time"] = "19:45:00"
        row = self.rows(E.settings_matrix(p, f, NOW), "mandatory_close_times", "lock")[0]
        self.assertEqual(row["status"], "COMPLIANT")
        self.assertEqual(self.rows(E.settings_matrix(p, f, NOW), "mandatory_close_times", "trend")[0]["status"], "WARNING")  # no such setting

    def test_open_news_window_alert_counts_down_to_its_end(self):
        now = E.parse_ts("2026-12-04T13:29:00+00:00")           # 60 s before the event, window is 120 s each side
        pos = [{"id": "9", "symbol": "EURUSD", "open_time": "2026-12-04T10:00:00+00:00"}]
        res = E.news_check(base_profile(), good_context(now)["news"], now, ["EURUSD"], pos)
        a = [x for x in E.build_alerts(base_profile(), news=res, now=now)["alerts"] if x["type"] == "news_restriction"][0]
        self.assertEqual((a["category"], a["time_until_deadline_minutes"]), ("CRITICAL", 3.0))
        self.assertIn("ends in 3 min", a["detail"])
        self.assertIn("13:28:00", a["maximum_allowed_value"])

    def test_verdict_meanings(self):
        r = E.preflight(fully_verified_profile(), good_state(), good_trade(stop_loss_price=3564.5), NOW, good_context(NOW))
        self.assertIn("BLOCK", r["meaning"])
        self.assertNotIn("APPROVED", r["meaning"])
        self.assertEqual(E.human("2026-12-04T21:45:00+01:00"), "Fri 4 Dec 21:45 UTC+01:00")
        self.assertEqual(E.human("2026-12-04T20:09:30+00:00", True), "Fri 4 Dec 20:09:30 UTC")


class CliTests(unittest.TestCase):
    def test_cli_round_trip(self):
        import subprocess
        import tempfile
        eng = os.path.join(ROOT, "shared", "scripts", "propfirm_engine.py")
        with tempfile.TemporaryDirectory() as d:
            pf, stf = os.path.join(d, "p.json"), os.path.join(d, "s.json")
            _write(pf, json.dumps(base_profile()))
            _write(stf, json.dumps(good_state()))
            out = subprocess.run([sys.executable, eng, "risk", "--profile", pf, "--state", stf], capture_output=True, text=True)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertEqual(json.loads(out.stdout)["daily"]["remaining"], 4950.0)
            out = subprocess.run([sys.executable, eng, "day-window", "--profile", pf, "--now", "2026-12-02T20:30:00+00:00"],
                                 capture_output=True, text=True)
            self.assertEqual(json.loads(out.stdout)["start_utc"], "2026-12-01T23:00:00+00:00")
            bad = os.path.join(d, "bad.json")
            _write(bad, "{not json")
            out = subprocess.run([sys.executable, eng, "risk", "--profile", bad, "--state", stf], capture_output=True, text=True)
            self.assertEqual(out.returncode, 2)
            self.assertIn("do not treat this as a pass", out.stdout)


def write_fixtures():
    """Write the synthetic documents used above as JSON examples (tests/fixtures and shared/references)."""
    fx = os.path.join(HERE, "fixtures")
    os.makedirs(fx, exist_ok=True)
    docs = {
        "profile.static-daily-balance.synthetic.json": base_profile(),
        "profile.trailing-intraday.synthetic.json": trailing_intraday_profile(),
        "profile.trailing-eod.synthetic.json": trailing_eod_profile(),
        "history.synthetic.json": HISTORY,
        "state.synthetic.json": good_state(),
        "trade.synthetic.json": good_trade(),
        "context.synthetic.json": good_context(),
        "settings-facts.synthetic.json": facts(),
        "news-events.synthetic.json": NewsTests.EV,
    }
    for name, doc in docs.items():
        with open(os.path.join(fx, name), "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
    with open(os.path.join(ROOT, "shared", "references", "example-profile.synthetic.json"), "w", encoding="utf-8") as fh:
        json.dump(base_profile(), fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    ex = os.path.join(ROOT, "shared", "references", "examples")
    os.makedirs(ex, exist_ok=True)
    for name in ("history", "state", "trade", "context", "settings-facts", "news-events"):
        with open(os.path.join(ex, name + ".synthetic.json"), "w", encoding="utf-8") as fh:
            json.dump(docs[name + ".synthetic.json"], fh, indent=2, ensure_ascii=False)
            fh.write("\n")
    return sorted(docs)


if __name__ == "__main__":
    if "--write-fixtures" in sys.argv:
        print("\n".join(write_fixtures()))
        sys.exit(0)
    unittest.main(verbosity=1)
