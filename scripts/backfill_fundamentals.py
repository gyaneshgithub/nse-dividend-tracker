#!/usr/bin/env python3
"""Backfill trailing P/E and sector for holdings that were refreshed without fundamentals."""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import db  # noqa: E402
import market  # noqa: E402
import sector_pe  # noqa: E402


def main() -> int:
    db.init_storage()
    holdings = db.load_holdings()
    missing = [h for h in holdings if not h.get("pe")]
    if not missing:
        print("All holdings already have trailing P/E.")
        return 0
    print(f"Backfilling fundamentals for {len(missing)} / {len(holdings)} holdings…")
    ok = 0
    for index, holding in enumerate(missing, start=1):
        ticker = holding["ticker"]
        try:
            snap = market.get_dividends(ticker)
        except Exception as exc:
            print(f"  [{index}/{len(missing)}] {ticker}: skip ({exc})")
            continue
        for key in (
            "pe",
            "forwardPe",
            "eps",
            "sector",
            "industry",
            "price",
            "week52High",
            "week52Low",
        ):
            if snap.get(key) is not None:
                holding[key] = snap[key]
        holding = sector_pe.attach_benchmark(holding)
        db.save_holding(holding)
        ok += 1
        print(
            f"  [{index}/{len(missing)}] {ticker}: P/E {holding.get('pe')} "
            f"sector {holding.get('sector') or '—'}"
        )
        time.sleep(0.15)
    print(f"Done. Updated {ok} holdings.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())