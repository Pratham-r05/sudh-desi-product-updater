"""Pure text, number and size parsing."""

import math
import re
import unicodedata

from .config import GENERIC_WORDS, NOISE_WORDS, UNITS

_UNIT_PATTERN = "|".join(sorted(UNITS, key=len, reverse=True))
_SIZE_TOKEN = re.compile(
    rf"(?<![a-z\d])\d+(?:\.\d+)?(?:\s*(?:{_UNIT_PATTERN})(?![a-z]))?(?![a-z\d])"
)
_SEPARATORS = re.compile(r"[\s/\-–—()\[\],.+_:|]+")
_NUMBER = re.compile(
    r"(?:(?:₹|rs\.?)\s*)?"  # optional currency: ₹, Rs, Rs.
    r"((?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?)"  # digits, optionally grouped by commas
    r"(?:\s*/-)?",  # optional "/-"
    re.IGNORECASE,
)


def clean_text(value: object) -> str:
    """Return a cell value as trimmed text, with blank cells as an empty string."""
    return "" if value is None else str(value).strip()


_PLURALS = {"leaf": "leaves", "chillies": "chilli", "chilies": "chili", "chillis": "chilli"}


def _stem(word: str) -> str:
    """Give singular and plural one spelling; short and generic words are left alone."""
    if word in _PLURALS:
        return _PLURALS[word]
    if len(word) <= 3 or not word.endswith("s") or word in GENERIC_WORDS:
        return word
    if word.endswith("oes"):
        return word[:-2]
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    return word[:-1]


def tokenize(name: str) -> list[str]:
    """Split a product name into ordered, comparable words without sizes or noise."""
    text = unicodedata.normalize("NFKC", name).lower().replace("&", " and ")
    text = _SIZE_TOKEN.sub(" ", text)
    words = (word for word in _SEPARATORS.split(text) if word and word not in NOISE_WORDS)
    return [stem for stem in map(_stem, words) if stem not in NOISE_WORDS]


def parse_number(value: object) -> float | None:
    """Return a non-negative number from a cell, or None when it is not clearly one."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value if math.isfinite(value) and value >= 0 else None
    match = _NUMBER.fullmatch(clean_text(value))
    return float(match.group(1).replace(",", "")) if match else None


def tidy(number: float) -> int | float:
    """Return integral numbers as int so cells never show a spurious '.0'."""
    return int(number) if float(number).is_integer() else number


def parse_size(quantity: object, unit: object) -> tuple[str, float] | None:
    """Return (kind, amount in base units), or None when the size is unknown."""
    amount = parse_number(quantity)
    known = UNITS.get(clean_text(unit).lower())
    if not amount or known is None:
        return None
    kind, factor = known
    return kind, amount * factor
