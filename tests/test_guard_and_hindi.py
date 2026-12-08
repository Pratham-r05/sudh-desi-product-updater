"""The double-apply guard after a re-save, and Hindi product names."""

from pathlib import Path

import openpyxl
import pytest

from product_updater.io_excel import UpdaterError, read_products
from product_updater.matcher import match_product
from product_updater.normalize import parse_size
from product_updater.updater import Options, run

INPUT = Path(__file__).resolve().parents[1] / "input"
PRODUCT = INPUT / "Product Details XL.xls"
FARMER = INPUT / "Farmer Extract XL.xls"


def test_resaved_workbook_is_still_refused(tmp_path):
    out = run(Options(PRODUCT, FARMER, tmp_path / "out")).workbook
    book = openpyxl.load_workbook(out)
    book.properties.lastModifiedBy = "someone else"
    book.active["A900"] = ""
    book.save(out)
    with pytest.raises(UpdaterError, match="already applied"):
        run(Options(out, FARMER, tmp_path / "again"))


def test_run_that_changes_nothing_can_be_repeated(tmp_path):
    book = openpyxl.Workbook()
    book.active.append(["Product name", "Unit", "Delivered Qnty", "Pack Size", "Sale Price", "MRP"])
    book.active.append(["Unknown item", "kg", 1, 1, 10, 10])
    book.save(tmp_path / "farmer.xlsx")
    for _ in range(2):
        run(Options(PRODUCT, tmp_path / "farmer.xlsx", tmp_path / "out"))


@pytest.mark.parametrize(
    "name, unit, item_code",
    [("पीला शिमला मिर्च", "gm", "22014"), ("कच्चा केला", "Piece", "22020"), ("पपीता", "Piece", "22016")],
)
def test_hindi_name_matches(name, unit, item_code):
    size = parse_size(250 if unit == "gm" else 1, unit)
    match = match_product(name, size, read_products(PRODUCT).products)
    assert (match.status, match.target.item_code) == ("AUTO", item_code)
