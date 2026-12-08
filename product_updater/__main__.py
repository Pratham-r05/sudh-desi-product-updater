"""Command line entry point: python -m product_updater."""

import argparse
import sys
from pathlib import Path

from .io_excel import UpdaterError
from .io_excel import read_products
from .review import review
from .updater import Options, run


def parse_args(argv: list[str] | None = None) -> Options:
    """Read the command line into run options."""
    parser = argparse.ArgumentParser(
        prog="python3 -m product_updater",
        description="Update product price, MRP and stock from a farmer extract.",
    )
    parser.add_argument("--product", type=Path, default=Path("input/Product Details XL.xls"))
    parser.add_argument("--farmer", type=Path, default=Path("input/Farmer Extract XL.xls"))
    parser.add_argument("--out-dir", type=Path, default=Path("output"))
    parser.add_argument("--decisions", type=Path, help="default: <out-dir>/decisions.csv")
    parser.add_argument(
        "--stock-mode",
        choices=("packs", "delivered"),
        default="delivered",
        help="add the Delivered quantity (default) or Delivered / Pack Size",
    )
    parser.add_argument("--force", action="store_true", help="allow applying an extract twice")
    parser.add_argument(
        "--review",
        action="store_true",
        help="after the run, ask about each open item, save decisions.csv and apply them",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Run the tool and print a summary; return the exit code."""
    args = vars(parse_args(argv))
    interactive = args.pop("review")
    options = Options(**args)
    try:
        summary = run(options)
        if interactive:
            decisions = options.decisions or options.out_dir / "decisions.csv"
            codes = {product.item_code for product in read_products(options.product).products}
            if review(options.out_dir, decisions, codes):
                summary = run(options)
    except UpdaterError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    except (EOFError, KeyboardInterrupt):
        return 1
    print(" | ".join(f"{status} {count}" for status, count in summary.counts.items()))
    print(
        f"Farmer rows: {sum(summary.counts.values())} "
        f"(empty rows skipped: {summary.empty_rows})"
    )
    for warning in summary.warnings:
        print(f"Warning: {warning}")
    print(f"Updated workbook: {summary.workbook}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
