#!/usr/bin/env python3
"""Write tests/fixtures/control-center.synthetic.json: a complete Control Center data file built only from
the synthetic fixtures. It exists to test the page with a linked challenge (computed limits, deadlines, news
windows, preflight verdicts, progress, registered tasks). Every label says SYNTHETIC; never publish it as an
account view."""
import json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "shared", "scripts"))
import propfirm_engine as E  # noqa: E402

FX = os.path.join(ROOT, "tests", "fixtures")


def load(name):
    with open(os.path.join(FX, name), encoding="utf-8") as fh:
        return json.load(fh)


AS_OF = "2026-12-04T20:10:00+00:00"          # a Friday, 35 minutes before the synthetic weekend deadline
now = E.parse_ts(AS_OF)
profile = load("profile.static-daily-balance.synthetic.json")
history = load("history.synthetic.json")
trade = load("trade.synthetic.json")
context = load("context.synthetic.json")

EM = {"enabled": False, "units": "%", "max_loss": 0.0, "max_profit": 0.0}
DAYS = {"MON": False, "TUE": False, "WED": False, "THU": False, "FRI": True, "SAT": False}
strategies = [
    {"id": 1, "label": "synthetic-trend", "type": "TrendPulse", "status": "Running", "trading_enabled": True, "sessions_text": "Feed vs PropAcct",
     "trade_sessions": ["PropAcct"], "feed_session": "Feed", "errors": 0, "open_orders": 1, "use_news_filter": True, "news_action": 1,
     "time_to_start": "07:00:00", "time_to_stop": "20:00:00", "trading_intervals": [], "close_on_days": DAYS, "close_time": "20:30:00",
     "equity_manager": EM, "equity_control": {"enabled": True, "max_loss_percent": 3, "max_loss_value": 0, "low_barrier": 0}, "two_leg": False,
     "categories": ["trend_following"], "category_evidence": ["synthetic"], "flags": {}, "other": {"TradePause": 5},
     "instruments": [{"symbol": "XAUUSD", "enabled": True, "volume": 50.0, "volume_units": "units", "volume_lots": 0.5, "digits": 2,
                      "stop_loss_points": 1000.0, "take_profit_points": 2000.0, "trailing_step_points": 200.0, "stop_kind": "hidden",
                      "worst_case_loss_per_trade": 500.0}], "disabled_instruments": []},
    {"id": 2, "label": "synthetic-grid", "type": "PhantomDrift", "status": "Stopped", "trading_enabled": True, "sessions_text": "PropAcct vs PropAcct",
     "trade_sessions": ["PropAcct"], "feed_session": "Feed", "errors": 2, "open_orders": 1, "use_news_filter": False, "news_action": 0,
     "time_to_start": "00:00:00", "time_to_stop": "00:00:00", "trading_intervals": [], "close_on_days": None, "close_time": None,
     "equity_manager": EM, "two_leg": True, "single_session": True, "categories": ["grid", "martingale"],
     "category_evidence": ["synthetic LotExponent 1.7"], "flags": {"lot_growth": "LotExponent 1.7"}, "other": {},
     "instruments": [{"symbol": "EURUSD", "enabled": True, "volume": 20000.0, "volume_units": "units", "volume_lots": 0.2, "digits": 5,
                      "stop_loss_points": 300.0, "take_profit_points": 600.0, "trailing_step_points": 0.0, "stop_kind": "hidden",
                      "worst_case_loss_per_trade": 60.0}], "disabled_instruments": ["USDJPY"]},
]
positions = [
    {"id": "T-1001", "ticket": "T-1001", "session": "PropAcct", "symbol": "XAUUSD", "side": "BUY", "volume": 50.0, "volume_units": "units (ounces)",
     "volume_lots": 0.5, "open_time": "2026-12-04T15:05:00+00:00", "open_price": 3664.5, "strategy": "synthetic-trend", "strategy_status": "Running",
     "session_connected": True, "floating_pnl": 150.0, "floating_pnl_source": "synthetic", "stop_price": 3654.5, "stop_kind": "hidden",
     "pnl_at_stop": -500.0, "stop_slippage_estimate": 15.0, "commission": 0.0, "swap": 0.0, "asset_class": "metals"},
    {"id": "T-1002", "ticket": "T-1002", "session": "PropAcct", "symbol": "EURUSD", "side": "SELL", "volume": 20000.0, "volume_units": "units",
     "volume_lots": 0.2, "open_time": "2026-12-04T12:40:00+00:00", "open_price": 1.0852, "strategy": "synthetic-grid", "strategy_status": "Stopped",
     "session_connected": True, "floating_pnl": -42.0, "floating_pnl_source": "synthetic", "stop_price": 1.0882, "stop_kind": "hidden",
     "take_profit_note": "synthetic note", "pnl_at_stop": -60.0, "stop_slippage_estimate": 4.0, "commission": 0.0, "swap": 0.0, "asset_class": "forex"},
]
sessions = [
    {"name": "PropAcct", "quote_connection": "FIX", "trade_connection": "FIX", "quote_status": "CONNECTED", "trade_status": "CONNECTED",
     "last_tick": "2026-12-04T20:09:58+00:00", "open_orders": 2, "avg_exec_ms_close": 210, "avg_slippage_close": 12, "equity": 100608.0,
     "balance": 100500.0, "equity_reported": True, "is_trading_account": True, "connection_type": "FIX", "account_currency": "USD"},
    {"name": "Feed", "quote_connection": "FEED", "trade_connection": "FEED", "quote_status": "CONNECTED", "trade_status": "CONNECTED",
     "last_tick": "2026-12-04T20:09:59+00:00", "open_orders": 0, "equity": None, "balance": None, "is_trading_account": False},
]
events = {"events": [{"time": "2026-12-04T20:11:30+00:00", "currency": "USD", "impact": "High", "title": "Synthetic speech", "enabled": True},
                     {"time": "2026-12-04T20:35:00+00:00", "currency": "EUR", "impact": "High", "title": "Synthetic release", "enabled": True}],
          "sharptrader_filter": {"before_seconds": 10, "after_seconds": 10}}
