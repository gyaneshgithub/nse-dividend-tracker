"""Tests for the deterministic portfolio agent."""

from __future__ import annotations

from datetime import datetime, timezone

import agent
import coach
import forecast


def test_reconcile_gap_task(db):
    db.save_holding(
        {
            "ticker": "TCS",
            "name": "TCS",
            "shares": 10,
            "quarters": {"2026-Q1": 10},
            "dividends": [{"date": "2026-02-01", "amount": 10.0}],
            "reconcile": {"2026": {"actual": 30.0, "updatedAt": "2026-01-02T00:00:00+00:00"}},
            "status": "ok",
            "updatedAt": "2026-01-01T00:00:00+00:00",
        }
    )
    tasks = agent.reconcile_tasks(db.load_holdings(), 2026)
    gaps = [t for t in tasks if t["type"] == "reconcile-gap"]
    assert len(gaps) == 1
    assert gaps[0]["ticker"] == "TCS"
    assert gaps[0]["action"] == "open-reconcile"


def test_import_plan_update_mode(db):
    db.save_holding(
        {
            "ticker": "ITC",
            "name": "ITC",
            "shares": 5,
            "quarters": {"2026-Q1": 5},
            "dividends": [{"date": "2026-02-01", "amount": 2.0}],
            "status": "ok",
            "updatedAt": "2026-01-01T00:00:00+00:00",
        }
    )
    plan = agent.import_plan(
        db.load_holdings(),
        [{"ticker": "ITC", "qtys": [8, 8, 8, 8]}, {"ticker": "INFY", "qtys": [1, 1, 1, 1]}],
        2026,
        mode="upsert",
    )
    assert plan["counts"]["update"] == 1
    assert plan["counts"]["add"] == 1
    by = {r["ticker"]: r for r in plan["rows"]}
    assert by["ITC"]["action"] == "update"
    assert by["INFY"]["action"] == "add"


def test_holdings_table_csv_matches_calendar_view(db):
    db.save_holding(
        {
            "ticker": "ITC",
            "name": "ITC Ltd",
            "shares": 10,
            "quarters": {"2026-Q1": 10, "2026-Q2": 10},
            "dividends": [
                {"date": "2026-02-01", "amount": 2.0},
                {"date": "2026-05-01", "amount": 2.5},
            ],
            "price": 100,
            "pe": 20.5,
            "sectorPe": 34.9,
            "sector": "Consumer Staples",
            "week52High": 120,
            "status": "ok",
            "updatedAt": "2026-01-01T00:00:00+00:00",
        }
    )
    csv_text = agent.holdings_table_csv(2026)
    assert "Q1_qty" in csv_text
    assert "annual_income_inr" in csv_text
    assert "trailing_pe" in csv_text
    assert "ITC" in csv_text
    assert "20.5" in csv_text


def test_export_csv_includes_reconcile(db):
    db.save_holding(
        {
            "ticker": "RELIANCE",
            "name": "Reliance",
            "shares": 2,
            "quarters": {"2026-Q1": 2},
            "dividends": [{"date": "2026-03-01", "amount": 5.0}],
            "reconcile": {"2026": {"actual": 10.0, "updatedAt": "2026-03-02T00:00:00+00:00"}},
            "status": "ok",
            "updatedAt": "2026-01-01T00:00:00+00:00",
        }
    )
    csv_text = agent.export_csv(2026)
    assert "RELIANCE" in csv_text
    assert "10.0" in csv_text


def test_tax_playbook_fy(db):
    db.save_holding(
        {
            "ticker": "HDFCBANK",
            "name": "HDFC Bank",
            "shares": 1,
            "quarters": {"2025-Q2": 1, "2025-Q3": 1},
            "dividends": [
                {"date": "2025-06-01", "amount": 10.0},
                {"date": "2025-09-01", "amount": 10.0},
            ],
            "status": "ok",
            "updatedAt": "2026-01-01T00:00:00+00:00",
        }
    )
    pack = agent.tax_playbook("fy:2025")
    assert pack["totalIncome"] == 20.0
    assert pack["copyText"]


