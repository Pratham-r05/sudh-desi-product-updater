"""Deterministic, explainable matching of a farmer name and size to product rows."""

import math
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from functools import cached_property

from .config import (
    FORM_WORDS,
    GENERIC_WORDS,
    MAX_NEAR_MISSES,
    NEAR_MISS_COVERAGE,
    SPELLING_MIN_LENGTH,
    SPELLING_RATIO,
    SYNONYMS,
    TOLERANCE,
)
from .normalize import tokenize

LITERAL, SYNONYM, SPELLING = 1, 2, 3
_PARENTHESES = re.compile(r"\([^()]*\)")
# (words, group number), longest first so "sweet potato" is never read as "potato".
_SYNONYM_PHRASES = sorted(
    (
        (words, number)
        for number, group in enumerate(SYNONYMS)
        for words in map(tokenize, group)
        if words
    ),
    key=lambda item: (-len(item[0]), -len("".join(item[0]))),
)


@dataclass(frozen=True)
class Product:
    """One row (variant) of the product sheet."""

    row: int
    item_code: str
    name: str
    label: str
    size_text: str
    size: tuple[str, float] | None
    price: object
    mrp: object
    stock: object
    category: str

    @cached_property
    def words(self) -> list[str]:
        """Comparable words of the product name."""
        return tokenize(self.name)

    def describe(self) -> str:
        """Summarise the row for a human reviewer."""
        label = f" [{self.label}]" if self.label else ""
        return (
            f"{self.item_code} | {self.name} | {self.size_text}{label} | "
            f"{self.price}/{self.mrp} | {self.category}"
        )


@dataclass
class Match:
    """Outcome of matching one farmer row."""

    status: str
    reason: str
    target: Product | None = None
    candidates: list[Product] = field(default_factory=list)
    near_misses: list[str] = field(default_factory=list)


def _synonym_words(words: list[str]) -> dict[int, set[str]]:
    """Return the words of each synonym group said; a word belongs to its longest phrase only."""
    found: dict[int, set[str]] = {}
    taken: set[int] = set()
    for phrase, number in _SYNONYM_PHRASES:
        for start in range(len(words) - len(phrase) + 1):
            span = range(start, start + len(phrase))
            if words[start : span.stop] == phrase and taken.isdisjoint(span):
                taken.update(span)
                found.setdefault(number, set()).update(phrase)
    return found


def _swapped(left: str, right: str) -> bool:
    """Tell whether one swap of adjacent letters turns the left word into the right one."""
    return any(
        left[:i] + left[i + 1] + left[i] + left[i + 2 :] == right for i in range(len(left) - 1)
    )


def _similar(left: str, right: str) -> bool:
    """Tell whether two words differ only by a likely spelling slip."""
    if min(len(left), len(right)) < SPELLING_MIN_LENGTH:
        return False
    return _swapped(left, right) or SequenceMatcher(None, left, right).ratio() >= SPELLING_RATIO


def link_words(farmer: list[str], product: list[str]) -> tuple[dict[str, int], set[str]]:
    """Return the best tier per matched farmer word and the product words they explain."""
    tiers = {word: LITERAL for word in farmer if word in product}
    explained = set(tiers)
    ours, theirs = _synonym_words(farmer), _synonym_words(product)
    for number in ours.keys() & theirs.keys():
        for word in ours[number]:
            tiers.setdefault(word, SYNONYM)
        explained.update(theirs[number])
    joined = {first + second for first, second in zip(product, product[1:])}
    for word in farmer:
        if word not in tiers and word not in GENERIC_WORDS:
            if word in joined or any(_similar(word, other) for other in product):
                tiers[word] = SPELLING
    return tiers, explained


def score(farmer: list[str], product: list[str]) -> tuple[float, int]:
    """Return the share of core farmer words matched and the weakest tier used."""
    core = set(farmer) - GENERIC_WORDS
    tiers, _ = link_words(farmer, product)
    matched = core & tiers.keys()
    if not matched:
        return 0.0, SPELLING
    return len(matched) / len(core), max(tiers[word] for word in matched)


