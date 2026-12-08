"""Interactive review: answer the open items in decisions.csv one by one, then apply them."""

import csv
import os
from pathlib import Path
from typing import Callable

from .io_excel import unquote_formula, write_csv
from .normalize import parse_size, tidy
from .updater import SKIP, decision_key, read_decisions

SIZE_REASONS = ("size_mismatch", "units_per_pack_needed")


def _read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8-sig") as handle:
        return [{k: unquote_formula(v) for k, v in row.items()} for row in csv.DictReader(handle)]


def _options(row: dict) -> list[tuple[str, str]]:
    """Return (item_code, description) for each candidate or near miss listed in a report row."""
    text = row.get("candidates") or row.get("near_misses") or ""
    options = []
    for part in text.split(" ; "):
        part = part.strip()
        if part:
            options.append((part.split(" | ")[0].strip(), part))
    return options


def suggested_units(row: dict, description: str) -> float | None:
    """Farmer pack size / product size, when both are comparable sizes."""
    fields = description.split(" | ")
    words = fields[2].split() if len(fields) > 2 else []
    product = parse_size(words[0], words[1]) if len(words) > 1 else None
    farmer = parse_size(row.get("pack_size"), row.get("unit"))
    if not product or not farmer or product[0] != farmer[0] or product[1] == farmer[1]:
        return None
    return tidy(round(farmer[1] / product[1], 6))


def _ask_choice(ask: Callable[[str], str], options: list[tuple[str, str]], codes: set[str]) -> tuple[str, str] | None:
    """Return (decision, description), or None to leave the item open."""
    while True:
        answer = ask("Number, item code, s = skip, Enter = leave open: ").strip()
        if not answer:
            return None
        if answer.lower() == "s":
            return SKIP, ""
        if answer.isdigit() and 1 <= int(answer) <= len(options):
            if "," not in options[int(answer) - 1][0]:
                return options[int(answer) - 1]
            print("  That line has several item codes: type the one you mean.")
            continue
        if answer in codes:
            return answer, next((d for c, d in options if c == answer), "")
        print(f"  '{answer}' is not a listed number or a known item code.")


def _ask_units(ask: Callable[[str], str], suggestion: float | None) -> str:
    hint = f" (suggested {suggestion})" if suggestion is not None else ""
    while True:
        answer = ask(f"Sizes differ. units_per_pack{hint}, Enter = {suggestion or 1}: ").strip()
        if not answer:
            return "" if suggestion is None else str(suggestion)
        try:
            if float(answer) > 0:
                return answer
        except ValueError:
            pass
        print("  Enter a positive number.")


def save_decisions(path: Path, fields: list[str], rows: list[dict]) -> None:
    """Write via a temporary file so an interruption never leaves a half-written file."""
    temporary = path.with_name(path.name + ".tmp")
    write_csv(temporary, fields, rows)
    os.replace(temporary, path)


def review(out_dir: Path, decisions_path: Path, codes: set[str], ask: Callable[[str], str] | None = None) -> int:
    """Ask about every undecided row; save answers. Return how many rows got a decision."""
    ask = ask or input
    fields, decisions = read_decisions(decisions_path)
    reports = {}
    for name in ("review_needed.csv", "unmatched_products.csv"):
        for row in _read(out_dir / name):
            reports.setdefault(decision_key(row["farmer_name"], row["unit"], row["pack_size"]), row)
    open_rows = [row for row in decisions if not (row.get("decision") or "").strip()]
    answered = 0
    try:
        for number, decision in enumerate(open_rows, 1):
            key = decision_key(decision["farmer_name"], decision["unit"], decision["pack_size"])
            report = reports.get(key, {})
            print(f"\n[{number}/{len(open_rows)}] {decision['farmer_name']} ({decision['pack_size']} "
                  f"{decision['unit']}): {report.get('reason') or 'no matching product'}")
            options = _options(report)
            if options and not report.get("candidates"):
                print("  Near misses (shown for information, not suggested):")
            for index, (_, description) in enumerate(options, 1):
                print(f"  {index}. {description}")
            choice = _ask_choice(ask, options, codes)
            if choice is None:
                continue
            decision["decision"], description = choice
            decision["units_per_pack"] = ""
            if choice[0] != SKIP and report.get("reason") in SIZE_REASONS:
                decision["units_per_pack"] = _ask_units(ask, suggested_units(report, description))
            answered += 1
    except (EOFError, KeyboardInterrupt):
        print("\nStopped; answers given so far are saved.")
        save_decisions(decisions_path, fields, decisions)
        raise
    save_decisions(decisions_path, fields, decisions)
    return answered
