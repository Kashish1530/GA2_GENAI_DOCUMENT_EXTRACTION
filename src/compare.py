import csv
from pathlib import Path
import sys

from src.config import (
    DOCUMENTS_DIR,
    EXTRACTED_CSV_PATH,
    GROUND_TRUTH_PATH,
    VISION_COMPARISON_CSV_PATH,
    VISION_EXTRACTED_CSV_PATH,
)
from src.extractor import build_client, extract_invoice_vision
from src.loader import render_page_image
from src.schema import INVOICE_FIELDS
from src.score import evaluate_predictions


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def run_comparison(
    ground_truth_path: Path = GROUND_TRUTH_PATH,
    text_ocr_csv: Path = EXTRACTED_CSV_PATH,
    vision_csv: Path = VISION_EXTRACTED_CSV_PATH,
    comparison_csv: Path = VISION_COMPARISON_CSV_PATH,
    documents_dir: Path = DOCUMENTS_DIR,
) -> int:
    if not ground_truth_path.exists():
        print(f"Missing ground truth: {ground_truth_path}", file=sys.stderr)
        return 1
    if not text_ocr_csv.exists():
        print(f"Missing text+OCR CSV: {text_ocr_csv}. Run `python -m src.pipeline` first.", file=sys.stderr)
        return 1

    with ground_truth_path.open("r", newline="", encoding="utf-8") as fh:
        filenames = [row["filename"].strip() for row in csv.DictReader(fh) if row.get("filename")]

    client = build_client()
    vision_rows: list[dict[str, str]] = []
    failed: list[tuple[str, str]] = []

    for filename in filenames:
        try:
            image = render_page_image(documents_dir / filename)
            extraction = extract_invoice_vision(image, filename, client=client)
        except Exception as exc:
            failed.append((filename, str(exc)))
            print(f"[SKIP] {filename}: {exc}")
            continue
        vision_rows.append(extraction.to_csv_row(filename))
        print(f"[OK]   {filename} (vision, {len(extraction.line_items)} items)")

    _write_csv(vision_csv, ["filename", *INVOICE_FIELDS], vision_rows)

    text_scores = {s.field_name: s for s in evaluate_predictions(ground_truth_path, text_ocr_csv)}
    vision_scores = {s.field_name: s for s in evaluate_predictions(ground_truth_path, vision_csv)}

    comparison_rows: list[dict[str, str]] = []
    print(f"\n{'Field':<18} {'Text+OCR':>14} {'Vision':>14} {'Delta':>9}")
    print("-" * 59)
    for field_name in INVOICE_FIELDS:
        t = text_scores[field_name]
        v = vision_scores[field_name]
        delta_pct = (v.accuracy - t.accuracy) * 100
        comparison_rows.append(
            {
                "field_name": field_name,
                "text_ocr_matched": str(t.matched),
                "text_ocr_accuracy": f"{t.accuracy * 100:.1f}",
                "vision_matched": str(v.matched),
                "vision_accuracy": f"{v.accuracy * 100:.1f}",
                "total": str(t.total),
                "delta_pct": f"{delta_pct:+.1f}",
            }
        )
        t_str = f"{t.matched}/{t.total} ({t.accuracy * 100:.0f}%)"
        v_str = f"{v.matched}/{v.total} ({v.accuracy * 100:.0f}%)"
        print(f"{field_name:<18} {t_str:>14} {v_str:>14} {delta_pct:>+8.1f}%")

    _write_csv(
        comparison_csv,
        [
            "field_name",
            "text_ocr_matched",
            "text_ocr_accuracy",
            "vision_matched",
            "vision_accuracy",
            "total",
            "delta_pct",
        ],
        comparison_rows,
    )
    print(f"\nVision CSV    : {vision_csv}")
    print(f"Comparison CSV: {comparison_csv}")
    if failed:
        print(f"Skipped ({len(failed)}): " + ", ".join(name for name, _ in failed))
    return 0


if __name__ == "__main__":
    raise SystemExit(run_comparison())
