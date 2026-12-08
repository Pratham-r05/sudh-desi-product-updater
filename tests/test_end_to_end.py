"""Full runs: the real inputs against the expected result, plus edge cases."""

import csv
import hashlib
import shutil
import time
from pathlib import Path

import openpyxl
import pytest

from product_updater.__main__ import main
from product_updater.io_excel import open_workbook

INPUT = Path(__file__).resolve().parents[1] / "input"
PRODUCT = INPUT / "Product Details XL.xls"
FARMER = INPUT / "Farmer Extract XL.xls"
UPDATED = "Product Details XL (updated).xlsx"
CSVS = ("change_log.csv", "unmatched_products.csv", "review_needed.csv", "decisions.csv")
HEADER = ["Product name", "Ordered Quantity", "Delivered Qnty", "Unit", "Pack Size",
          "Sale Price", "MRP"]
PRICE, MRP, STOCK = 5, 6, 7
EXPECTED_CELLS = {
    (89, STOCK): 1035,
    (517, PRICE): 55, (517, MRP): 55, (517, STOCK): 2,
    (527, PRICE): 21, (527, STOCK): 5,
}


def run_tool(out: Path, *extra: str, product: Path = PRODUCT, farmer: Path = FARMER) -> int:
    """Run the command line tool."""
    return main(["--product", str(product), "--farmer", str(farmer),
                 "--out-dir", str(out), *extra])