news = {"read_at": AS_OF, "event_count": 2, "enabled_count": 2, "before_seconds": 10, "after_seconds": 10, "include_high": True,
        "include_medium": True, "include_low": False, "symbols_filter": "EUR,USD", "strategies_using_filter": 1, "events": events["events"], "hint": ""}
state = {"as_of": AS_OF, "equity_source": "broker_reported", "account_status": "active", "balance": 100500.0, "equity": 100608.0,
         "floating_pnl": 108.0, "day_start_balance": 100950.0, "day_start_equity": None, "hwm": {}, "open_positions": positions,
         "pending_orders": [], "data_gaps": []}
facts = {"as_of": AS_OF, "sharptrader": {"local_utc_offset": "+00:00"}, "news": news,
         "flow": {"hold_median_seconds": 900.0, "hold_p10_seconds": 95.0, "held_under_60s_percent": 4.0, "trades": 25, "period": "week (synthetic)"},
         "strategies": strategies, "sessions": sessions, "rejected_orders": 0, "scheduler_operational": True, "data_gaps": []}

validation = E.validate_profile(profile, now)
risk = E.compute_risk(profile, state)
deadlines = E.compute_deadlines(profile, now, "+00:00", positions, [])
news_res = E.news_check(profile, events, now, ["XAUUSD", "EURUSD"], positions)
matrix = E.settings_matrix(profile, facts, now)
progress = E.compute_progress(profile, state, history, now, positions)
ctx_now = dict(context, sessions=[{"name": "PropAcct", "quote_status": "CONNECTED", "trade_status": "CONNECTED", "last_tick": "2026-12-04T20:09:58+00:00"}],
               news=events)
pre_now = E.preflight(profile, state, trade, now, ctx_now)
calm = E.parse_ts("2026-12-02T20:30:00+00:00")
pre_calm = E.preflight(profile, load("state.synthetic.json"), trade, calm, context)
alerts = E.build_alerts(profile, risk=risk, deadlines=deadlines, news=news_res, matrix=matrix, facts=facts, validation=validation, now=now)
active = sorted(alerts["alerts"], key=lambda a: (-E.SEVERITY.get(a["category"], 0), a["id"]))
counts = {}
for a in active:
    counts[a["category"]] = counts.get(a["category"], 0) + 1

with open(os.path.join(ROOT, "shared", "references", "rules-profile.template.json"), encoding="utf-8") as fh:
    template = json.load(fh)
keys = [k for k in template if isinstance(template[k], (dict, list)) and k in set(E.RULE_KEYS) | set(E.LIST_RULE_KEYS)]
catalog = [{"group": "All rules (synthetic catalogue)", "rules": [{"key": k, "label": k.replace("_", " ").capitalize()} for k in keys]}]

P = {"trades": 25, "wins": 14, "losses": 11, "win_rate": 56.0, "net": 500.0, "gross_profit": 2100.0, "gross_loss": -1600.0, "profit_factor": 1.31,
     "avg_win": 150.0, "avg_loss": -145.45, "largest_win": 500.0, "largest_loss": -450.0, "max_dd_closed": 450.0}
