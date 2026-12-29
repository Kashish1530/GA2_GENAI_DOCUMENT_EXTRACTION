import csv
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
import sys
from typing import Optional

from src.config import EXTRACTED_CSV_PATH, GROUND_TRUTH_PATH, MISSING_MARKER
from src.schema import (
    CURRENCY_SYMBOLS,
    INVOICE_FIELDS,
    parse_decimal_amount,
    parse_flexible_date,
)

AMOUNT_TOLERANCE = Decimal("0.01")

FIELD_RULES = {
    "document_type": "normalised_enum",
    "invoice_number": "exact_case_insensitive",
    "invoice_date": "normalised_date",
    "due_date": "normalised_date",
    "vendor_name": "normalised_text",
    "customer_name": "normalised_text",
    "currency": "iso_currency",
    "tax_amount": "amount_tol_0.01",
    "total_amount": "amount_tol_0.01",
}


@dataclass(frozen=True)
class FieldScore:
    field_name: str
    matched: int
    total: int
    rule: str

    @property
    def accuracy(self) -> float:
        return self.matched / self.total if self.total else 0.0


def _normalize_missing(raw: Optional[str]) -> Optional[str]:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text or text.upper() == MISSING_MARKER:
        return None
    return text


def _normalize_currency(raw: str) -> str:
    token = raw.upper()
    if token in CURRENCY_SYMBOLS:
        return CURRENCY_SYMBOLS[token]
    return "INR" if token in ("RS", "RS.") else token


def fields_match(field_name: str, expected: Optional[str], actual: Optional[str]) -> bool:
    exp = _normalize_missing(expected)
    act = _normalize_missing(actual)
    if exp is None and act is None:
        return True
    if exp is None or act is None:
        return False

    if field_name in ("invoice_date", "due_date"):
        try:
            return parse_flexible_date(exp) == parse_flexible_date(act)
        except ValueError:
            return False

    if field_name in ("tax_amount", "total_amount"):
        try:
            exp_amt = parse_decimal_amount(exp)
            act_amt = parse_decimal_amount(act)
        except ValueError:
            return False
        if exp_amt is None or act_amt is None:
            return False
        return abs(exp_amt - act_amt) <= AMOUNT_TOLERANCE

    if field_name == "invoice_number":
        return exp.strip().lower() == act.strip().lower()

    if field_name == "currency":
        return _normalize_currency(exp) == _normalize_currency(act)

    if field_name == "document_type":
        norm_exp = exp.lower().replace(" ", "_").replace("-", "_")
        norm_act = act.lower().replace(" ", "_").replace("-", "_")
        return norm_exp == norm_act

    # vendor_name, customer_name
    return " ".join(exp.lower().split()) == " ".join(act.lower().split())


def _load_rows_by_filename(csv_path: Path) -> dict[str, dict[str, str]]:
    with csv_path.open("r", newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        return {row["filename"].strip(): row for row in reader if row.get("filename")}


def evaluate_predictions(
    ground_truth_path: Path,
    predictions_path: Path,
) -> list[FieldScore]:
    ground_truth = _load_rows_by_filename(ground_truth_path)
    predictions = _load_rows_by_filename(predictions_path)

    scores: list[FieldScore] = []
    for field_name in INVOICE_FIELDS:
        matched = 0
        total = len(ground_truth)
        for filename, gt_row in ground_truth.items():
            pred_row = predictions.get(filename, {})
            if fields_match(field_name, gt_row.get(field_name), pred_row.get(field_name)):
                matched += 1
        scores.append(
            FieldScore(
                field_name=field_name,
                matched=matched,
                total=total,
                rule=FIELD_RULES[field_name],
            )
        )
    return scores


def print_score_report(scores: list[FieldScore]) -> None:
    print(f"{'Field':<18} {'Matched':>9} {'Accuracy':>10}  Rule")
    print("-" * 64)
    for item in scores:
        pct = f"{item.accuracy * 100:.1f}%"
        print(
            f"{item.field_name:<18} {item.matched:>4}/{item.total:<4} {pct:>10}  {item.rule}"
        )

    worst = sorted(scores, key=lambda s: (s.accuracy, s.field_name))[:2]
    print("\nTwo lowest-scoring fields:")
    for item in worst:
        print(f"  - {item.field_name}: {item.matched}/{item.total} ({item.accuracy * 100:.1f}%)")


def main() -> int:
    if not GROUND_TRUTH_PATH.exists():
        print(
            f"Ground truth file not found at {GROUND_TRUTH_PATH}. "
            "Place the provided ground_truth.csv in the project root and re-run.",
            file=sys.stderr,
        )
        return 1
    if not EXTRACTED_CSV_PATH.exists():
        print(
            f"Predictions file not found at {EXTRACTED_CSV_PATH}. "
            "Run `python -m src.pipeline` first.",
            file=sys.stderr,
        )
        return 1

    scores = evaluate_predictions(GROUND_TRUTH_PATH, EXTRACTED_CSV_PATH)
    print_score_report(scores)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
