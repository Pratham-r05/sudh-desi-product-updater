"""Shared statuses and the dataclasses passed between the other modules."""

from dataclasses import dataclass, field
from pathlib import Path

from .io_excel import FarmerRow
from .matcher import Match

STATUSES = ("AUTO", "REVIEW", "UNMATCHED", "INVALID", "MANUAL", "SKIPPED")
APPLIED = ("AUTO", "MANUAL")


@dataclass(frozen=True)
class Options:
    """Everything one run needs."""

    product: Path
    farmer: Path
    out_dir: Path
    decisions: Path | None = None
    stock_mode: str = "delivered"
    force: bool = False


@dataclass(frozen=True)
class Decision:
    """A human instruction: an item_code or SKIP, with an optional pack conversion."""

    choice: str
    units_per_pack: float = 1


@dataclass
class Outcome:
    """What happens to one farmer row."""

    farmer: FarmerRow
    match: Match
    units_per_pack: float = 1
    stock_add: float = 0
    warnings: list[str] = field(default_factory=list)

    @property
    def apply_prices(self) -> bool:
        """Price and MRP are written only when one farmer pack counts as one product unit."""
        return self.units_per_pack == 1


@dataclass
class Summary:
    """Result of a run, for the console."""

    counts: dict[str, int]
    empty_rows: int
    warnings: list[str]
    workbook: Path
