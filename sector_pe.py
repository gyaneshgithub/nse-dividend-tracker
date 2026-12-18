#!/usr/bin/env python3
"""Manually maintained sector P/E benchmarks for valuation comparisons.

Sector multiples are read from ``data/sector_pe_benchmarks.json``. Update that
file by hand when NSE sector index factsheets change; nothing here hits the
network.
"""

from __future__ import annotations

import json
import os
import threading

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _data_dir():
    value = os.path.expanduser(os.environ.get("DIVIDEND_DATA_DIR") or "data")
    if not os.path.isabs(value):
        value = os.path.join(BASE_DIR, value)
    return os.path.abspath(value)


_lock = threading.RLock()
_cache: dict | None = None


def benchmark_path() -> str:
    return os.path.join(_data_dir(), "sector_pe_benchmarks.json")


def _load_file() -> dict:
    global _cache
    with _lock:
        if _cache is not None:
            return _cache
        try:
            with open(benchmark_path(), encoding="utf-8") as handle:
                data = json.load(handle)
        except FileNotFoundError:
            data = {}
        except json.JSONDecodeError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        _cache = data
        return data


def reset_cache():
    """Drop cached JSON (tests)."""
    global _cache
    with _lock:
        _cache = None


def file_info() -> dict:
    data = _load_file()
    return {
        "path": benchmark_path(),
        "updatedAt": data.get("updatedAt"),
        "sourceNote": data.get("sourceNote"),
        "sectorCount": len(data.get("sectors") or {}),
    }


def _resolve_sector_key(sector: str | None, industry: str | None = None) -> str | None:
    text = str(sector or "").strip()
    if not text:
        text = str(industry or "").strip()
    if not text:
        return None
    data = _load_file()
    aliases = data.get("aliases") or {}
    sectors = data.get("sectors") or {}
    for candidate in (text, aliases.get(text), aliases.get(text.title())):
        if not candidate:
            continue
        if candidate in sectors:
            return candidate
        lowered = {str(k).lower(): k for k in sectors}
        key = lowered.get(str(candidate).lower())
        if key:
            return key
    return None


def benchmark_for(sector: str | None, industry: str | None = None) -> dict | None:
    """Return benchmark row {pe, index, sectorKey, fileUpdatedAt} or None."""
    data = _load_file()
    sectors = data.get("sectors") or {}
    key = _resolve_sector_key(sector, industry)
    if not key:
        return None
    row = sectors.get(key)
    if not isinstance(row, dict):
        return None
    try:
        pe = float(row.get("pe"))
    except (TypeError, ValueError):
        return None
    if pe <= 0:
        return None
    return {
        "pe": round(pe, 2),
        "index": str(row.get("index") or key)[:120],
        "sectorKey": key,
        "fileUpdatedAt": str(data.get("updatedAt") or "")[:40] or None,
    }


def attach_benchmark(holding: dict) -> dict:
    """Stamp sector benchmark fields from the manual JSON file."""
    bench = benchmark_for(holding.get("sector"), holding.get("industry"))
    if bench:
        holding["sectorPe"] = bench["pe"]
        holding["sectorBenchmarkIndex"] = bench["index"]
        holding["sectorBenchmarkAsOf"] = bench["fileUpdatedAt"]
    else:
        holding["sectorPe"] = None
        holding["sectorBenchmarkIndex"] = None
        holding["sectorBenchmarkAsOf"] = None
    return holding


def classify_pe_vs_sector(stock_pe, sector_pe) -> str | None:
    """Descriptive label only; not investment advice."""
    try:
        stock = float(stock_pe)
        sector = float(sector_pe)
    except (TypeError, ValueError):
        return None
    if stock <= 0 or sector <= 0:
        return None
    ratio = stock / sector
    if ratio <= 0.90:
        return "below_sector"
    if ratio >= 1.10:
        return "above_sector"
    return "near_sector"