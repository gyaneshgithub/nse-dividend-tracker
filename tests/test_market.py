"""Tests for the NSE dividend parser and cache."""

from __future__ import annotations

import pytest

import market

HTML = """
<html>
<head><title>Reliance Industries (NSE:RELIANCE) Dividend History</title></head>
<body>
<script>
quote:{c:-2.5,s:1,p:1164.9,dp:0.2,h52:1611.8,l52:1152.2},
annual:"6.000 INR",
yield:"1.23%",
history:[
  {dt:"2026-06-05",amt:"6.000 INR",type:"Cash"},
  {dt:"2025-06-05",amt:"5.500 INR",type:"Cash"},
  {dt:"2024-06-05",amt:"0.000 INR",type:"Cash"}
],chartData:[]
</script>
</body>
</html>
"""


@pytest.fixture(autouse=True)
def clear_cache():
    market._cache.clear()
    yield
    market._cache.clear()


OVERVIEW_HTML = """
<html><head><title>Infosys (NSE:INFY)</title></head><body>
<table><tr><td>PE Ratio</td><td class="x">14.33</td></tr>
<tr><td>Forward PE</td><td class="x">14.20</td></tr>
<tr><td>EPS</td><td class="x">76.71</td></tr></table>
{t:"Sector",v:"Technology",u:"stocks/sector/technology"},{t:"Industry",v:"IT Services"}
<script>quote:{p:1500,h52:1600,l52:1200},history:[{dt:"2026-05-01",amt:"18.0 INR"}],chartData</script>
</body></html>
"""


def test_parse_fundamentals_from_overview_table():
    fund = market.parse_fundamentals(OVERVIEW_HTML)
    assert fund["pe"] == 14.33
    assert fund["forwardPe"] == 14.2
    assert fund["eps"] == 76.71
    assert fund["sector"] == "Technology"
    assert fund["industry"] == "IT Services"


def test_get_dividends_enriches_pe_from_overview(monkeypatch):
    calls = []

    def fake_fetch(symbol, page="dividend"):
        calls.append((symbol, page))
        if page == "dividend":
            return HTML
        return OVERVIEW_HTML

    monkeypatch.setattr(market, "_fetch_html", fake_fetch)
    monkeypatch.setenv("DIVIDEND_CACHE_TTL", "3600")
    payload = market.get_dividends("INFY")
    assert payload["pe"] == 14.33
    assert payload["sector"] == "Technology"
    assert ("INFY", "overview") in calls


def test_parse_dividends_extracts_company_and_history():
    payload = market.parse_dividends("RELIANCE", HTML)
    assert payload["symbol"] == "RELIANCE"
    assert payload["name"] == "Reliance Industries"
    assert payload["price"] == 1164.9
    assert payload["week52High"] == 1611.8
    assert payload["week52Low"] == 1152.2
    assert payload["annualDividend"] == 6.0
    assert payload["yieldPct"] == 1.23
    assert payload["currency"] == "INR"
    assert payload["dividends"] == [
        {"date": "2025-06-05", "amount": 5.5},
        {"date": "2026-06-05", "amount": 6.0},
    ]


def test_parse_dividends_without_history_raises_lookup_error():
    with pytest.raises(LookupError):
        market.parse_dividends("NODIV", "<html><title>No Dividend (NSE:NODIV)</title></html>")


def test_get_dividends_caches_and_respects_ttl(monkeypatch):
    calls = []

    def fake_fetch(symbol, page="dividend"):
        calls.append((symbol, page))
        return HTML if page == "dividend" else OVERVIEW_HTML

    monkeypatch.setattr(market, "_fetch_html", fake_fetch)
    monkeypatch.setenv("DIVIDEND_CACHE_TTL", "3600")

    first = market.get_dividends("reliance")
    second = market.get_dividends("RELIANCE")
    assert first == second
    assert calls == [("RELIANCE", "dividend"), ("RELIANCE", "overview")]

    monkeypatch.setenv("DIVIDEND_CACHE_TTL", "0")
    market.get_dividends("RELIANCE")
    assert calls == [
        ("RELIANCE", "dividend"),
        ("RELIANCE", "overview"),
        ("RELIANCE", "dividend"),
        ("RELIANCE", "overview"),
    ]


def test_get_dividends_rejects_invalid_symbol():
    with pytest.raises(ValueError):
        market.get_dividends("not a ticker")


def test_get_dividends_uses_overview_when_dividend_page_missing(monkeypatch):
    overview = """
    <html><head><title>Delhivery (NSE:DELHIVERY) Stock Price</title></head>
    <body><script>dividend:"n/a",dividendTable:null,"p":428.5,quote:{p:428.5},h52:512.0,l52:380.25</script></body></html>
    """

    def fake_fetch(symbol, page="dividend"):
        if page == "dividend":
            import urllib.error

            raise urllib.error.HTTPError("url", 404, "Not Found", None, None)
        return overview

    monkeypatch.setattr(market, "_fetch_html", fake_fetch)
    payload = market.get_dividends("DELHIVERY")
    assert payload["symbol"] == "DELHIVERY"
    assert payload["name"] == "Delhivery"
    assert payload["price"] == 428.5
    assert payload["week52High"] == 512.0
    assert payload["week52Low"] == 380.25
    assert payload["dividends"] == []


def test_get_dividends_tries_dot_slug_when_hyphen_returns_404(monkeypatch):
    calls = []

    def fake_fetch(symbol, page="dividend"):
        calls.append((symbol, page))
        if symbol == "NAM-INDIA":
            import urllib.error

            raise urllib.error.HTTPError("url", 404, "Not Found", None, None)
        if symbol == "NAM.INDIA":
            html = HTML.replace("RELIANCE", "NAM-INDIA").replace("Reliance Industries", "Nippon AMC")
            if page == "overview":
                return OVERVIEW_HTML.replace("Infosys", "Nippon AMC").replace("INFY", "NAM-INDIA")
            return html
        raise AssertionError(symbol)

    monkeypatch.setattr(market, "_fetch_html", fake_fetch)
    payload = market.get_dividends("NAM-INDIA")
    assert payload["symbol"] == "NAM-INDIA"
    assert calls == [
        ("NAM-INDIA", "dividend"),
        ("NAM.INDIA", "dividend"),
        ("NAM.INDIA", "overview"),
    ]
