#!/usr/bin/env python3
"""Live NSE dividend data for the Dividend Tracker.

Data source: stockanalysis.com (NSE listed companies), parsed from the
dividend page's embedded JSON. Responses are cached in memory for 6 hours.
"""

from html import unescape as html_unescape
import os
import re
import ssl
import time
import urllib.parse
import urllib.request

UPSTREAM = "https://stockanalysis.com/quote/nse/{symbol}/dividend/"
OVERVIEW_UPSTREAM = "https://stockanalysis.com/quote/nse/{symbol}/"
UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
DEFAULT_CACHE_TTL = 6 * 3600
# Bump when cached payload shape changes (e.g. overview P/E enrichment).
CACHE_SCHEMA = 2


def _cache_ttl():
    """Read DIVIDEND_CACHE_TTL (seconds) on each call; tests can override it."""
    try:
        return max(0, int(os.environ.get("DIVIDEND_CACHE_TTL", DEFAULT_CACHE_TTL)))
    except ValueError:
        return DEFAULT_CACHE_TTL


CACHE_TTL = DEFAULT_CACHE_TTL
SYMBOL_RE = re.compile(r"^(?=.{2,15}$)[A-Z][A-Z0-9]*(?:[-.][A-Z0-9]+)*$")
_cache = {}


def _upstream_candidates(symbol):
    """stockanalysis.com slugs sometimes use dots where NSE uses hyphens (NAM.INDIA)."""
    ordered = [symbol, symbol.replace("-", "."), symbol.replace(".", "-")]
    seen = set()
    for candidate in ordered:
        key = candidate.upper()
        if key not in seen:
            seen.add(key)
            yield key


def _fetch_html(symbol, page="dividend"):
    template = UPSTREAM if page == "dividend" else OVERVIEW_UPSTREAM
    url = template.format(symbol=urllib.parse.quote(symbol))
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    context = ssl.create_default_context()
    with urllib.request.urlopen(request, timeout=25, context=context) as response:
        return response.read().decode("utf-8", "replace")


def _extract_quoted_field(html, field):
    """Numeric or string field from embedded quote-like JSON (peRatio, eps, ...)."""
    num = re.search(
        rf'(?:^|[,{{\s])["\']?{re.escape(field)}["\']?\s*:\s*([0-9.]+)',
        html,
    )
    if num:
        try:
            return float(num.group(1))
        except ValueError:
            return None
    text = re.search(
        rf'(?:^|[,{{\s])["\']?{re.escape(field)}["\']?\s*:\s*"([^"]+)"',
        html,
    )
    if text:
        value = text.group(1).strip()
        return value if value and value.lower() not in ("n/a", "na", "null") else None
    return None


