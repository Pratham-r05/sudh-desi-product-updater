"""Editable settings: column names, word lists, synonyms, units and thresholds."""

import re
from pathlib import Path

FARMER_COLUMNS = {
    "name": ("Product name", "Item"),
    "unit": ("Unit",),
    "delivered": ("Delivered Qnty", "Delivered Quantity", "Delivered Qty"),
    "pack_size": ("Pack Size",),
    "sale_price": ("Sale Price", "Selling Price"),
    "mrp": ("MRP", "M.R.P", "M.R.P."),
    "ordered": ("Ordered Quantity", "Ordered Qnty", "Ordered Qty"),
    "count_of_pack": ("Count of Pack",),
}
FARMER_OPTIONAL = ("ordered", "count_of_pack")

PRODUCT_COLUMNS = {
    "name": ("parent_product_name",),
    "label": ("child_product_name",),
    "item_code": ("item_code",),
    "price": ("price",),
    "mrp": ("mrp_price",),
    "stock": ("stock",),
    "quantity": ("quantity",),
    "unit": ("unit",),
    "category": ("Category",),
}
PRODUCT_OPTIONAL = ("label", "category")
HEADER_SEARCH_ROWS = 10

# Dropped from names before matching.
NOISE_WORDS = frozenset(
    "natural organic fresh desi sudh from for the and of with approx day after delivery "
    "discounted weekly premium pc pcs piece kg gm g ltr ml bundle bunch bunches punnet".split()
)
# Kept, but never enough to match on their own.
GENERIC_WORDS = frozenset("leaf leaves green greens fruit fruits vegetable veg".split())

# A product naming one of these is a different thing (seed, powder, pickle...) unless the
# farmer name says it too. Written as tokenize() returns them.
FORM_WORDS = frozenset(
    "seed powder pickle oil atta flour juice candy leaves stem flower dry dried paste papad "
    "podi sprout".split()
)


def _load_synonyms(path: Path) -> tuple[tuple[str, ...], ...]:
    """Read one synonym group per line, names split by "|" or "=", "#" starting a comment."""
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    groups = (re.split(r"[|=]", line.partition("#")[0]) for line in lines)
    cleaned = (tuple(name.strip() for name in group if name.strip()) for group in groups)
    return tuple(group for group in cleaned if len(group) > 1)


# Edit synonyms.txt to change these. A wrong entry can cause a wrong update.
SYNONYMS = _load_synonyms(Path(__file__).parent / "synonyms.txt")

# unit -> (kind, factor to the base unit of that kind)
UNITS = {
    **dict.fromkeys(("kg", "kgs"), ("weight", 1000)),
    **dict.fromkeys(("g", "gm", "gms", "gram", "grams"), ("weight", 1)),
    **dict.fromkeys(("l", "ltr", "litre"), ("volume", 1000)),
    "ml": ("volume", 1),
    **dict.fromkeys(("pc", "pcs", "piece", "pieces"), ("piece", 1)),
    **dict.fromkeys(("bundle", "bundles", "bunch", "bunches"), ("bundle", 1)),
    **dict.fromkeys(("punnet", "punnets"), ("punnet", 1)),
}

SPELLING_RATIO = 0.85
SPELLING_MIN_LENGTH = 4
NEAR_MISS_COVERAGE = 0.5
MAX_NEAR_MISSES = 3
PRICE_JUMP_LIMIT = 0.5  # warn when price or MRP moves by more than this share of the old value
TOLERANCE = 1e-9
