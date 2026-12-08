"""Update rules: validate and match farmer rows, then write the product cells."""

from .config import PRICE_JUMP_LIMIT, PRODUCT_COLUMNS, TOLERANCE
from .decisions import SKIP
from .io_excel import FarmerRow, ProductBook
from .matcher import Match, Product, match_product
from .models import APPLIED, Decision, Outcome
from .normalize import parse_number, parse_size, tidy


def invalid_reason(row: FarmerRow) -> str | None:
    """Name the first missing or impossible value, if any."""
    if not row.name:
        return "missing_name"
    for name in ("sale_price", "mrp", "delivered", "pack_size"):
        number = parse_number(getattr(row, name))
        if number is None or (number == 0 and name != "delivered"):
            return f"invalid_{name}"
    return None


def row_warnings(row: FarmerRow) -> list[str]:
    """Note inconsistencies in a valid row that do not block the update."""
    warnings = []
    delivered = parse_number(row.delivered)
    ordered = parse_number(row.ordered)
    cached = parse_number(row.count_of_pack)
    packs = delivered / parse_number(row.pack_size)
    if ordered is not None and delivered > ordered:
        warnings.append(f"delivered {tidy(delivered)} exceeds ordered {tidy(ordered)}")
    if cached is not None and abs(cached - packs) > TOLERANCE:
        warnings.append(f"Count of Pack says {tidy(cached)}, computed {tidy(packs)}")
    return warnings


def comparable_sizes(row: FarmerRow, target: Product) -> tuple[float, float] | None:
    """Return the farmer and product amounts when both sizes are known and of one kind."""
    pack = parse_size(row.pack_size, row.unit)
    if pack is None or target.size is None or pack[0] != target.size[0]:
        return None
    return pack[1], target.size[1]


def pack_and_product(row: FarmerRow, target: Product) -> str:
    """Name both sizes for a message about a manual mapping."""
    pack = tidy(parse_number(row.pack_size))
    return f"farmer pack {pack} {row.unit}, product {target.size_text}"


def require_units_per_pack(outcome: Outcome) -> None:
    """Hold a mapping onto another size until units_per_pack says how packs convert."""
    row, target = outcome.farmer, outcome.match.target
    sizes = comparable_sizes(row, target)
    if sizes is None or abs(sizes[0] - sizes[1]) <= TOLERANCE:
        return
    outcome.warnings.append(
        f"{pack_and_product(row, target)}: set units_per_pack={tidy(sizes[0] / sizes[1])}"
    )
    outcome.match = Match("REVIEW", "units_per_pack_needed", candidates=[target])


def apply_rules(outcome: Outcome, stock_mode: str) -> None:
    """Work out the stock to add, or send a matched row to review."""
    row, target = outcome.farmer, outcome.match.target
    delivered = parse_number(row.delivered)
    reason = None
    add = delivered
    if stock_mode == "packs" or outcome.units_per_pack != 1:
        add = delivered / parse_number(row.pack_size) * outcome.units_per_pack
        if abs(add - round(add)) > TOLERANCE:
            reason = "fractional_packs"
        add = round(add)
    if parse_number(row.sale_price) > parse_number(row.mrp):
        reason = "price_gt_mrp"
    elif parse_number(target.stock) is None:
        reason = "bad_product_stock"
    if reason:
        outcome.match = Match("REVIEW", reason, candidates=[target])
    else:
        outcome.stock_add = add


def evaluate(
    row: FarmerRow,
    products: list[Product],
    by_code: dict[str, list[Product]],
    decision: Decision | None,
    stock_mode: str,
) -> Outcome:
    """Decide what to do with one farmer row, honouring any human decision."""
    match = match_product(row.name, parse_size(row.pack_size, row.unit), products)
    if decision and decision.choice == SKIP:
        skipped = Match("SKIPPED", "skipped_by_decision", candidates=match.candidates)
        return Outcome(row, skipped)
    problem = invalid_reason(row)
    if problem:
        return Outcome(row, Match("INVALID", problem, candidates=match.candidates))
    if decision:
        target = by_code[decision.choice][0]
        match = Match("MANUAL", "decision", target=target, candidates=[target])
    units_per_pack = decision.units_per_pack if decision else 1
    outcome = Outcome(row, match, units_per_pack, warnings=row_warnings(row))
    if match.status == "MANUAL" and units_per_pack == 1:
        require_units_per_pack(outcome)
    if outcome.match.status in APPLIED:
        apply_rules(outcome, stock_mode)
    return outcome


