"""Human decisions file: line keys, reading, validation and new blank lines."""

import csv
from pathlib import Path

from .io_excel import UpdaterError, unquote_formula
from .matcher import Product
from .models import Decision, Outcome
from .normalize import clean_text, parse_number, tidy

SKIP = "SKIP"
DECISION_FIELDS = ["farmer_name", "unit", "pack_size", "decision", "units_per_pack", "note"]


def decision_key(name: object, unit: object, pack_size: object) -> tuple[str, str, str]:
    """Identify a farmer line independently of its row number."""
    number = parse_number(pack_size)
    pack = clean_text(pack_size) if number is None else str(tidy(number))
    return (
        " ".join(clean_text(name).split()).casefold(),
        clean_text(unit).casefold(),
        pack,
    )


def read_decisions(path: Path) -> tuple[list[str], list[dict]]:
    """Read the decisions file, or return an empty one when it does not exist yet."""
    if not path.exists():
        return DECISION_FIELDS, []
    try:
        with open(path, newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            fields = list(reader.fieldnames or [])
            rows = [{key: unquote_formula(value) for key, value in row.items()} for row in reader]
    except UnicodeDecodeError as error:
        raise UpdaterError(f"{path} is not UTF-8. Save it as 'CSV UTF-8'.") from error
    except (OSError, csv.Error) as error:
        raise UpdaterError(f"Cannot read {path}: {error}") from error
    missing = [name for name in DECISION_FIELDS if name not in fields]
    if missing:
        raise UpdaterError(f"{path}: missing column(s): {', '.join(missing)}")
    return fields, rows


def parse_decisions(
    rows: list[dict], by_code: dict[str, list[Product]], path: Path
) -> dict[tuple[str, str, str], Decision]:
    """Validate the filled-in decision lines and index them by farmer line."""
    decisions: dict[tuple[str, str, str], Decision] = {}
    for line, row in enumerate(rows, start=2):
        choice = clean_text(row["decision"])
        if not choice:
            continue
        where = f"{path} line {line}"
        if choice.upper() == SKIP:
            choice = SKIP
        elif len(by_code.get(choice, [])) != 1:
            found = len(by_code.get(choice, []))
            raise UpdaterError(
                f"{where}: item_code '{choice}' is on {found} product rows; it must be on exactly 1."
            )
        factor_text = clean_text(row["units_per_pack"])
        factor = parse_number(factor_text) if factor_text else 1
        if not factor:
            raise UpdaterError(f"{where}: units_per_pack must be a positive number.")
        key = decision_key(row["farmer_name"], row["unit"], row["pack_size"])
        decision = Decision(choice, factor)
        if decisions.setdefault(key, decision) != decision:
            raise UpdaterError(f"{where}: conflicts with an earlier line for the same product.")
    return decisions


def new_decision_rows(outcomes: list[Outcome], existing: list[dict]) -> list[dict]:
    """Blank decision lines for pending rows that are not in the file yet."""
    known = {decision_key(r["farmer_name"], r["unit"], r["pack_size"]) for r in existing}
    added = []
    for outcome in outcomes:
        row = outcome.farmer
        key = decision_key(row.name, row.unit, row.pack_size)
        if outcome.match.status in ("REVIEW", "INVALID", "UNMATCHED") and key not in known:
            known.add(key)
            added.append(dict.fromkeys(DECISION_FIELDS, "") | {
                "farmer_name": row.name, "unit": row.unit, "pack_size": row.pack_size
            })
    return added
