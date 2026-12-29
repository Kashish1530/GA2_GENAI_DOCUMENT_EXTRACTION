import csv
import json
import logging
from pathlib import Path
from typing import Optional

from src.config import (
    BATCH_ERROR_LOG_PATH,
    CONFIDENCE_THRESHOLD,
    DOCUMENTS_DIR,
    EXTRACTED_CSV_PATH,
    EXTRACTED_JSON_PATH,
    OUTPUTS_DIR,
    REVIEW_QUEUE_PATH,
)
from src.extractor import ExtractionError, build_client, extract_invoice
from src.loader import DocumentLoadError, SourceType, discover_documents, load_document
from src.schema import INVOICE_FIELDS, InvoiceExtraction

REVIEW_COLUMNS = [
    "filename",
    "field_name",
    "extracted_value",
    "confidence",
    "source_type",
    "reason",
]


def _setup_error_logger(log_path: Path) -> logging.Logger:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("ga2_batch")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    handler = logging.FileHandler(log_path, mode="w", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))
    logger.addHandler(handler)
    return logger


def build_review_items(
    filename: str,
    extraction: InvoiceExtraction,
    source_type: SourceType,
    ocr_mean_confidence: Optional[float] = None,
    threshold: float = CONFIDENCE_THRESHOLD,
) -> list[dict[str, str]]:
    row = extraction.to_csv_row(filename)
    items: list[dict[str, str]] = []

    for field_name in INVOICE_FIELDS:
        llm_conf = getattr(extraction.confidence, field_name)
        effective_conf = (
            min(llm_conf, ocr_mean_confidence)
            if ocr_mean_confidence is not None
            else llm_conf
        )
        reasons: list[str] = []
        if effective_conf < threshold:
            reasons.append("low_confidence")
        if (
            field_name == "due_date"
            and extraction.due_date is not None
            and extraction.due_date < extraction.invoice_date
        ):
            reasons.append("due_date_before_invoice_date")
        if field_name == "invoice_number" and extraction.invoice_number is None:
            if extraction.document_type == "invoice":
                reasons.append("missing_invoice_number")
        if field_name == "tax_amount" and extraction.tax_amount is None:
            if extraction.document_type == "invoice":
                reasons.append("missing_tax_amount")
        if field_name == "customer_name" and extraction.customer_name is None:
            reasons.append("missing_customer_name")

        if reasons:
            items.append(
                {
                    "filename": filename,
                    "field_name": field_name,
                    "extracted_value": row[field_name],
                    "confidence": f"{effective_conf:.2f}",
                    "source_type": source_type,
                    "reason": ";".join(reasons),
                }
            )
    return items


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def run_batch(
    documents_dir: Path = DOCUMENTS_DIR,
    output_csv: Path = EXTRACTED_CSV_PATH,
    output_json: Path = EXTRACTED_JSON_PATH,
    review_csv: Path = REVIEW_QUEUE_PATH,
    error_log: Path = BATCH_ERROR_LOG_PATH,
) -> tuple[list[dict[str, str]], list[tuple[str, str]]]:
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    logger = _setup_error_logger(error_log)
    client = build_client()
    files = discover_documents(documents_dir)

    extracted_rows: list[dict[str, str]] = []
    json_records: list[dict[str, object]] = []
    review_rows: list[dict[str, str]] = []
    failed_files: list[tuple[str, str]] = []

    for file_path in files:
        try:
            doc = load_document(file_path)
            extraction = extract_invoice(doc, client=client)
        except Exception as exc:
            detail = (
                str(exc)
                if isinstance(exc, (DocumentLoadError, ExtractionError))
                else f"unexpected error: {exc}"
            )
            message = f"{file_path.name}: {detail}"
            logger.error(message)
            failed_files.append((file_path.name, detail))
            print(f"[SKIP] {message}")
            continue

        extracted_rows.append(extraction.to_csv_row(doc.filename))
        json_records.append(
            extraction.to_json_record(
                doc.filename,
                doc.source_type,
                ocr_mean_confidence=doc.ocr_mean_confidence,
            )
        )
        review_rows.extend(
            build_review_items(
                doc.filename,
                extraction,
                doc.source_type,
                ocr_mean_confidence=doc.ocr_mean_confidence,
            )
        )
        print(f"[OK]   {doc.filename} ({doc.source_type}, {len(extraction.line_items)} items)")

    _write_csv(output_csv, ["filename", *INVOICE_FIELDS], extracted_rows)
    output_json.parent.mkdir(parents=True, exist_ok=True)
    output_json.write_text(json.dumps(json_records, indent=2), encoding="utf-8")
    _write_csv(review_csv, REVIEW_COLUMNS, review_rows)

    print(
        f"\nBatch complete: {len(extracted_rows)}/{len(files)} extracted, "
        f"{len(failed_files)} failed/skipped, {len(review_rows)} field(s) queued for review."
    )
    print(f"Extracted CSV : {output_csv}")
    print(f"Extracted JSON: {output_json}")
    print(f"Review queue  : {review_csv}")
    print(f"Error log     : {error_log}")
    if failed_files:
        print("\nFailed / skipped files:")
        for name, reason in failed_files:
            print(f"  - {name}: {reason}")

    return extracted_rows, failed_files


if __name__ == "__main__":
    run_batch()