def block_duplicate_targets(outcomes: list[Outcome]) -> None:
    """Apply nothing when several farmer rows point at the same product row."""
    by_target: dict[int, list[Outcome]] = {}
    for outcome in outcomes:
        if outcome.match.status in APPLIED:
            by_target.setdefault(outcome.match.target.row, []).append(outcome)
    for group in by_target.values():
        if len(group) < 2:
            continue
        for outcome in group:
            others = ", ".join(str(o.farmer.row) for o in group if o is not outcome)
            outcome.warnings.append(f"same product as farmer row(s) {others}")
            outcome.match = Match("REVIEW", "duplicate_target", candidates=[outcome.match.target])


def change_warnings(
    outcome: Outcome, old: dict[str, object], new: dict[str, float], stock_mode: str
) -> list[str]:
    """Note values that are written but deserve a second look."""
    warnings = []
    row, target, add = outcome.farmer, outcome.match.target, outcome.stock_add
    delivered = parse_number(row.delivered)
    packs = delivered / parse_number(row.pack_size)
    if not outcome.apply_prices:
        factor = tidy(outcome.units_per_pack)
        unlike = abs(add - delivered) > TOLERANCE
        instead = f" (not Delivered Qnty {tidy(delivered)})" if unlike else ""
        warnings.append(
            f"units_per_pack={factor}: stock +{tidy(add)} = {tidy(round(packs, 2))} packs x "
            f"{factor}{instead}; price and MRP kept"
        )
    elif stock_mode == "delivered" and abs(add - packs) > TOLERANCE:
        warnings.append(
            f"stock +{tidy(add)} is Delivered Qnty; Delivered / Pack Size is "
            f"{tidy(round(packs, 2))} packs (--stock-mode packs)"
        )
    if abs(add - round(add)) > TOLERANCE:
        warnings.append(f"stock +{tidy(add)} is not a whole number")
    if outcome.match.status == "MANUAL" and outcome.apply_prices:
        if comparable_sizes(row, target) is None:
            warnings.append(f"{pack_and_product(row, target)}: price and MRP written as given")
    for name in ("price", "mrp"):
        before = parse_number(old.get(name))
        if before and abs(new[name] - before) > before * PRICE_JUMP_LIMIT:
            warnings.append(
                f"{PRODUCT_COLUMNS[name][0]} {tidy(before)} -> {tidy(new[name])} "
                f"({new[name] / before - 1:+.0%})"
            )
    return warnings


def update_cells(book: ProductBook, outcomes: list[Outcome], stock_mode: str) -> list[dict]:
    """Write price, MRP and stock for applied rows and return the change log."""
    log: list[dict] = []
    for outcome in outcomes:
        if outcome.match.status not in APPLIED:
            continue
        row, target = outcome.farmer, outcome.match.target
        new_values = {}
        if outcome.apply_prices:
            new_values["price"] = parse_number(row.sale_price)
            new_values["mrp"] = parse_number(row.mrp)
        new_values["stock"] = parse_number(target.stock) + outcome.stock_add
        cells = {name: book.sheet.cell(target.row, book.columns[name]) for name in new_values}
        old_values = {name: cell.value for name, cell in cells.items()}
        outcome.warnings += change_warnings(outcome, old_values, new_values, stock_mode)
        for name, number in new_values.items():
            old, new = old_values[name], tidy(number)
            cells[name].value = new
            log.append({
                "product_row": target.row,
                "item_code": target.item_code,
                "product_name": target.name,
                "size": target.size_text,
                "field": PRODUCT_COLUMNS[name][0],
                "old": old,
                "new": new,
                "changed": "no" if old == new else "yes",
                "farmer_row": row.row,
                "farmer_name": row.name,
                "source": outcome.match.status.lower(),
                "stock_mode": stock_mode,
                "warning": "; ".join(outcome.warnings),
            })
    return log
