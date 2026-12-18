"""Health and storage status."""

from __future__ import annotations

import db
import sector_pe
from flask import Blueprint, jsonify

from .common import storage_error, storage_info

bp = Blueprint("system", __name__)


@bp.get("/api/health")
def api_health():
    return jsonify({"ok": True, "storage": storage_info()})


@bp.get("/api/storage")
def api_storage():
    try:
        return jsonify(db.storage_info())
    except Exception as exc:
        return storage_error(exc)


@bp.get("/api/sector-benchmarks")
def api_sector_benchmarks():
    """Read-only view of the manually maintained sector P/E JSON file."""
    return jsonify(
        {
            "ok": True,
            "benchmarks": sector_pe.file_info(),
        }
    )
