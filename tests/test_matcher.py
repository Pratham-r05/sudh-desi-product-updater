"""The decision table, on small in-memory product lists."""

from pathlib import Path

import pytest

from product_updater.io_excel import read_products
from product_updater.matcher import Product, has_extra_words, match_product
from product_updater.normalize import parse_size, tokenize


def product(row: int, name: str, quantity: float, unit: str) -> Product:
    """Build a product row."""
    return Product(row, str(row), name, "", f"{quantity} {unit}",
                   parse_size(quantity, unit), 10, 12, 0, "Veg")


PRODUCTS = [
    product(89, "Palak / Spinach - Natural", 1, "Bundle"),
    product(94, "Banana Flower", 1, "Piece"),
    product(515, "Red Capsicum - Natural", 250, "gm"),
    product(517, "Yellow Capsicum - Natural", 250, "gm"),
    product(518, "Yellow Capsicum - Natural", 500, "gm"),
    product(522, "Papaya", 1, "Piece"),
    product(759, "Baby Spinach (Tue-Fri)", 1, "Bundle"),
    product(789, "Malbar Spinach - Natural", 1, "Bundle"),
    product(900, "Coriander Leaves", 1, "Bundle"),
    product(901, "Okra", 500, "gm"),
    product(902, "Okra", 0.5, "kg"),
]


@pytest.mark.parametrize(
    ("name", "pack", "unit", "status", "reason", "target"),
    [
        ("Capsicum Yellow", 0.25, "kg", "AUTO", "exact", 517),
        ("Yelow Capsicum", 0.25, "kg", "REVIEW", "fuzzy_only", None),
        ("Shimla Mirch Yellow", 0.25, "kg", "AUTO", "exact", 517),
        ("Palak", 1, "Bundle", "AUTO", "exact", 89),
        ("Mint Leaves", 1, "Bundle", "UNMATCHED", "no_match", None),
        ("Spinach", 1, "Bundle", "REVIEW", "multiple_products", None),
        ("Yellow Capsicum", 1, "kg", "REVIEW", "size_mismatch", None),
        ("Papaya", 1, "kg", "REVIEW", "unit_mismatch", None),
        ("Okra", 0.5, "kg", "REVIEW", "duplicate_product_rows", None),
        ("", 1, "kg", "INVALID", "missing_name", None),
    ],
)
def test_decision_table(
    name: str, pack: float, unit: str, status: str, reason: str, target: int | None
) -> None:
    """Each rule gives its status and reason."""
    match = match_product(name, parse_size(pack, unit), PRODUCTS)
    assert (match.status, match.reason) == (status, reason)
    assert (match.target.row if match.target else None) == target


@pytest.mark.parametrize(
    ("name", "product_name", "status"),
    [
        ("Banana", "Banana Flower", "REVIEW"),
        ("Rose Apple", "Rose Apple/Panneer - Natural", "AUTO"),
        ("Raw Banana", "Raw Banana (For Curry) - Natural", "AUTO"),
        ("Palak", "Palak / Spinach - Natural", "AUTO"),
        ("Yellow Capsicum", "Yellow Capsicum - Natural", "AUTO"),
        ("Lauki", "Bottle Gourd", "AUTO"),
    ],
)
def test_extra_product_words(name: str, product_name: str, status: str) -> None:
    """A product with words the farmer did not say is never updated automatically."""
    match = match_product(name, ("piece", 1), [product(1, product_name, 1, "Piece")])
    assert match.status == status
    assert match.reason == ("exact" if status == "AUTO" else "extra_words")


@pytest.mark.parametrize(
    ("farmer", "product"),
    [("Banana", "Banana Leaf"), ("Green Chilli", "Chilli"), ("Chilli", "Green Chilli")],
)
def test_unexplained_generic_word_is_never_applied_automatically(farmer: str, product: str) -> None:
    """A generic word on only one side still marks a different product."""
    assert has_extra_words(tokenize(farmer), product)


CATALOGUE = Path(__file__).resolve().parents[1] / "input" / "Product Details XL.xls"


