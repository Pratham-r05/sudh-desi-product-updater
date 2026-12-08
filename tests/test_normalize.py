"""Name, size and number parsing."""

import pytest

from product_updater.normalize import parse_number, parse_size, tokenize


@pytest.mark.parametrize(
    ("name", "words"),
    [
        ("Cauliflower, 1 pc", {"cauliflower"}),
        ("Palak / Spinach - Natural", {"palak", "spinach"}),
        ("Raw Banana (For Curry) - Natural", {"raw", "banana", "curry"}),
        ("Bananas 0.5kg 250 gm", {"banana"}),
        ("Mint Leaves", {"mint", "leaves"}),
    ],
)
def test_tokenize(name: str, words: set[str]) -> None:
    """Sizes and noise words disappear."""
    assert set(tokenize(name)) == words


def test_sizes() -> None:
    """Units are compared in base units and unknown units stay unknown."""
    assert parse_size(0.25, "kg") == parse_size(250, "gm")
    assert parse_size(1, "kg")[0] != parse_size(1, "Piece")[0]
    assert parse_size(1, "250gm") is None
    assert parse_size(None, "kg") is None


@pytest.mark.parametrize(
    ("value", "number"),
    [("₹55", 55), (" 45 ", 45), ("1,035", 1035), (2.5, 2.5), ("NA", None),
     ("-", None), ("", None), (None, None), (-1, None), ("-5", None), ("1,5", None),
     ("Rs 55", 55), ("Rs. 55", 55), ("rs.55", 55), ("55/-", 55), ("Rs 1,200/-", 1200),
     ("Rs", None), ("55/", None), ("55-", None), ("55/kg", None), ("Rs 55 each", None),
     ("50-55", None), ("55 Rs", None)],
)
def test_numbers(value: object, number: float | None) -> None:
    """Only clear non-negative numbers are accepted."""
    assert parse_number(value) == number