def read_csv(path: Path) -> list[dict]:
    """Load a report."""
    with open(path, newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def cells(path: Path) -> dict:
    """Every cell as (value, type, style id)."""
    sheet = open_workbook(path).active
    return {
        (c.row, c.column): (c.value, type(c.value), c.style_id)
        for row in sheet.iter_rows() for c in row
    }


def layout(path: Path) -> tuple:
    """Sheet properties that must survive an update."""
    sheet = open_workbook(path).active
    criteria = [(f.colId, list(f.filters.filter)) for f in sheet.auto_filter.filterColumn]
    return (
        sheet.title,
        sheet.auto_filter.ref,
        criteria,
        {n for n, d in sheet.row_dimensions.items() if d.hidden},
        {n: d.height for n, d in sheet.row_dimensions.items()},
        {k: (d.min, d.max, d.width) for k, d in sheet.column_dimensions.items()},
    )


def changed_cells(out: Path, source: Path = PRODUCT, name: str = UPDATED) -> dict:
    """Cells whose value, type or style differ from the input."""
    before, after = cells(source), cells(out / name)
    assert before.keys() == after.keys()
    changed = {key: after[key] for key in before if before[key] != after[key]}
    for key, (value, kind, style) in changed.items():
        assert (kind, style) == (int, before[key][2])
    return {key: value for key, (value, _, _) in changed.items()}


def statuses(out: Path) -> tuple[dict, dict, dict]:
    """Applied targets, review reasons and unmatched names by farmer row."""
    applied = {int(r["farmer_row"]): int(r["product_row"]) for r in read_csv(out / "change_log.csv")}
    review = {int(r["farmer_row"]): r["reason"] for r in read_csv(out / "review_needed.csv")}
    unmatched = {
        int(r["farmer_row"]): r["farmer_name"] for r in read_csv(out / "unmatched_products.csv")
    }
    return applied, review, unmatched


def write_farmer(path: Path, rows: list[list], header: list[str] = HEADER) -> Path:
    """Create a synthetic farmer extract; text such as "=x" stays text."""
    workbook = openpyxl.Workbook()
    workbook.active.append(header)
    for row in rows:
        workbook.active.append(row)
        for cell, value in zip(workbook.active[workbook.active.max_row], row):
            if isinstance(value, str):
                cell.data_type = "s"
    workbook.save(path)
    return path


def decide(out: Path, choices: dict[str, tuple[str, str]]) -> None:
    """Fill decisions.csv as a reviewer would."""
    path = out / "decisions.csv"
    rows = read_csv(path)
    for row in rows:
        if row["farmer_name"] in choices:
            row["decision"], row["units_per_pack"] = choices[row["farmer_name"]]
    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def test_real_inputs(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    """Statuses, targets, cells, preservation and untouched inputs."""
    digests = [hashlib.sha256(p.read_bytes()).hexdigest() for p in (PRODUCT, FARMER)]
    assert run_tool(tmp_path) == 0
    assert "AUTO 3 | REVIEW 2 | UNMATCHED 4 | INVALID 0" in capsys.readouterr().out

    applied, review, unmatched = statuses(tmp_path)
    assert applied == {3: 89, 4: 517, 7: 527}
    assert review == {8: "unit_mismatch", 10: "size_mismatch"}
    assert unmatched == {2: "Cauliflower, 1 pc", 5: "Lettuce Green", 6: "Mint Leaves",
                         9: "Beetroot Ooty"}
    candidates = {r["farmer_row"]: r["candidates"] for r in read_csv(tmp_path / "review_needed.csv")}
    assert candidates["8"].startswith("22016 |")
    assert "22000 |" in candidates["10"] and "22001 |" in candidates["10"]

    log = read_csv(tmp_path / "change_log.csv")
    assert len(log) == 9
    assert [r["changed"] for r in log].count("no") == 3
    assert changed_cells(tmp_path) == EXPECTED_CELLS
    assert layout(PRODUCT) == layout(tmp_path / UPDATED)
    assert len(layout(PRODUCT)[3]) == 792
    assert [hashlib.sha256(p.read_bytes()).hexdigest() for p in (PRODUCT, FARMER)] == digests


def test_default_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without arguments the tool reads input/ and writes output/."""
    shutil.copytree(INPUT, tmp_path / "input")
    monkeypatch.chdir(tmp_path)
    assert main([]) == 0
    assert changed_cells(tmp_path / "output") == EXPECTED_CELLS


def test_packs_stock_mode(tmp_path: Path) -> None:
    """Pack mode differs only in the Yellow Capsicum stock."""
    assert run_tool(tmp_path, "--stock-mode", "packs") == 0
    assert changed_cells(tmp_path) == EXPECTED_CELLS | {(517, STOCK): 8}


def test_rerun_is_identical_and_chaining_is_refused(tmp_path: Path) -> None:
    """Stock is never added twice by accident."""
    out = tmp_path / "week1"
    assert run_tool(out) == 0
    first = cells(out / UPDATED), [(out / n).read_bytes() for n in CSVS]
    assert run_tool(out) == 0
    assert (cells(out / UPDATED), [(out / n).read_bytes() for n in CSVS]) == first

    assert run_tool(out, product=out / UPDATED) == 2
    assert run_tool(tmp_path / "again", product=out / UPDATED) == 2
    assert run_tool(tmp_path / "forced", "--force", product=out / UPDATED) == 0


def test_workbook_kept_from_an_earlier_run_is_refused(tmp_path: Path) -> None:
    """A rerun does not make the ledger forget the workbook the earlier run wrote."""
    out, aside = tmp_path / "out", tmp_path / "aside"
    aside.mkdir()
    assert run_tool(out) == 0
    copy = Path(shutil.copy(out / UPDATED, aside / UPDATED))
    kept = copy.read_bytes()
    time.sleep(1.1)  # workbooks saved within the same second can be byte-identical
    assert run_tool(out) == 0
    assert (out / UPDATED).read_bytes() != kept
    shutil.copy(out / "applied_ledger.json", aside)

    assert run_tool(tmp_path / "again", product=copy) == 2
    assert copy.read_bytes() == kept
    assert not (tmp_path / "again").exists()


def test_ledger_follows_the_chain(tmp_path: Path) -> None:
    """An extract applied earlier in a chain is refused, even from a new folder."""
    second = write_farmer(tmp_path / "farmer2.xlsx", [["Palak", 1, 1, "Bundle", 1, 29, 30]])
    assert run_tool(tmp_path / "a") == 0
    assert run_tool(tmp_path / "b", product=tmp_path / "a" / UPDATED, farmer=second) == 0
    assert run_tool(tmp_path / "c", product=tmp_path / "b" / UPDATED) == 2
    assert not (tmp_path / "c").exists()


def test_manual_decisions(tmp_path: Path) -> None:
    """An approved mapping is applied and a skipped row stays visible."""
    assert run_tool(tmp_path) == 0
    decide(tmp_path, {"Papaya": ("22016", ""), "Rose Apple": ("SKIP", "")})
    saved = (tmp_path / "decisions.csv").read_bytes()
    assert run_tool(tmp_path) == 0

    assert changed_cells(tmp_path) == EXPECTED_CELLS | {(522, STOCK): 8}
    papaya = [r for r in read_csv(tmp_path / "change_log.csv") if r["farmer_name"] == "Papaya"]
    assert {r["field"]: r["new"] for r in papaya} == {"price": "55", "mrp_price": "55", "stock": "8"}
    assert {r["source"] for r in papaya} == {"manual"}
    assert {r["warning"] for r in papaya} == {
        "farmer pack 1 kg, product 1 Piece: price and MRP written as given"
    }
    assert statuses(tmp_path)[1] == {10: "skipped_by_decision"}
    assert (tmp_path / "decisions.csv").read_bytes() == saved


def test_skipped_rows_have_their_own_count(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    """SKIPPED is its own count, not pending review."""
    assert run_tool(tmp_path) == 0
    decide(tmp_path, {"Rose Apple": ("SKIP", "")})
    capsys.readouterr()
    assert run_tool(tmp_path) == 0
    assert "REVIEW 1 | UNMATCHED 4 | INVALID 0 | MANUAL 0 | SKIPPED 1" in capsys.readouterr().out


def test_units_per_pack_updates_stock_only(tmp_path: Path) -> None:
    """A different pack adds converted stock and keeps price and MRP."""
    assert run_tool(tmp_path) == 0
    decide(tmp_path, {"Rose Apple": ("22000", "0.5")})
    assert run_tool(tmp_path) == 0
    assert changed_cells(tmp_path) == EXPECTED_CELLS | {(68, STOCK): 4}
    log = [r for r in read_csv(tmp_path / "change_log.csv") if r["farmer_name"] == "Rose Apple"]
    assert [r["field"] for r in log] == ["stock"]
    assert log[0]["warning"] == (
        "units_per_pack=0.5: stock +4 = 8 packs x 0.5 (not Delivered Qnty 2); price and MRP kept"
    )


@pytest.mark.parametrize("factor", ["", "1"])
def test_mapping_onto_another_size_needs_units_per_pack(
    tmp_path: Path, capsys: pytest.CaptureFixture, factor: str
) -> None:
    """A 250 g price is never written to a 500 g product."""
    assert run_tool(tmp_path) == 0
    decide(tmp_path, {"Rose Apple": ("22000", factor)})
    capsys.readouterr()
    assert run_tool(tmp_path) == 0
    assert statuses(tmp_path)[1][10] == "units_per_pack_needed"
    assert changed_cells(tmp_path) == EXPECTED_CELLS
    advice = "farmer pack 0.25 kg, product 500 gm: set units_per_pack=0.5"
    review = {r["farmer_row"]: r["candidates"] for r in read_csv(tmp_path / "review_needed.csv")}
    assert review["10"].startswith(f"{advice} ; 22000 |")
    assert f"Warning: farmer row 10: {advice}" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("pack_size", "factor", "stock", "warning"),
    [
        (0.5, "", 2, "stock +2 is Delivered Qnty; Delivered / Pack Size is 4 packs "
                     "(--stock-mode packs)"),
        (0.5, "0.5", 2, "units_per_pack=0.5: stock +2 = 4 packs x 0.5; price and MRP kept"),
    ],
)
def test_mapped_stock_matches_its_warning(
    tmp_path: Path, pack_size: float, factor: str, stock: int, warning: str
) -> None:
    """A same-size mapping adds Delivered Qnty; the warning only claims a difference if any."""
    farmer = write_farmer(
        tmp_path / "farmer.xlsx", [["Jambu", 2, 2, "kg", pack_size, 145, 150]]
    )
    out = tmp_path / "out"
    assert run_tool(out, farmer=farmer) == 0
    decide(out, {"Jambu": ("22000", factor)})
    assert run_tool(out, farmer=farmer) == 0
    log = read_csv(out / "change_log.csv")
    assert {r["warning"] for r in log} == {warning}
    assert [r["new"] for r in log if r["field"] == "stock"] == [str(stock)]


def test_mapping_with_unknown_size_is_applied_with_a_warning(tmp_path: Path) -> None:
    """Sizes that cannot be compared leave the decision with the reviewer."""
    farmer = write_farmer(tmp_path / "farmer.xlsx", [["Papaya", 2, 2, "Crate", 1, 55, 55]])
    out = tmp_path / "out"
    assert run_tool(out, farmer=farmer) == 0
    decide(out, {"Papaya": ("22016", "")})
    assert run_tool(out, farmer=farmer) == 0
    assert {r["warning"] for r in read_csv(out / "change_log.csv")} == {
        "farmer pack 1 Crate, product 1 Piece: price and MRP written as given"
    }


def test_fractional_conversion_goes_to_review(tmp_path: Path) -> None:
    """A conversion that is not a whole number of units is not applied."""
    assert run_tool(tmp_path) == 0
    decide(tmp_path, {"Rose Apple": ("22000", "0.3")})
    assert run_tool(tmp_path) == 0
    assert statuses(tmp_path)[1][10] == "fractional_packs"
    assert changed_cells(tmp_path) == EXPECTED_CELLS


@pytest.mark.parametrize("choice", [("99999", ""), ("SUDH1750253007448", ""), ("22000", "0")])
def test_bad_decision_is_an_error(tmp_path: Path, choice: tuple[str, str]) -> None:
    """Unknown or repeated item codes and bad factors stop the run."""
    assert run_tool(tmp_path) == 0
    decide(tmp_path, {"Papaya": choice})
    assert run_tool(tmp_path) == 2


def test_missing_and_inconsistent_values(tmp_path: Path) -> None:
    """Bad rows are reported and never partly applied."""
    farmer = write_farmer(tmp_path / "farmer.xlsx", [
        ["Palak", 5, 5, "Bundle", 1, None, 30],
        ["Raw Banana", 5, "4", "Piece", 1, "45", "₹50"],
        ["Yellow Capsicum", 2, 2, "kg", 0.25, 60, 55],
        [None, None, None, None, None, None, None],
        ["Banana Flower", 1, 1, "Piece", 1, 30, 30],
        ["Flower Banana", 1, 1, "Piece", 1, 30, 30],
        ["Papaya", 1, "NA", "Piece", 1, 55, 55],
        ["Water Apple", 1, 0.7, "kg", 0.5, 45, 50],
    ])
    out = tmp_path / "out"
    assert run_tool(out, "--stock-mode", "packs", farmer=farmer) == 0
    applied, review, _ = statuses(out)
    assert applied == {3: 527}
    assert review == {2: "invalid_sale_price", 4: "price_gt_mrp", 6: "duplicate_target",
                      7: "duplicate_target", 8: "invalid_delivered", 9: "fractional_packs"}
    assert changed_cells(out) == {(527, PRICE): 45, (527, MRP): 50, (527, STOCK): 5}


def test_stock_warning_only_when_pack_count_differs(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """Delivered mode names the pack count it did not use, on the console and in the log."""
    assert run_tool(tmp_path) == 0
    warning = ("stock +2 is Delivered Qnty; Delivered / Pack Size is 8 packs "
               "(--stock-mode packs)")
    output = capsys.readouterr().out
    assert [line for line in output.splitlines() if "Warning" in line] == [
        f"Warning: farmer row 4: {warning}"
    ]
    logged = {(r["product_row"], r["warning"]) for r in read_csv(tmp_path / "change_log.csv")}
    assert logged == {("89", ""), ("517", warning), ("527", "")}

    assert run_tool(tmp_path / "packs", "--stock-mode", "packs") == 0
    assert "Warning" not in capsys.readouterr().out


def test_fractional_stock_warning(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    """Delivered mode writes a fraction but points it out."""
    farmer = write_farmer(tmp_path / "farmer.xlsx", [["Raw Banana", 1, 0.7, "Piece", 1, 21, 25]])
    out = tmp_path / "out"
    assert run_tool(out, farmer=farmer) == 0
    log = read_csv(out / "change_log.csv")
    assert {r["warning"] for r in log} == {"stock +0.7 is not a whole number"}
    assert "Warning: farmer row 2: stock +0.7 is not a whole number" in capsys.readouterr().out


@pytest.mark.parametrize("name", ["=Palak", "+Palak", "-Palak", "@Palak"])
def test_formula_text_is_quoted_in_reports(
    tmp_path: Path, capsys: pytest.CaptureFixture, name: str
) -> None:
    """Reports never hold a live formula, and a quoted decision line still matches."""
    farmer = write_farmer(tmp_path / "farmer.xlsx", [[name, 2, 2, "kg", 1, 29, 30]])
    out = tmp_path / "out"
    assert run_tool(out, farmer=farmer) == 0
    quoted = f"'{name}"
    for report in ("review_needed.csv", "decisions.csv"):
        assert [r["farmer_name"] for r in read_csv(out / report)] == [quoted]

    decide(out, {quoted: ("22004", "")})
    saved = (out / "decisions.csv").read_bytes()
    capsys.readouterr()
    assert run_tool(out, farmer=farmer) == 0
    assert "MANUAL 1" in capsys.readouterr().out
    assert {r["farmer_name"] for r in read_csv(out / "change_log.csv")} == {quoted}
    assert (out / "decisions.csv").read_bytes() == saved


@pytest.mark.parametrize(
    ("price", "mrp", "expected"),
    [
        (10, 100, ["price 25 -> 10 (-60%)", "mrp_price 25 -> 100 (+300%)"]),
        ("Rs 38/-", "Rs 38/-", ["price 25 -> 38 (+52%)", "mrp_price 25 -> 38 (+52%)"]),
        (12, 25, ["price 25 -> 12 (-52%)"]),
        (12.5, 37.5, []),
    ],
)
def test_large_price_change_warning(
    tmp_path: Path, capsys: pytest.CaptureFixture, price: object, mrp: object, expected: list[str]
) -> None:
    """Moves over half the old value are applied, logged on every field and printed."""
    farmer = write_farmer(tmp_path / "farmer.xlsx", [["Raw Banana", 4, 4, "Piece", 1, price, mrp]])
    out = tmp_path / "out"
    assert run_tool(out, farmer=farmer) == 0
    log = read_csv(out / "change_log.csv")
    assert {r["warning"] for r in log} == {"; ".join(expected)}
    assert len(log) == 3
    output = capsys.readouterr().out
    assert output.count("Warning") == len(expected)
    assert all(f"Warning: farmer row 2: {text}" in output for text in expected)


def test_unmatched_rows_can_be_decided(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    """Unmatched rows get a decision line that can map or skip them."""
    assert run_tool(tmp_path) == 0
    listed = [r["farmer_name"] for r in read_csv(tmp_path / "decisions.csv")]
    assert listed == ["Cauliflower, 1 pc", "Lettuce Green", "Mint Leaves", "Papaya",
                      "Beetroot Ooty", "Rose Apple"]

    decide(tmp_path, {"Lettuce Green": ("22016", ""), "Mint Leaves": ("SKIP", "")})
    capsys.readouterr()
    assert run_tool(tmp_path) == 0
    assert "UNMATCHED 2 | INVALID 0 | MANUAL 1 | SKIPPED 1" in capsys.readouterr().out
    applied, review, unmatched = statuses(tmp_path)
    assert applied[5] == 522
    assert review[6] == "skipped_by_decision"
    assert set(unmatched.values()) == {"Cauliflower, 1 pc", "Beetroot Ooty"}
    log = [r for r in read_csv(tmp_path / "change_log.csv") if r["farmer_name"] == "Lettuce Green"]
    assert {r["source"] for r in log} == {"manual"}


def test_missing_column(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    """A missing required column is named."""
    farmer = write_farmer(tmp_path / "farmer.xlsx", [], HEADER[:-1])
    assert run_tool(tmp_path / "out", farmer=farmer) == 2
    assert "MRP" in capsys.readouterr().err


def test_unreadable_files(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    """Missing and corrupt files give a message, not a traceback."""
    corrupt = tmp_path / "corrupt.xlsx"
    corrupt.write_text("not a workbook")
    assert run_tool(tmp_path / "out", farmer=corrupt) == 2
    assert run_tool(tmp_path / "out", product=tmp_path / "absent.xlsx") == 2
    error = capsys.readouterr().err
    assert "corrupt" in error and "File not found" in error


def test_output_safety(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    """Inputs are never overwritten and an unwritable output is explained."""
    copy = Path(shutil.copy(PRODUCT, tmp_path / PRODUCT.name))
    assert run_tool(tmp_path, product=copy) == 2

    blocked = tmp_path / "blocked"
    (blocked / UPDATED).mkdir(parents=True)
    assert run_tool(blocked) == 2
    assert "Cannot replace" in capsys.readouterr().err
    assert not list(blocked.glob(".tmp-*"))