@pytest.fixture(scope="module")
def catalogue() -> list[Product]:
    """Every row of the supplied product sheet."""
    return read_products(CATALOGUE).products


@pytest.mark.parametrize(
    ("name", "pack", "unit", "codes"),
    [
        ("Yellow Capsicum Ooty", 0.25, "kg", {"22014", "22015"}),
        ("Ooty Yellow Capsicum", 0.25, "kg", {"22014", "22015"}),
        ("Palak Local", 1, "Bundle", {"22004"}),
        ("Papaya Ripe", 1, "kg", {"22016"}),
        ("Fresh Palak (Local)", 1, "Bundle", {"22004"}),
    ],
)
def test_extra_farmer_words_need_review(
    catalogue: list[Product], name: str, pack: float, unit: str, codes: set[str]
) -> None:
    """A product named in full inside a longer farmer name is offered, not applied."""
    match = match_product(name, parse_size(pack, unit), catalogue)
    assert (match.status, match.reason, match.target) == ("REVIEW", "extra_words", None)
    assert {p.item_code for p in match.candidates} == codes


@pytest.mark.parametrize(
    ("name", "pack", "unit"),
    [
        ("Roseapple", 0.5, "kg"),
        ("YellowCapsicum", 0.25, "kg"),
        ("Plaak", 1, "Bundle"),
        ("Yelow Capsicum", 0.25, "kg"),
    ],
)
def test_spelling_guesses_need_review(
    catalogue: list[Product], name: str, pack: float, unit: str
) -> None:
    """Joined words, swapped letters and close spellings are never applied automatically."""
    match = match_product(name, parse_size(pack, unit), catalogue)
    assert (match.status, match.reason, match.target) == ("REVIEW", "fuzzy_only", None)


@pytest.mark.parametrize(
    ("name", "pack", "unit"),
    [
        ("Beetroot Ooty", 0.5, "kg"),
        ("Lettuce Green", 1, "Bundle"),
        ("Mint Leaves", 1, "Bundle"),
        ("Cauliflower, 1 pc", 1, "Piece"),
    ],
)
def test_absent_products_stay_unmatched(
    catalogue: list[Product], name: str, pack: float, unit: str
) -> None:
    """Looser matching offers nothing for products the catalogue does not sell."""
    match = match_product(name, parse_size(pack, unit), catalogue)
    assert (match.status, match.reason) == ("UNMATCHED", "no_match")


@pytest.mark.parametrize(
    ("name", "unit", "status", "reason"),
    [
        ("Palak Bunch", "Bundle", "AUTO", "exact"),
        ("Palak Bunches", "bunches", "AUTO", "exact"),
        ("Palak", "Bunch", "AUTO", "exact"),
        ("Palak Bunch", "kg", "REVIEW", "unit_mismatch"),
    ],
)
def test_bunch_means_bundle(
    catalogue: list[Product], name: str, unit: str, status: str, reason: str
) -> None:
    """A bunch is a bundle, and any other unit still needs review."""
    match = match_product(name, parse_size(1, unit), catalogue)
    assert (match.status, match.reason) == (status, reason)
    assert {p.item_code for p in match.candidates} == {"22004"}


def test_kacha_kela_is_raw_banana(catalogue: list[Product]) -> None:
    """The Hindi wording reaches the raw banana row."""
    match = match_product("Kacha Kela", parse_size(1, "Piece"), catalogue)
    assert (match.status, match.target.item_code) == ("AUTO", "22020")


@pytest.mark.parametrize(
    ("farmer", "product_name"), [("Banana", "Banana Flower"), ("Green Chilli", "Chilli")]
)
def test_different_product_is_not_updated(farmer: str, product_name: str) -> None:
    """A word on only one side blocks the automatic update."""
    match = match_product(farmer, ("piece", 1), [product(1, product_name, 1, "Piece")])
    assert (match.status, match.target) == ("REVIEW", None)


def test_generic_alias_alone_is_not_offered() -> None:
    """Sharing only a generic word does not make a product a candidate."""
    match = match_product("Mint Leaves", ("bundle", 1), [product(1, "Leaves", 1, "Bundle")])
    assert match.status == "UNMATCHED"
