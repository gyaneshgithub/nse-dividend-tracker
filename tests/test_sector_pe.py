"""Tests for manually maintained sector P/E benchmarks."""

from __future__ import annotations

import json

import sector_pe


def test_benchmark_lookup_matches_sector(tmp_path, monkeypatch):
    bench_path = tmp_path / "sector_pe_benchmarks.json"
    bench_path.write_text(
        json.dumps(
            {
                "updatedAt": "2026-01-01",
                "sectors": {"Energy": {"pe": 13.5, "index": "Nifty Energy"}},
                "aliases": {"Information Technology": "Technology", "Technology": "Technology"},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("DIVIDEND_DATA_DIR", str(tmp_path))
    sector_pe.reset_cache()

    row = sector_pe.benchmark_for("Energy")
    assert row["pe"] == 13.5
    assert row["fileUpdatedAt"] == "2026-01-01"

    attached = sector_pe.attach_benchmark({"ticker": "X", "sector": "Energy", "pe": 20.0})
    assert attached["sectorPe"] == 13.5
    assert sector_pe.classify_pe_vs_sector(12.5, 13.5) == "near_sector"
    assert sector_pe.classify_pe_vs_sector(10.0, 13.5) == "below_sector"
    assert sector_pe.classify_pe_vs_sector(20.0, 13.5) == "above_sector"