def test_dividend_refresh_diff_detects_new_and_change():
    old = [{"date": "2025-01-15", "amount": 5.0}]
    new = [
        {"date": "2025-01-15", "amount": 6.0},
        {"date": "2026-02-01", "amount": 4.0},
    ]
    changes = agent.dividend_refresh_diff(old, new)
    types = {c["type"] for c in changes}
    assert "dps-change" in types
    assert "new-payout" in types


def test_income_attribution_tasks_qty_dominant(db):
    db.save_holding(
        {
            "ticker": "TCS",
            "name": "TCS",
            "shares": 10,
            "quarters": {"2025-Q2": 10, "2026-Q2": 25},
            "dividends": [
                {"date": "2025-05-01", "amount": 2.0},
                {"date": "2026-05-01", "amount": 2.0},
            ],
            "status": "ok",
            "updatedAt": "2026-01-01T00:00:00+00:00",
        }
    )
    tasks = agent.income_attribution_tasks(db.load_holdings(), 2026)
    attrib = [t for t in tasks if t.get("type") == "income-attribution" and t.get("ticker") == "TCS"]
    assert len(attrib) == 1
    assert attrib[0]["action"] == "focus-quarter"
    assert "quantities" in attrib[0]["message"]


def test_coach_includes_income_attribution(db):
    db.save_holding(
        {
            "ticker": "ITC",
            "name": "ITC",
            "shares": 10,
            "quarters": {"2025-Q2": 10, "2026-Q2": 30},
            "dividends": [
                {"date": "2025-05-01", "amount": 5.0},
                {"date": "2026-05-01", "amount": 5.0},
            ],
            "status": "ok",
            "updatedAt": "2026-01-01T00:00:00+00:00",
        }
    )
    tasks = coach.build("2026")["tasks"]
    assert any(t.get("type") == "income-attribution" for t in tasks)


def test_compounder_tasks_qualifies_growing_streak(db):
    db.save_holding(
        {
            "ticker": "GROW",
            "name": "GrowCo",
            "shares": 10,
            "quarters": {"2026-Q2": 10},
            "dividends": [
                {"date": f"{year}-05-01", "amount": 2.0 + i * 0.3}
                for i, year in enumerate(range(2022, 2027))
            ],
            "status": "ok",
            "updatedAt": "2026-01-01T00:00:00+00:00",
        }
    )
    db.save_holding(
        {
            "ticker": "CUT",
            "name": "CutCo",
            "shares": 10,
            "quarters": {"2026-Q2": 10},
            "dividends": [
                {"date": "2022-05-01", "amount": 4.0},
                {"date": "2023-05-01", "amount": 4.0},
                {"date": "2024-05-01", "amount": 4.0},
                {"date": "2025-05-01", "amount": 1.5},
                {"date": "2026-05-01", "amount": 1.5},
            ],
            "status": "ok",
            "updatedAt": "2026-01-01T00:00:00+00:00",
        }
    )
    tasks = agent.compounder_tasks(db.load_holdings(), 2026, {"GROW": 5.0, "CUT": 5.0})
    types = {t["ticker"] for t in tasks if t.get("type") == "dividend-compounder"}
    assert "GROW" in types
    assert "CUT" not in types


def test_coach_includes_compounder(db):
    db.save_holding(
        {
            "ticker": "GROW",
            "name": "GrowCo",
            "shares": 10,
            "quarters": {"2026-Q2": 10},
            "dividends": [
                {"date": f"{year}-05-01", "amount": 2.0 + i * 0.3}
                for i, year in enumerate(range(2022, 2027))
            ],
            "status": "ok",
            "updatedAt": "2026-01-01T00:00:00+00:00",
        }
    )
    tasks = coach.build("2026")["tasks"]
    assert any(t.get("type") == "dividend-compounder" for t in tasks)


