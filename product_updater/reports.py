"""Report columns, report rows and the CSV and JSON file writers."""

import json
from collections.abc import Callable
from pathlib import Path

from .io_excel import FarmerRow, write_csv
from .models import Outcome

FARMER_FIELDS = [
    "farmer_row", "farmer_name", "unit", "pack_size", "delivered", "sale_price", "mrp"
]
CHANGE_FIELDS = [
    "product_row", "item_code", "product_name", "size", "field", "old", "new", "changed",
    "farmer_row", "farmer_name", "source", "stock_mode", "warning",
]


def _farmer_fields(row: FarmerRow) -> dict:
    """Report columns copied from the farmer row."""
    return {
        "farmer_row": row.row,
        "farmer_name": row.name,
        "unit": row.unit,
        "pack_size": row.pack_size,
        "delivered": row.delivered,
        "sale_price": row.sale_price,
        "mrp": row.mrp,
    }


def unmatched_report(outcomes: list[Outcome]) -> list[dict]:
    """List farmer rows that have no product."""
    return [
        _farmer_fields(o.farmer) | {"near_misses": " ; ".join(o.match.near_misses)}
        for o in outcomes
        if o.match.status == "UNMATCHED"
    ]


def review_report(outcomes: list[Outcome]) -> list[dict]:
    """List rows that were not applied and need, or had, a human decision."""
    report = []
    for outcome in outcomes:
        if outcome.match.status not in ("REVIEW", "INVALID", "SKIPPED"):
            continue
        explained = outcome.match.reason in ("duplicate_target", "units_per_pack_needed")
        context = outcome.warnings if explained else []
        candidates = context + [p.describe() for p in outcome.match.candidates]
        report.append(_farmer_fields(outcome.farmer) | {
            "reason": outcome.match.reason,
            "candidates": " ; ".join(candidates),
        })
    return report


def _write_json(data: object) -> Callable[[Path], object]:
    """Build a writer for a JSON file."""
    return lambda path: path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _write_table(fields: list[str], rows: list[dict]) -> Callable[[Path], None]:
    """Build a writer for a CSV file."""
    return lambda path: write_csv(path, fields, rows)