def _positive_float(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _extract_label_metric(html, label):
    """Loose fallback when table markup does not match."""
    pattern = rf"{re.escape(label)}[^\d]{{0,80}}?([0-9]{{1,4}}(?:\.[0-9]+)?)"
    match = re.search(pattern, html, re.I)
    return _positive_float(match.group(1)) if match else None


def _extract_table_metric(html, label):
    """Svelte overview tables: PE Ratio</td><td …>14.33"""
    match = re.search(
        rf"{re.escape(label)}.*?<td[^>]*>.*?([0-9]{{1,4}}(?:\.[0-9]+)?)",
        html,
        re.I | re.S,
    )
    return _positive_float(match.group(1)) if match else None


def _extract_info_value(html, label):
    """Embedded info rows: {t:"Sector",v:"Technology",...}"""
    match = re.search(rf'{re.escape(label)}"?,v:"([^"]+)"', html, re.I)
    if not match:
        return None
    value = html_unescape(match.group(1).strip())
    if value.lower() in ("n/a", "na", "-", "null", "none"):
        return None
    return value


def parse_fundamentals(html):
    """Trailing/forward P/E, EPS, sector and industry when present in page HTML."""
    pe = (
        _extract_table_metric(html, "PE Ratio")
        or _extract_quoted_field(html, "peRatio")
        or _positive_float(_extract_quoted_field(html, "pe"))
        or _extract_label_metric(html, "PE Ratio")
    )
    forward_pe = (
        _extract_table_metric(html, "Forward PE")
        or _extract_quoted_field(html, "forwardPe")
        or _extract_quoted_field(html, "fwdPe")
        or _extract_quoted_field(html, "forwardPE")
        or _extract_label_metric(html, "Forward PE")
    )
    eps = (
        _extract_table_metric(html, "EPS")
        or _positive_float(_extract_quoted_field(html, "eps"))
        or _extract_label_metric(html, "EPS")
    )

    sector = _extract_info_value(html, "Sector")
    if not sector:
        sector_raw = _extract_quoted_field(html, "sector")
        if isinstance(sector_raw, str):
            sector = sector_raw

    industry = _extract_info_value(html, "Industry")
    if not industry:
        industry_raw = _extract_quoted_field(html, "industry")
        if isinstance(industry_raw, str):
            industry = industry_raw

    return {
        "pe": _positive_float(pe),
        "forwardPe": _positive_float(forward_pe),
        "eps": _positive_float(eps),
        "sector": str(sector)[:120] if sector else None,
        "industry": str(industry)[:200] if industry else None,
    }


def _merge_fundamentals(payload, fundamentals, prefer=False):
    if not fundamentals:
        return payload
    for key in ("pe", "forwardPe", "eps", "sector", "industry"):
        if not fundamentals.get(key):
            continue
        if prefer or not payload.get(key):
            payload[key] = fundamentals[key]
    return payload


def _enrich_from_overview(upstream, payload):
    """Dividend pages lack P/E tables; overview is the authoritative valuation source."""
    try:
        overview_html = _fetch_html(upstream, "overview")
    except urllib.error.HTTPError:
        return payload
    return _merge_fundamentals(
        payload,
        parse_fundamentals(overview_html),
        prefer=True,
    )


def parse_dividends(symbol, html):
    name = _parse_name_from_title(html, symbol)
    price = _extract_price(html)
    week52_high, week52_low = _extract_week52(html)

    annual = None
    annual_match = re.search(r'annual:"([0-9.,]+)\s*INR"', html)
    if annual_match:
        annual = float(annual_match.group(1).replace(",", ""))

    yield_pct = None
    yield_match = re.search(r'yield:"([0-9.]+)%"', html)
    if yield_match:
        yield_pct = float(yield_match.group(1))

    # Dividend history: history:[{dt:"2026-06-05",amt:"6.000 INR",...},...],chartData
    dividends = []
    history_match = re.search(r"history:\[(.*?)\]\s*,\s*chartData", html, re.S)
    if not history_match:
        history_match = re.search(r"history:\[(.*?)\]", html, re.S)
    if history_match:
        for entry in re.finditer(
            r'dt:"([0-9]{4}-[0-9]{2}-[0-9]{2})"\s*,\s*amt:"([0-9.]+)\s*INR"',
            history_match.group(1),
        ):
            date, amount = entry.group(1), float(entry.group(2))
            if amount > 0:
                dividends.append({"date": date, "amount": amount})
    dividends.sort(key=lambda item: item["date"])

    if not dividends:
        raise LookupError("No dividend data found for this ticker")

    fundamentals = parse_fundamentals(html)
    return _dividend_payload(
        symbol,
        name,
        price,
        annual,
        yield_pct,
        dividends,
        week52_high,
        week52_low,
        fundamentals,
    )


def _extract_week52(html):
    """52-week high and low from the embedded quote JSON.

    The dividend page carries the same quote object as the overview page, so
    ``h52:1611.8,l52:1152.2`` arrives without a second request.
    """

    def value(field):
        match = re.search(rf'(?:^|[,{{\s])["\']?{field}["\']?\s*:\s*([0-9.]+)', html)
        return float(match.group(1)) if match else None

    return value("h52"), value("l52")


def _extract_price(html):
    price = None
    quote = re.search(r"quote:\{([^}]*)\}", html)
    if quote:
        price_match = re.search(r"(?:^|,)\s*p:([0-9.]+)", quote.group(1))
        if price_match:
            price = float(price_match.group(1))
    if price is None:
        json_price = re.search(r'"p":([0-9.]+)', html)
        if json_price:
            price = float(json_price.group(1))
    return price


def _parse_name_from_title(html, symbol):
    name = symbol
    title = re.search(r"<title>([^<]+)</title>", html)
    if title:
        match = re.match(r"(.+?)\s+\(NSE:", title.group(1))
        if match:
            name = html_unescape(match.group(1).strip())
    return name


def _dividend_payload(
    symbol,
    name,
    price,
    annual,
    yield_pct,
    dividends,
    week52_high=None,
    week52_low=None,
    fundamentals=None,
):
    payload = {
        "symbol": symbol,
        "name": name,
        "price": price,
        "currency": "INR",
        "annualDividend": annual,
        "yieldPct": yield_pct,
        "week52High": week52_high,
        "week52Low": week52_low,
        "dividends": dividends,
        "source": "stockanalysis.com (NSE)",
    }
    if fundamentals:
        payload.update(fundamentals)
    return payload


def parse_quote_without_dividends(symbol, html):
    """Listed stock with no dividend history page (e.g. DELHIVERY)."""
    name = _parse_name_from_title(html, symbol)
    price = _extract_price(html)
    week52_high, week52_low = _extract_week52(html)
    flagged = 'dividend:"n/a"' in html or "dividendTable:null" in html
    if not flagged and price is None:
        raise LookupError("No dividend data found for this ticker")
    fundamentals = parse_fundamentals(html)
    return _dividend_payload(
        symbol,
        name,
        price,
        None,
        None,
        [],
        week52_high,
        week52_low,
        fundamentals,
    )


def get_dividends(symbol):
    symbol = str(symbol or "").strip().upper()
    if not SYMBOL_RE.fullmatch(symbol):
        raise ValueError("Invalid NSE symbol")
    now = time.time()
    cached = _cache.get(symbol)
    if cached:
        cached_at, payload, schema = (
            cached if len(cached) == 3 else (cached[0], cached[1], 0)
        )
        if now - cached_at < _cache_ttl() and schema >= CACHE_SCHEMA:
            return payload
    last_error = None
    candidates = list(_upstream_candidates(symbol))
    for upstream in candidates:
        try:
            html = _fetch_html(upstream, "dividend")
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                last_error = exc
                continue
            raise
        try:
            payload = parse_dividends(symbol, html)
            payload = _enrich_from_overview(upstream, payload)
            _cache[symbol] = (now, payload, CACHE_SCHEMA)
            return payload
        except LookupError:
            continue

    for upstream in candidates:
        try:
            overview = _fetch_html(upstream, "overview")
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                last_error = exc
                continue
            raise
        try:
            payload = parse_dividends(symbol, overview)
        except LookupError:
            try:
                payload = parse_quote_without_dividends(symbol, overview)
            except LookupError:
                continue
        _cache[symbol] = (now, payload, CACHE_SCHEMA)
        return payload
    if last_error is not None:
        raise last_error
    raise LookupError("No dividend data found for this ticker")
