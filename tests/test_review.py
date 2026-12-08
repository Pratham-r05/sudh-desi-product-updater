"""Interactive review mode, driven by injected answers."""

from pathlib import Path

import pytest

from product_updater.__main__ import main
from test_end_to_end import FARMER, PRODUCT, read_csv, statuses


def run_review(monkeypatch: pytest.MonkeyPatch, out: Path, answers: list[str]) -> int:
    replies = iter(answers)

    def ask(prompt: str) -> str:
        try:
            return next(replies)
        except StopIteration:
            raise EOFError from None

    monkeypatch.setattr("builtins.input", ask)
    return main(["--product", str(PRODUCT), "--farmer", str(FARMER), "--out-dir", str(out), "--review"])


def decisions(out: Path) -> dict[str, tuple[str, str]]:
    return {r["farmer_name"]: (r["decision"], r["units_per_pack"]) for r in read_csv(out / "decisions.csv")}


def test_review_picks_number_skips_and_applies(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Order: Cauliflower, Lettuce Green, Mint Leaves, Papaya, Beetroot Ooty, Rose Apple.
    answers = ["", "", "s", "", "", "1", ""]  # Rose Apple -> 22000, accept suggested units_per_pack
    assert run_review(monkeypatch, tmp_path, answers) == 0
    chosen = decisions(tmp_path)
    assert chosen["Rose Apple"] == ("22000", "0.5")
    assert chosen["Mint Leaves"] == ("SKIP", "")
    assert chosen["Papaya"] == ("", "")
    applied, review, _ = statuses(tmp_path)
    assert 10 in applied and 8 in review


def test_review_accepts_typed_code_and_rejects_unknown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    answers = ["", "", "", "nonsense", "22016", "", "", ""]
    assert run_review(monkeypatch, tmp_path, answers) == 0
    assert decisions(tmp_path)["Papaya"] == ("22016", "")


def test_review_interrupted_keeps_answers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert run_review(monkeypatch, tmp_path, ["", "", "s"]) == 1
    chosen = decisions(tmp_path)
    assert chosen["Mint Leaves"] == ("SKIP", "")
    assert len(chosen) == 6
    assert not list(tmp_path.glob("*.tmp"))
