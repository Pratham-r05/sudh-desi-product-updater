"""Run orchestration: output paths, the run itself and re-exports of its parts."""

from collections import Counter
from collections.abc import Callable  # noqa: F401
from dataclasses import dataclass, field  # noqa: F401
from datetime import datetime, timezone
from pathlib import Path

# Some names below are unused here; they are re-exported for importers of this module.
from .config import PRICE_JUMP_LIMIT, PRODUCT_COLUMNS, TOLERANCE  # noqa: F401
from .decisions import (  # noqa: F401
    DECISION_FIELDS,
    SKIP,
    decision_key,
    new_decision_rows,
    parse_decisions,
    read_decisions,
)
from .io_excel import (  # noqa: F401
    FarmerRow,
    ProductBook,
    StagedFiles,
    UpdaterError,
    read_farmer,
    read_products,
    unquote_formula,
    write_csv,
)
from .ledger import LEDGER_NAME, applied_chain, file_hash, read_ledger, sheet_hash
from .matcher import Match, Product, match_product  # noqa: F401
from .models import APPLIED, STATUSES, Decision, Options, Outcome, Summary  # noqa: F401
from .normalize import clean_text, parse_number, parse_size, tidy  # noqa: F401
from .reports import (  # noqa: F401
    CHANGE_FIELDS,
    FARMER_FIELDS,
    _farmer_fields,
    _write_json,
    _write_table,
    review_report,
    unmatched_report,
)
from .rules import (  # noqa: F401
    apply_rules,
    block_duplicate_targets,
    change_warnings,
    comparable_sizes,
    evaluate,
    invalid_reason,
    pack_and_product,
    require_units_per_pack,
    row_warnings,
    update_cells,
)


def output_paths(options: Options) -> dict[str, Path]:
    """Name every file the run writes."""
    stem = options.product.stem.removesuffix(" (updated)")
    out = options.out_dir
    return {
        "workbook": out / f"{stem} (updated).xlsx",
        "changes": out / "change_log.csv",
        "unmatched": out / "unmatched_products.csv",
        "review": out / "review_needed.csv",
        "decisions": options.decisions or out / "decisions.csv",
        "run_log": out / "run_log.json",
        "ledger": out / LEDGER_NAME,
    }


def check_paths(options: Options, paths: dict[str, Path]) -> None:
    """Refuse to write over an input or into an input's folder."""
    inputs = [options.product.resolve(), options.farmer.resolve()]
    for target in paths.values():
        if any(target.exists() and target.samefile(source) for source in inputs):
            raise UpdaterError(f"Output {target} would overwrite an input. Choose another --out-dir.")
    if any(options.out_dir.exists() and options.out_dir.samefile(s.parent) for s in inputs):
        raise UpdaterError("--out-dir must not be a folder that holds an input file.")
    if options.decisions and not options.decisions.exists():
        raise UpdaterError(f"Decisions file not found: {options.decisions}")


def run(options: Options) -> Summary:
    """Read both files, apply the rules and write all outputs."""
    paths = output_paths(options)
    for source in (options.product, options.farmer):
        if not source.is_file():
            raise UpdaterError(f"File not found: {source}")
    check_paths(options, paths)
    product_hash, farmer_hash = file_hash(options.product), file_hash(options.farmer)
    book = read_products(options.product)
    values_in = sheet_hash(book)
    chain = applied_chain(options, product_hash, values_in, farmer_hash)
    farmer_rows, empty_rows = read_farmer(options.farmer)

    by_code: dict[str, list[Product]] = {}
    for product in book.products:
        by_code.setdefault(product.item_code, []).append(product)
    decision_fields, decision_rows = read_decisions(paths["decisions"])
    decisions = parse_decisions(decision_rows, by_code, paths["decisions"])

    keys = [decision_key(r.name, r.unit, r.pack_size) for r in farmer_rows]
    outcomes = [
        evaluate(row, book.products, by_code, decisions.get(key), options.stock_mode)
        for row, key in zip(farmer_rows, keys)
    ]
    block_duplicate_targets(outcomes)
    changes = update_cells(book, outcomes, options.stock_mode)
    values_out = sheet_hash(book)

    warnings = [f"farmer row {o.farmer.row}: {w}" for o in outcomes for w in o.warnings]
    warnings += [
        f"decision for '{name}' ({unit}, {pack}) matches no farmer row"
        for name, unit, pack in decisions.keys() - set(keys)
    ]
    warnings += book.warnings
    warnings.sort()
    tally = Counter(o.match.status for o in outcomes)
    counts = {status: tally[status] for status in STATUSES}
    run_log = {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "product": {"path": str(options.product), "sha256": product_hash},
        "farmer": {"path": str(options.farmer), "sha256": farmer_hash},
        "stock_mode": options.stock_mode,
        "farmer_rows": len(farmer_rows),
        "empty_rows_skipped": empty_rows,
        "counts": counts,
        "warnings": warnings,
    }

    try:
        options.out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise UpdaterError(f"Cannot create {options.out_dir}: {error.strerror}") from error
    with StagedFiles() as files:
        workbook = files.stage(paths["workbook"], book.workbook.save)
        files.stage(paths["changes"], _write_table(CHANGE_FIELDS, changes))
        files.stage(paths["unmatched"], _write_table(
            FARMER_FIELDS + ["near_misses"], unmatched_report(outcomes)))
        files.stage(paths["review"], _write_table(
            FARMER_FIELDS + ["reason", "candidates"], review_report(outcomes)))
        added = new_decision_rows(outcomes, decision_rows)
        if added or not paths["decisions"].exists():
            files.stage(paths["decisions"], _write_table(decision_fields, decision_rows + added))
        files.stage(paths["run_log"], _write_json(run_log))
        entry = {
            "farmer_sha256": farmer_hash,
            "product_in_sha256": product_hash,
            "product_out_sha256": file_hash(workbook),
            "applied_farmers": list(dict.fromkeys(chain + [farmer_hash])),
        }
        if values_out != values_in:
            entry["values_out_sha256"] = values_out
        earlier = [e for e in read_ledger(paths["ledger"]) if e != entry]
        files.stage(paths["ledger"], _write_json(earlier + [entry]))
        files.commit()
    return Summary(counts, empty_rows, warnings, paths["workbook"])
