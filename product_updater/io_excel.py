"""Reading workbooks and writing files safely."""

import csv
import os
import tempfile
import warnings
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree.ElementTree import ParseError

import openpyxl
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.workbook import Workbook
from openpyxl.worksheet.worksheet import Worksheet

from .config import (
    FARMER_COLUMNS,
    FARMER_OPTIONAL,
    HEADER_SEARCH_ROWS,
    PRODUCT_COLUMNS,
    PRODUCT_OPTIONAL,
)
from .matcher import Product
from .normalize import clean_text, parse_size, tidy

XLSX_MAGIC = b"PK\x03\x04"
XLS_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
OLD_XLS_WARNING = (
    "the product file is an old binary .xls: only cell values were read, so formatting, "
    "formulas, hidden rows and filters are not carried over to the updated .xlsx"
)


class UpdaterError(Exception):
    """A problem the user must fix; the message says how."""


@dataclass
class FarmerRow:
    """One delivery line, with cell values exactly as read."""

    row: int
    name: str
    unit: str
    pack_size: object
    delivered: object
    sale_price: object
    mrp: object
    ordered: object = None
    count_of_pack: object = None


@dataclass
class ProductBook:
    """The open product workbook and where its editable cells are."""

    workbook: Workbook
    sheet: Worksheet
    columns: dict[str, int]
    products: list[Product]
    warnings: list[str] = field(default_factory=list)


def detect_format(path: Path) -> str | None:
    """Return "xlsx", "xls" or None from the first bytes; the extension is ignored."""
    with open(path, "rb") as handle:
        head = handle.read(len(XLS_MAGIC))
    if head.startswith(XLSX_MAGIC):
        return "xlsx"
    return "xls" if head == XLS_MAGIC else None


def _open_old_xls(path: Path) -> Workbook:
    """Copy the cell values of a binary (BIFF) .xls into an in-memory workbook."""
    try:
        import xlrd
    except ImportError as error:
        raise UpdaterError(
            f"{path} is an old binary .xls file, which needs xlrd: pip install xlrd>=2.0"
        ) from error
    data = path.read_bytes()
    try:
        source = xlrd.open_workbook(file_contents=data)
        workbook = openpyxl.Workbook()
        workbook.remove(workbook.active)
        for old in source.sheets():
            sheet = workbook.create_sheet(old.name)
            for row in range(old.nrows):
                for column, cell in enumerate(old.row(row)):
                    if cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                        continue
                    value = cell.value
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        value = xlrd.xldate_as_datetime(value, source.datemode)
                    elif cell.ctype == xlrd.XL_CELL_NUMBER and value.is_integer():
                        value = int(value)
                    elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                        value = bool(value)
                    elif cell.ctype == xlrd.XL_CELL_ERROR:
                        value = xlrd.error_text_from_code.get(value, "#N/A")
                    elif cell.ctype == xlrd.XL_CELL_TEXT:
                        value = ILLEGAL_CHARACTERS_RE.sub("", value) or None
                    target = sheet.cell(row + 1, column + 1, value)
                    if cell.ctype == xlrd.XL_CELL_TEXT and value:
                        target.data_type = "s"  # text such as "=x" must not become a formula
    except Exception as error:  # xlrd raises many unrelated types on damaged files
        raise UpdaterError(
            f"{path} is corrupt, password-protected or not an Excel workbook. "
            "Re-save it from Excel as .xlsx."
        ) from error
    return workbook


def open_workbook(path: Path, data_only: bool = False) -> Workbook:
    """Open an xlsx or old binary xls workbook, judged by content, not extension."""
    try:
        if detect_format(path) == "xls":
            return _open_old_xls(path)
        with open(path, "rb") as handle, warnings.catch_warnings():
            warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")
            return openpyxl.load_workbook(handle, data_only=data_only)
    except FileNotFoundError as error:
        raise UpdaterError(f"File not found: {path}") from error
    except OSError as error:
        raise UpdaterError(f"Cannot read {path}: {error.strerror or error}") from error
    except (zipfile.BadZipFile, InvalidFileException, KeyError, ParseError) as error:
        raise UpdaterError(
            f"{path} is corrupt or not an .xlsx workbook. Re-save it from Excel as .xlsx."
        ) from error


def _header_key(value: object) -> str:
    """Make header comparison ignore case and spaces."""
    return "".join(clean_text(value).split()).lower()


