"""Hindi and Hinglish synonyms, plurals, and the traps that must never auto-apply."""

from pathlib import Path

import pytest

from product_updater.io_excel import read_products
from product_updater.matcher import Product, match_product
from product_updater.normalize import parse_size, tokenize

CATALOGUE = Path(__file__).resolve().parents[1] / "input" / "Product Details XL.xls"
SIZES = [(1, "kg"), (500, "gm"), (250, "gm"), (200, "gm"), (100, "gm"), (1, "Piece"),
         (1, "Bundle")]


@pytest.fixture(scope="module")
def catalogue():
    return read_products(CATALOGUE).products


def one(name):
    return Product(1, "1", name, "", "1 Piece", ("piece", 1), 10, 10, 1, "")


@pytest.mark.parametrize(
    "name, forbidden",
    [
        ("Shimla Mirch", ("chilli",)),
        ("Patta Gobhi", ("cauliflower",)),
        ("Shakarkand", ("potato",)),
        ("Aloo", ("sweet", "onion", "tomato")),
        ("Tamatar", ("pickle", "potato", "onion")),
        ("Pyaz", ("kanda", "potato", "tomato")),
        ("Methi", ("seed",)),
        ("Dhaniya", ("powder", "seed")),
        ("Coriander", ("powder", "seed")),
        ("Nimbu", ("pickle",)),
        ("Kela", ("flower", "stem", "raw")),
        ("Aam", ("papad", "pickle", "leaves")),
    ],
)
def test_trap_never_auto_applies(catalogue, name, forbidden):
    for quantity, unit in SIZES:
        match = match_product(name, parse_size(quantity, unit), catalogue)
        if match.status == "AUTO":
            assert not any(word in match.target.name.lower() for word in forbidden)


@pytest.mark.parametrize(
    "farmer, product",
    [
        ("Shimla Mirch", "Chilli"),
        ("Shimla Mirch", "Mirch"),
        ("Patta Gobhi", "Cauliflower"),
        ("Patta Gobhi", "Gobhi"),
        ("Gobhi", "Cabbage"),
        ("Shakarkand", "Potato"),
        ("Aloo", "Sweet Potato"),
        ("Sweet Potato", "Potato"),
        ("Kaccha Kela", "Banana"),
        ("Kela", "Raw Banana"),
        ("Methi", "Methi (Fenugreek Seed)"),
        ("Dhaniya", "Coriander/Dhaniya Powder"),
        ("Tamatr", "Tamatar"),
        ("Tomato Sauce", "Tomato"),
    ],
)
def test_different_things_never_auto_apply(farmer, product):
    assert match_product(farmer, ("piece", 1), [one(product)]).status != "AUTO"


@pytest.mark.parametrize(
    "farmer, product",
    [
        ("Aloo", "Potato"),
        ("Tamatar", "Tomatoes"),
        ("Pyaaz", "Onion"),
        ("Patta Gobhi", "Cabbage"),
        ("Phool Gobhi", "Cauliflower"),
        ("Shakarkand", "Sweet Potato"),
        ("Hari Mirch", "Green Chillies"),
        ("Kaccha Kela", "Raw Banana"),
        ("Bhindi", "Lady Finger"),
        ("Tej Patta", "Bay Leaf / Tej Patta"),
        ("आलू", "Potatoes"),
        ("टमाटर", "Tomato"),
        ("प्याज़", "Onion"),
    ],
)
def test_synonym_applies(farmer, product):
    assert match_product(farmer, ("piece", 1), [one(product)]).status == "AUTO"


@pytest.mark.parametrize(
    "plural, single",
    [("Tomatoes", "Tomato"), ("Potatoes", "Potato"), ("Chillies", "Chilli"),
     ("Chilies", "Chili"), ("Berries", "Berry"), ("Leaves", "Leaf")],
)
def test_plurals(plural, single):
    assert tokenize(plural) == tokenize(single)


def test_tomatoes_same_as_tomato(catalogue):
    for quantity, unit in SIZES:
        size = parse_size(quantity, unit)
        plural, single = (match_product(n, size, catalogue) for n in ("Tomatoes", "Tomato"))
        assert (plural.status, plural.target) == (single.status, single.target)