def test_cashflow_stress_tasks(db):
    db.save_holding(
        {
            "ticker": "WIDE",
            "name": "Wide",
            "shares": 100,
            "quarters": {"2026-Q2": 100},
            "dividends": [
                {"date": "2025-02-01", "amount": 10.0},
                {"date": "2025-05-01", "amount": 10.0},
                {"date": "2025-08-01", "amount": 10.0},
                {"date": "2025-11-01", "amount": 10.0},
            ],
            "status": "ok",
            "updatedAt": "2026-01-01T00:00:00+00:00",
        }
    )
    payload = forecast.build(12)
    tasks = agent.cashflow_stress_tasks(db.load_holdings(), payload)
    assert any(t.get("type") == "cashflow-stress" for t in tasks)


def test_save_holding_records_dividend_alerts_and_coach_task(db):
    db.save_holding(
        {
            "ticker": "INFY",
            "name": "Infosys",
            "shares": 10,
            "quarters": {"2026-Q1": 10},
            "dividends": [{"date": "2026-01-15", "amount": 12.0}],
            "status": "ok",
            "updatedAt": "2026-01-01T00:00:00+00:00",
        }
    )
    db.save_holding(
        {
            "ticker": "INFY",
            "name": "Infosys",
            "shares": 10,
            "quarters": {"2026-Q1": 10},
            "dividends": [
                {"date": "2026-01-15", "amount": 12.0},
                {"date": "2026-06-01", "amount": 14.0},
            ],
            "status": "ok",
            "updatedAt": "2026-06-02T00:00:00+00:00",
        }
    )
    holding = db.load_holdings()[0]
    assert any(a.get("type") == "new-payout" for a in holding.get("dividendAlerts") or [])
    tasks = coach.build("2026")["tasks"]
    assert any(t.get("type") == "new-payout" and t.get("ticker") == "INFY" for t in tasks)


def _deep_holding(ticker, price, high, dividends):
    return {
        "ticker": ticker,
        "name": ticker,
        "shares": 10,
        "quarters": {"2026-Q1": 10},
        "dividends": dividends,
        "price": price,
        "week52High": high,
        "week52Low": price * 0.7,
        "status": "ok",
        "lastFetched": datetime.now(timezone.utc).isoformat(),
        "updatedAt": "2026-06-01T00:00:00+00:00",
    }


def test_drawdown_entry_stable_dps(db):
    stable_divs = [{"date": f"{year}-05-01", "amount": 10.0} for year in range(2022, 2027)]
    db.save_holding(_deep_holding("STABLE", 800, 1000, stable_divs))
    tasks = agent.drawdown_entry_tasks(db.load_holdings(), 2026, {})
    types = [t for t in tasks if t["ticker"] == "STABLE"]
    assert len(types) == 1
    assert types[0]["type"] == "deep-drawdown-stable-dps"
    assert types[0]["priority"] == "p2"
    assert "20.0%" in types[0]["message"]


def test_drawdown_entry_with_cut_is_p1(db):
    divs = [
        {"date": "2022-05-01", "amount": 10.0},
        {"date": "2023-05-01", "amount": 10.0},
        {"date": "2024-05-01", "amount": 10.0},
        {"date": "2025-05-01", "amount": 4.0},
        {"date": "2026-05-01", "amount": 4.0},
    ]
    db.save_holding(_deep_holding("RISKY", 800, 1000, divs))
    tasks = agent.drawdown_entry_tasks(db.load_holdings(), 2026, {})
    match = [t for t in tasks if t["ticker"] == "RISKY"]
    assert len(match) == 1
    assert match[0]["type"] == "drawdown-dividend-risk"
    assert match[0]["priority"] == "p1"


def test_coach_includes_drawdown_tasks(db):
    db.save_holding(_deep_holding("STABLE", 800, 1000, [{"date": f"{y}-05-01", "amount": 8.0} for y in range(2022, 2027)]))
    data = coach.build("2026")
    assert data["ruleset"]["version"] == 8
    assert any(t.get("type") == "deep-drawdown-stable-dps" for t in data["tasks"])
