"""Old binary (BIFF) .xls input, recognised by content rather than extension."""

import csv
import sys
from pathlib import Path

import pytest

from product_updater.__main__ import main
from product_updater.io_excel import (
    OLD_XLS_WARNING,
    UpdaterError,
    detect_format,
    open_workbook,
    read_farmer,
    read_products,
)

pytest.importorskip("xlrd")

ROOT = Path(__file__).resolve().parents[1]
FARMER = ROOT / "tests" / "fixtures" / "farmer_old.xls"
PRODUCT = ROOT / "tests" / "fixtures" / "product_old_small.xls"
SUPPLIED_FARMER = ROOT / "input" / "Farmer Extract XL.xls"


def read_csv(path: Path) -> list[dict]:
    """Load a report."""
    with open(path, newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def test_format_is_detected_by_content(tmp_path: Path) -> None:
    """The extension does not matter."""
    assert detect_format(FARMER) == "xls"
    assert detect_format(SUPPLIED_FARMER) == "xlsx"
    renamed = tmp_path / "old.xlsx"
    renamed.write_bytes(FARMER.read_bytes())
    assert detect_format(renamed) == "xls"
    assert read_farmer(renamed) == read_farmer(FARMER)
    other = tmp_path / "text.xls"
    other.write_text("not a workbook")
    assert detect_format(other) is None
    with pytest.raises(UpdaterError, match="not an .xlsx workbook"):
        open_workbook(other)


def test_old_farmer_file_reads_like_the_supplied_one() -> None:
    """All nine rows, with the same values."""
    rows, empty = read_farmer(FARMER)
    assert len(rows) == 9
    assert (rows, empty) == read_farmer(SUPPLIED_FARMER)


def test_only_old_product_files_carry_a_warning() -> None:
    """Lost formatting is announced."""
    assert read_products(PRODUCT).warnings == [OLD_XLS_WARNING]
    assert read_products(ROOT / "input" / "Product Details XL.xls").warnings == []


def test_damaged_and_unsupported_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Errors say what to do."""
    damaged = tmp_path / "damaged.xls"
    damaged.write_bytes(FARMER.read_bytes()[:600])
    with pytest.raises(UpdaterError, match="Re-save it from Excel"):
        open_workbook(damaged)
    monkeypatch.setitem(sys.modules, "xlrd", None)
    with pytest.raises(UpdaterError, match="pip install xlrd>=2.0"):
        open_workbook(FARMER)


def test_end_to_end(tmp_path: Path) -> None:
    """Old inputs give an updated .xlsx with the expected decisions."""
    assert main(["--product", str(PRODUCT), "--farmer", str(FARMER),
                 "--out-dir", str(tmp_path)]) == 0

    applied = {r["farmer_name"] for r in read_csv(tmp_path / "change_log.csv")}
    assert applied == {"Palak", "Yellow Capsicum", "Raw Banana"}
    review = {r["farmer_name"] for r in read_csv(tmp_path / "review_needed.csv")}
    assert review == {"Papaya", "Rose Apple"}
    assert OLD_XLS_WARNING in (tmp_path / "run_log.json").read_text(encoding="utf-8")

    updated = tmp_path / "product_old_small (updated).xlsx"
    assert detect_format(updated) == "xlsx"
    before = list(open_workbook(PRODUCT).active.iter_rows(values_only=True))
    after = list(open_workbook(updated).active.iter_rows(values_only=True))
    changed = {
        (row, column): new
        for row, (old_cells, new_cells) in enumerate(zip(before, after, strict=True), start=1)
        for column, (old, new) in enumerate(zip(old_cells, new_cells, strict=True), start=1)
        if old != new
    }
    assert changed == {
        (4, 7): 1035,
        (5, 5): 55, (5, 6): 55, (5, 7): 2,
        (8, 5): 21, (8, 7): 5,
    }
