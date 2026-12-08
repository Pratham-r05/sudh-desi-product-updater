"""Rerun guard: file and sheet hashes and the ledger of applied farmer files."""

import hashlib
import json
from pathlib import Path

from .io_excel import ProductBook, UpdaterError
from .models import Options
from .normalize import tidy

LEDGER_NAME = "applied_ledger.json"


def file_hash(path: Path) -> str:
    """SHA-256 of a file's bytes."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as error:
        raise UpdaterError(f"Cannot read {path}: {error.strerror or error}") from error


def sheet_hash(book: ProductBook) -> str:
    """SHA-256 of the product sheet's values, which re-saving the file does not change."""
    rows = []
    for cells in book.sheet.iter_rows(values_only=True):
        row = [tidy(v) if isinstance(v, float) else None if v == "" else v for v in cells]
        while row and row[-1] is None:
            row.pop()
        rows.append(row)
    while rows and not rows[-1]:
        rows.pop()
    return hashlib.sha256(json.dumps(rows, default=str).encode()).hexdigest()


def read_ledger(path: Path) -> list[dict]:
    """Read the record of earlier runs; a damaged record is never ignored."""
    if not path.exists():
        return []
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))
        if not all({"product_out_sha256", "applied_farmers"} <= entry.keys() for entry in entries):
            raise ValueError("entry is missing fields")
    except (OSError, ValueError, TypeError, AttributeError) as error:
        raise UpdaterError(f"Cannot read the run ledger {path}: {error}") from error
    return entries


def applied_chain(
    options: Options, product_hash: str, values_hash: str, farmer_hash: str
) -> list[str]:
    """Return the farmer files already in this product file, refusing a repeat."""
    folders = (options.out_dir, options.product.parent)
    chain = list(dict.fromkeys(
        applied
        for folder in folders
        for entry in read_ledger(folder / LEDGER_NAME)
        if entry["product_out_sha256"] == product_hash
        or entry.get("values_out_sha256") == values_hash
        for applied in entry["applied_farmers"]
    ))
    if farmer_hash in chain and not options.force:
        raise UpdaterError(
            "This farmer extract is already applied to this product file. "
            "Use the original product file, or --force to add it again."
        )
    return chain