def _named_aliases(farmer: list[str], product_name: str) -> list[list[str]]:
    """Return the "/" aliases, notes in parentheses removed, that the farmer name fully says."""
    bare, removed = product_name, 1
    while removed:
        bare, removed = _PARENTHESES.subn(" ", bare)
    aliases = (tokenize(alias) for alias in bare.split("/"))
    return [words for words in aliases if words and set(words) <= link_words(farmer, words)[1]]


def has_extra_words(farmer: list[str], product_name: str) -> bool:
    """Tell whether either name says something the other does not.

    Generic words count here: "Green Chilli" is not "Chilli", and "Banana" is not "Banana Leaf".
    Parenthesised notes and "/" aliases are optional on the product side, but a form such as
    "seed" or "powder" is not, wherever it appears.
    """
    words = tokenize(product_name)
    tiers, explained = link_words(farmer, words)
    if set(farmer) - tiers.keys() or FORM_WORDS & set(words) - explained:
        return True
    return not _named_aliases(farmer, product_name)


def _family(product: Product) -> tuple[str, ...]:
    """Key that groups the size variants of one product."""
    return tuple(sorted(set(product.words)))


def _near_misses(partials: list[tuple[float, Product]]) -> list[str]:
    """Describe the closest partially matching product families."""
    families: dict[tuple[str, ...], list[Product]] = {}
    for _, product in sorted(partials, key=lambda item: (-item[0], item[1].row)):
        families.setdefault(_family(product), []).append(product)
    return [
        f"{', '.join(p.item_code for p in rows)} | {rows[0].name}"
        for rows in list(families.values())[:MAX_NEAR_MISSES]
    ]


def _same_size(left: tuple[str, float] | None, right: tuple[str, float] | None) -> bool:
    """Tell whether two known sizes are the same kind and amount."""
    if left is None or right is None or left[0] != right[0]:
        return False
    return math.isclose(left[1], right[1], abs_tol=TOLERANCE)


def _check_variant(
    farmer: list[str], size: tuple[str, float] | None, family: list[Product]
) -> Match:
    """Pick the size variant within one product family, or explain why a human must."""
    equal = [p for p in family if _same_size(size, p.size)]
    if len(equal) > 1:
        return Match("REVIEW", "duplicate_product_rows", candidates=equal)
    if equal:
        if has_extra_words(farmer, equal[0].name):
            return Match("REVIEW", "extra_words", candidates=family)
        return Match("AUTO", "exact", target=equal[0], candidates=equal)
    comparable = size is not None and any(p.size and p.size[0] == size[0] for p in family)
    reason = "size_mismatch" if comparable else "unit_mismatch"
    return Match("REVIEW", reason, candidates=family)


def match_product(name: str, size: tuple[str, float] | None, products: list[Product]) -> Match:
    """Apply the decision table to one farmer name and pack size."""
    farmer = tokenize(name)
    if not farmer:
        return Match("INVALID", "missing_name")
    full: list[tuple[int, Product]] = []
    partials: list[tuple[float, Product]] = []
    for product in products:
        coverage, tier = score(farmer, product.words)
        if coverage == 1:
            full.append((tier, product))
        elif coverage >= NEAR_MISS_COVERAGE:
            partials.append((coverage, product))
    if not full:
        named = [
            product
            for product in products
            if any(set(words) - GENERIC_WORDS for words in _named_aliases(farmer, product.name))
        ]
        if named:
            return Match("REVIEW", "extra_words", candidates=named)
        return Match("UNMATCHED", "no_match", near_misses=_near_misses(partials))
    best = min(tier for tier, _ in full)
    candidates = [product for tier, product in full if tier == best]
    if len({_family(p) for p in candidates}) > 1:
        return Match("REVIEW", "multiple_products", candidates=candidates)
    if best == SPELLING:
        return Match("REVIEW", "fuzzy_only", candidates=candidates)
    return _check_variant(farmer, size, candidates)
