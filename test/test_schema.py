from datetime import date
from decimal import Decimal
import json
from pathlib import Path
from types import SimpleNamespace

from PIL import Image
import pytest
from pydantic import ValidationError

from src.extractor import ExtractionError, extract_invoice, extract_invoice_vision
from src.loader import DocumentLoadError, LoadedDocument, load_document
from src.pipeline import build_review_items
from src.schema import InvoiceExtraction, parse_decimal_amount, parse_flexible_date


def _valid_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "document_type": "invoice",
        "invoice_number": "INV-2024005",
        "invoice_date": "2026-08-21",
        "due_date": None,
        "vendor_name": "Brightline Consulting Group",
        "customer_name": "Harlow & Finch LLC",
        "currency": "$",
        "tax_amount": "0.00",
        "total_amount": "1828.44",
        "confidence": {
            "document_type": 0.99,
            "invoice_number": 0.98,
            "invoice_date": 0.98,
            "due_date": 0.0,
            "vendor_name": 0.97,
            "customer_name": 0.96,
            "currency": 0.99,
            "tax_amount": 0.95,
            "total_amount": 0.99,
        },
    }
    payload.update(overrides)
    return payload


def test_parse_decimal_amount_handles_us_and_european_formats() -> None:
    assert parse_decimal_amount("$1,250.50") == Decimal("1250.50")
    assert parse_decimal_amount("$ 1 754,75") == Decimal("1754.75")
    assert parse_decimal_amount("1.754,75") == Decimal("1754.75")
    assert parse_decimal_amount("175,48") == Decimal("175.48")
    assert parse_decimal_amount("1,250") == Decimal("1250.00")
    assert parse_decimal_amount("MISSING") is None


def test_parse_flexible_date_formats() -> None:
    assert parse_flexible_date("2026-08-21") == date(2026, 8, 21)
    assert parse_flexible_date("07/19/2016") == date(2016, 7, 19)
    assert parse_flexible_date("01/03/2026") == date(2026, 3, 1)
    assert parse_flexible_date("MISSING") is None
    with pytest.raises(ValueError):
        parse_flexible_date("not-a-date")


def test_schema_normalises_types_and_formats_csv_row() -> None:
    record = InvoiceExtraction.model_validate(_valid_payload())
    assert record.currency == "USD"
    assert record.invoice_date == date(2026, 8, 21)
    assert record.total_amount == Decimal("1828.44")

    row = record.to_csv_row("d1.pdf")
    assert row["filename"] == "d1.pdf"
    assert row["due_date"] == "MISSING"
    assert row["total_amount"] == "1828.44"


def test_schema_rejects_negative_amounts_and_bad_currency() -> None:
    with pytest.raises(ValidationError):
        InvoiceExtraction.model_validate(_valid_payload(total_amount="-10.00"))
    with pytest.raises(ValidationError):
        InvoiceExtraction.model_validate(_valid_payload(currency="DOLLARS"))


def test_due_date_before_invoice_date_is_preserved_and_flagged() -> None:
    record = InvoiceExtraction.model_validate(
        _valid_payload(
            invoice_date="2026-03-21",
            due_date="2026-03-13",
            confidence={**_valid_payload()["confidence"], "due_date": 0.95},  # type: ignore[dict-item]
        )
    )
    assert record.due_date == date(2026, 3, 13)
    items = build_review_items("d5.pdf", record, "digital_pdf", threshold=0.75)
    due_item = next(item for item in items if item["field_name"] == "due_date")
    assert "due_date_before_invoice_date" in due_item["reason"]


def test_low_ocr_confidence_flags_fields_for_review() -> None:
    record = InvoiceExtraction.model_validate(_valid_payload())
    items = build_review_items(
        "s1.pdf",
        record,
        "scanned_pdf",
        ocr_mean_confidence=0.60,
        threshold=0.75,
    )
    assert len(items) == 9
    assert all("low_confidence" in item["reason"] for item in items)


def test_load_document_rejects_unsupported_and_empty_files(tmp_path: Path) -> None:
    bad_ext = tmp_path / "error1.txt"
    bad_ext.write_text("traceback", encoding="utf-8")
    with pytest.raises(DocumentLoadError, match="Unsupported file extension"):
        load_document(bad_ext)

    empty_pdf = tmp_path / "empty.pdf"
    empty_pdf.write_bytes(b"")
    with pytest.raises(DocumentLoadError, match="empty"):
        load_document(empty_pdf)


class _StubCompletions:
    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)
        self.calls = 0

    def create(self, **_: object) -> SimpleNamespace:
        content = self._responses[self.calls]
        self.calls += 1
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
        )


def _stub_client(responses: list[str]) -> SimpleNamespace:
    completions = _StubCompletions(responses)
    return SimpleNamespace(chat=SimpleNamespace(completions=completions))


def test_extract_invoice_retries_once_on_validation_failure() -> None:
    bad_json = json.dumps(_valid_payload(total_amount="not-a-number"))
    good_json = json.dumps(_valid_payload())
    client = _stub_client([bad_json, good_json])
    doc = LoadedDocument(
        path=Path("d1.pdf"),
        filename="d1.pdf",
        source_type="digital_pdf",
        text="Invoice text",
    )

    result = extract_invoice(doc, client=client)  # type: ignore[arg-type]
    assert result.total_amount == Decimal("1828.44")
    assert client.chat.completions.calls == 2


def test_extract_invoice_raises_after_second_failure() -> None:
    bad_json = json.dumps(_valid_payload(currency="XX"))
    client = _stub_client([bad_json, bad_json])
    doc = LoadedDocument(
        path=Path("d1.pdf"),
        filename="d1.pdf",
        source_type="digital_pdf",
        text="Invoice text",
    )

    with pytest.raises(ExtractionError):
        extract_invoice(doc, client=client)  # type: ignore[arg-type]
    assert client.chat.completions.calls == 2


def test_line_items_parse_european_decimals_and_serialize_json() -> None:
    record = InvoiceExtraction.model_validate(
        _valid_payload(
            line_items=[
                {
                    "description": "Gameboy Pocket",
                    "quantity": "3,00",
                    "unit_price": "85,00",
                    "line_total": "280,50",
                }
            ]
        )
    )
    assert len(record.line_items) == 1
    assert record.line_items[0].quantity == Decimal("3.00")
    assert record.line_items[0].line_total == Decimal("280.50")

    json_row = record.to_json_record("s1.pdf", "scanned_pdf", 0.91)
    assert json_row["filename"] == "s1.pdf"
    assert json_row["line_items"][0]["description"] == "Gameboy Pocket"  # type: ignore[index]


def test_extract_invoice_vision_returns_validated_record() -> None:
    good_json = json.dumps(_valid_payload())
    client = _stub_client([good_json])
    img = Image.new("RGB", (64, 64), color="white")

    result = extract_invoice_vision(img, "s1.pdf", client=client)  # type: ignore[arg-type]
    assert result.invoice_number == "INV-2024005"
    assert client.chat.completions.calls == 1