data = {
    "schema": 1, "generated_at": AS_OF, "generated_by": "SYNTHETIC TEST FIXTURE (not an account)", "mode": "READ-ONLY", "data_time": AS_OF,
    "engine_version": E.ENGINE_VERSION,
    "sharptrader": {"version": "synthetic", "local_time": AS_OF, "utc_offset": "+00:00", "time_zone_label": "UTC", "allowed": {"read": True}},
    "account": {"linked": True, "session": "PropAcct", "label": "PropAcct (synthetic)", "status": "synthetic"},
    "profile": profile, "profile_validation": validation, "rule_catalog": catalog,
    "checklist": [{"item": "Verified rules profile", "status": "PARTIAL", "detail": "%d rules unverified (synthetic)." % validation["unverified_count"]},
                  {"item": "Scheduled monitoring", "status": "OK", "detail": "synthetic"}],
    "sessions": sessions, "strategies": strategies, "other_strategies": [], "open_positions": positions, "orders": {"pending_listed": 0, "rejected": 0},
    "news": news,
    "performance": {"scope": "synthetic", "read_at": AS_OF, "note": "Synthetic figures.",
                    "periods": [dict(P, label="Today", **{"from": "2026-12-04T00:00:00+00:00"}), dict(P, label="All", **{"from": None})],
                    "by_symbol_all": [{"symbol": "XAUUSD", "trades": 20, "net": 620.0}, {"symbol": "EURUSD", "trades": 5, "net": -120.0}],
                    "flow_week": {"trades": 25, "buy_percent": 52.0, "hold_p10": 95.0, "hold_median": 900.0, "hold_p90": 5400.0, "under_10s": 0.0,
                                  "under_60s": 4.0, "under_5min": 28.0, "under_1h": 84.0, "active_days": 5,
                                  "opens_by_hour": [0] * 7 + [2, 3, 1, 0, 2, 4, 3, 2, 1, 2, 1, 2, 2, 0, 0, 0, 0]},
                    "stop_example": {"ticket": "T-0990", "planned_loss": 500.0, "actual_loss": 512.0, "note": "synthetic"}},
    "matrix": matrix, "risk": risk, "deadlines": deadlines, "news_check": news_res,
    "preflight": {"evaluations": [pre_now, pre_calm]}, "progress": progress,
    "reports": [{"id": "eod-synthetic", "type": "Daily end-of-day", "title": "Daily end-of-day (synthetic)", "generated_at": AS_OF, "status": "GENERATED",
                 "period": "synthetic", "sections": [{"title": "Compliance", "lines": ["Synthetic line one.", "Synthetic line two."]}]},
                {"id": "monthly", "type": "Monthly", "status": "NOT GENERATED", "why": "synthetic"}],
    "alerts": {"active": active, "counts": counts,
               "history": [dict(active[-1], id="resolved-synthetic", title="Resolved synthetic incident")] if active else [], "history_note": ""},
    "automation": {"operational": True, "summary": "Synthetic: tasks registered.",
                   "scheduler": [{"k": "Registered prop-firm tasks", "v": "2"}, {"k": "Last run", "v": "synthetic", "d": "synthetic"}],
                   "tasks": [{"task": "Pre-close position review", "proposed": "60 and 15 minutes before closure", "scheduler": "Two fixed-time tasks",
                              "skill": "prop-firm-session-guardian", "status": "ACTIVE", "blocked_by": ""},
                             {"task": "Drawdown monitoring", "proposed": "Every 1 minute", "scheduler": "Not possible with a chat scheduler",
                              "skill": "prop-firm-risk-guardian", "status": "NOT REGISTERED", "blocked_by": "Needs an independent monitor"}],
                   "runs": [{"at": AS_OF, "task": "Pre-close position review", "status": "OK", "summary": "synthetic"},
                            {"at": "2026-12-04T19:10:00+00:00", "task": "Pre-close position review", "status": "FAILED", "summary": "SharpTrader not reachable (synthetic)"}],
                   "independent_monitor": ["synthetic"], "capabilities": [{"need": "Open positions", "tool": "get_orders", "coverage": "FULL", "note": ""}],
                   "proposed_tools": ["get_account_info(session)"]},
}
out = os.path.join(FX, "control-center.synthetic.json")
with open(out, "w", encoding="utf-8") as fh:
    json.dump(data, fh, indent=1, ensure_ascii=False)
    fh.write("\n")
if __name__ == "__main__":
    print("risk:", risk["status"], "| daily:", risk["daily"]["status"], risk["daily"].get("remaining"), "| overall:", risk["overall"]["status"],
          risk["overall"].get("remaining"), "| unbounded:", len(risk["open_risk"]["unbounded_positions"]))
    print("deadlines:", [(d["label"], d["stage"], d["minutes_remaining"]) for d in deadlines["deadlines"]])
    print("news:", news_res["status"], "| matrix:", matrix["overall"], matrix["counts"])
    print("preflight now:", pre_now["verdict"], "| calm:", pre_calm["verdict"], "| keys:", sorted(pre_now.keys()))
    print("progress:", progress["profit_target"]["status"], progress["profit_target"].get("progress_percent"), "| alerts:", counts)
    print("wrote", os.path.relpath(out, ROOT), os.path.getsize(out), "bytes")