def find_table(
    workbook: Workbook,
    aliases: dict[str, tuple[str, ...]],
    optional: tuple[str, ...],
    path: Path,
) -> tuple[Worksheet, int, dict[str, int]]:
    """Find the sheet, header row and 1-based column numbers of the wanted fields."""
    required = [field for field in aliases if field not in optional]
    closest = required
    for sheet in workbook.worksheets:
        top = sheet.iter_rows(max_row=HEADER_SEARCH_ROWS, values_only=True)
        for number, cells in enumerate(top, start=1):
            positions: dict[str, int] = {}
            for column, value in enumerate(cells, start=1):
                positions.setdefault(_header_key(value), column)
            columns = {
                field: positions[_header_key(name)]
                for field, names in aliases.items()
                for name in names
                if _header_key(name) in positions
            }
            missing = [field for field in required if field not in columns]
            if not missing:
                return sheet, number, columns
            closest = min(closest, missing, key=len)
    wanted = ", ".join(aliases[field][0] for field in closest)
    raise UpdaterError(f"{path}: missing required column(s): {wanted}")


def _records(
    sheet: Worksheet, header_row: int, columns: dict[str, int]
) -> Iterator[tuple[int, dict]]:
    """Yield (row number, {field: value}) for every row below the header."""
    rows = sheet.iter_rows(min_row=header_row + 1, values_only=True)
    for number, cells in enumerate(rows, start=header_row + 1):
        yield number, {field: cells[column - 1] for field, column in columns.items()}


def read_farmer(path: Path) -> tuple[list[FarmerRow], int]:
    """Read delivery lines and count the fully empty rows that were skipped."""
    workbook = open_workbook(path, data_only=True)
    sheet, header_row, columns = find_table(workbook, FARMER_COLUMNS, FARMER_OPTIONAL, path)
    rows: list[FarmerRow] = []
    empty = 0
    for number, values in _records(sheet, header_row, columns):
        if all(not clean_text(cell.value) for cell in sheet[number]):
            empty += 1
            continue
        values["name"] = clean_text(values["name"])
        values["unit"] = clean_text(values["unit"])
        rows.append(FarmerRow(row=number, **values))
    return rows, empty


def _item_code(value: object) -> str:
    """Render an item code the same way whether Excel stored it as number or text."""
    return str(tidy(value)) if isinstance(value, float) else clean_text(value)


def read_products(path: Path) -> ProductBook:
    """Open the product workbook and list its product rows, hidden ones included."""
    workbook = open_workbook(path)
    sheet, header_row, columns = find_table(workbook, PRODUCT_COLUMNS, PRODUCT_OPTIONAL, path)
    products = [
        Product(
            row=number,
            item_code=_item_code(values["item_code"]),
            name=clean_text(values["name"]),
            label=clean_text(values.get("label")),
            size_text=f"{clean_text(values['quantity'])} {clean_text(values['unit'])}",
            size=parse_size(values["quantity"], values["unit"]),
            price=values["price"],
            mrp=values["mrp"],
            stock=values["stock"],
            category=clean_text(values.get("category")),
        )
        for number, values in _records(sheet, header_row, columns)
        if clean_text(values["name"]) or clean_text(values["item_code"])
    ]
    notes = [OLD_XLS_WARNING] if detect_format(path) == "xls" else []
    return ProductBook(workbook, sheet, columns, products, notes)


def _starts_formula(value: object) -> bool:
    """Tell whether a spreadsheet would run this value as a formula."""
    return isinstance(value, str) and value.startswith(("=", "+", "-", "@"))


def unquote_formula(value: object) -> object:
    """Remove the quote that write_csv puts before formula-like text."""
    quoted = isinstance(value, str) and value.startswith("'") and _starts_formula(value[1:])
    return value[1:] if quoted else value


def write_csv(path: Path, fields: list[str], rows: list[dict]) -> None:
    """Write a CSV that Excel opens with non-Latin text intact and no live formulas."""
    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(
            {name: f"'{value}" if _starts_formula(value) else value for name, value in row.items()}
            for row in rows
        )


class StagedFiles:
    """Write every output to a temporary file first, then swap them all into place."""

    def __init__(self) -> None:
        """Start with nothing staged."""
        self._staged: list[tuple[Path, Path]] = []

    def __enter__(self) -> "StagedFiles":
        """Return the stager."""
        return self

    def __exit__(self, *_: object) -> None:
        """Remove temporary files that were not committed."""
        for temp, _target in self._staged:
            temp.unlink(missing_ok=True)

    def stage(self, target: Path, write: Callable[[Path], None]) -> Path:
        """Write the future content of target to a temporary file beside it."""
        try:
            handle, name = tempfile.mkstemp(dir=target.parent, prefix=".tmp-")
            os.close(handle)
            temp = Path(name)
            self._staged.append((temp, target))
            write(temp)
            temp.chmod(0o644)
        except OSError as error:
            raise UpdaterError(f"Cannot write {target}: {error.strerror or error}") from error
        return temp

    def commit(self) -> None:
        """Replace targets, last staged first, so the first one only changes if all else did."""
        for temp, target in reversed(self._staged):
            try:
                os.replace(temp, target)
            except OSError as error:
                raise UpdaterError(
                    f"Cannot replace {target} ({error.strerror or error}). "
                    "Close it if it is open in Excel, then run again."
                ) from error
