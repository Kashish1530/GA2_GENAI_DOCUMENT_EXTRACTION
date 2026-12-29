from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import re
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from src.config import MISSING_MARKER

INVOICE_FIELDS = [
    "document_type",
    "invoice_number",
    "invoice_date",
    "due_date",
    "vendor_name",
    "customer_name",
    "currency",
    "tax_amount",
    "total_amount",
]

DATE_FORMATS = (
    "%Y-%m-%d",
    "%d/%m/%Y",
    "%m/%d/%Y",
    "%d-%m-%Y",
    "%Y/%m/%d",
    "%d %b %Y",
    "%d %B %Y",
    "%b %d, %Y",
    "%B %d, %Y",
)

CURRENCY_SYMBOLS = {
    "$": "USD",
    "₹": "INR",
    "€": "EUR",
    "£": "GBP",
    "¥": "JPY",
}


def parse_flexible_date(raw: object) -> Optional[date]:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw

    text = str(raw).strip()
    if not text or text.upper() == MISSING_MARKER:
        return None

    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Unrecognized date format: {raw!r}")
   

def parse_decimal_amount(raw: object) -> Optional[Decimal]:
    if raw is None:
        return None
    if isinstance(raw, Decimal):
        if not raw.is_finite():
            raise ValueError(f"Invalid monetary amount: {raw!r}")
        return raw.quantize(Decimal("0.01"))
    if isinstance(raw, (int, float)):
        return Decimal(str(raw)).quantize(Decimal("0.01"))

    text = str(raw).strip()
    if not text or text.upper() == MISSING_MARKER:
        return None

    # Handle both US ("1,754.75") and European ("1 754,75" / "1.754,75") formats.
    cleaned = re.sub(r"[^\d.,\-]", "", text)
    if not cleaned or cleaned in {"-", ".", ","}:
        raise ValueError(f"Invalid monetary amount: {raw!r}")

    if "," in cleaned and "." in cleaned:
        decimal_sep = "," if cleaned.rfind(",") > cleaned.rfind(".") else "."
        thousands_sep = "." if decimal_sep == "," else ","
        cleaned = cleaned.replace(thousands_sep, "").replace(decimal_sep, ".")
    elif "," in cleaned:
        if cleaned.count(",") == 1 and len(cleaned.split(",")[1]) in (1, 2):
            cleaned = cleaned.replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif cleaned.count(".") > 1:
        head, tail = cleaned.rsplit(".", 1)
        cleaned = head.replace(".", "") + "." + tail

    try:
        amount = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid monetary amount: {raw!r}") from exc
    if not amount.is_finite():
        raise ValueError(f"Invalid monetary amount: {raw!r}")
    return amount.quantize(Decimal("0.01"))


class FieldConfidence(BaseModel):
    document_type: float = Field(ge=0.0, le=1.0)
    invoice_number: float = Field(ge=0.0, le=1.0)
    invoice_date: float = Field(ge=0.0, le=1.0)
    due_date: float = Field(ge=0.0, le=1.0)
    vendor_name: float = Field(ge=0.0, le=1.0)
    customer_name: float = Field(ge=0.0, le=1.0)
    currency: float = Field(ge=0.0, le=1.0)
    tax_amount: float = Field(ge=0.0, le=1.0)
    total_amount: float = Field(ge=0.0, le=1.0)


class LineItem(BaseModel):
    description: str = Field(min_length=1)
    quantity: Optional[Decimal] = None
    unit_price: Optional[Decimal] = None
    line_total: Optional[Decimal] = None

    @field_validator("description", mode="before")
    @classmethod
    def clean_description(cls, value: object) -> str:
        text = str(value).strip() if value is not None else ""
        if not text:
            raise ValueError("line item description cannot be empty")
        return text

    @field_validator("quantity", "unit_price", "line_total", mode="before")
    @classmethod
    def validate_item_numbers(cls, value: object) -> Optional[Decimal]:
        return parse_decimal_amount(value)


class InvoiceExtraction(BaseModel):
    document_type: Literal["invoice", "delivery_note"]
    invoice_number: Optional[str] = None
    invoice_date: date
    due_date: Optional[date] = None
    vendor_name: str = Field(min_length=1)
    customer_name: Optional[str] = None
    currency: str = Field(min_length=3, max_length=3)
    tax_amount: Optional[Decimal] = None
    total_amount: Decimal
    line_items: list[LineItem] = Field(default_factory=list)
    confidence: FieldConfidence

    @field_validator("document_type", mode="before")
    @classmethod
    def normalize_doc_type(cls, value: object) -> str:
        text = str(value).strip().lower().replace(" ", "_").replace("-", "_")
        if text in {"invoice", "tax_invoice", "bill"}:
            return "invoice"
        if text in {"delivery_note", "delivery_challan", "packing_slip"}:
            return "delivery_note"
        return text

    @field_validator("invoice_number", "vendor_name", "customer_name", mode="before")
    @classmethod
    def clean_optional_string(cls, value: object) -> Optional[str]:
        if value is None:
            return None
        text = str(value).strip()
        if not text or text.upper() == MISSING_MARKER:
            return None
        return text

    @field_validator("invoice_date", "due_date", mode="before")
    @classmethod
    def validate_dates(cls, value: object) -> Optional[date]:
        return parse_flexible_date(value)

    @field_validator("currency", mode="before")
    @classmethod
    def normalize_currency(cls, value: object) -> str:
        if value is None:
            raise ValueError("Currency is required")
        text = str(value).strip().upper()
        if text in CURRENCY_SYMBOLS:
            return CURRENCY_SYMBOLS[text]
        if text == "RS" or text == "RS.":
            return "INR"
        if not re.fullmatch(r"[A-Z]{3}", text):
            raise ValueError(f"Currency must be a 3-letter ISO code, got {value!r}")
        return text

    @field_validator("tax_amount", "total_amount", mode="before")
    @classmethod
    def validate_amounts(cls, value: object) -> Optional[Decimal]:
        return parse_decimal_amount(value)

    @model_validator(mode="after")
    def check_logical_consistency(self) -> "InvoiceExtraction":
        if self.total_amount < Decimal("0.00"):
            raise ValueError("total_amount cannot be negative")
        if self.tax_amount is not None and self.tax_amount < Decimal("0.00"):
            raise ValueError("tax_amount cannot be negative")
        # due_date < invoice_date occurs on source docs (e.g. d5.pdf);
        # keep the literal value and route it to human review instead.
        return self

    def to_csv_row(self, filename: str) -> dict[str, str]:
        row: dict[str, str] = {"filename": filename}
        for field_name in INVOICE_FIELDS:
            val = getattr(self, field_name)
            if val is None:
                row[field_name] = MISSING_MARKER
            elif isinstance(val, date):
                row[field_name] = val.isoformat()
            elif isinstance(val, Decimal):
                row[field_name] = f"{val:.2f}"
            else:
                row[field_name] = str(val)
        return row

    def to_json_record(
        self,
        filename: str,
        source_type: str,
        ocr_mean_confidence: Optional[float] = None,
    ) -> dict[str, object]:
        data = self.model_dump(mode="json")
        return {
            "filename": filename,
            "source_type": source_type,
            "ocr_mean_confidence": (
                round(ocr_mean_confidence, 4) if ocr_mean_confidence is not None else None
            ),
            **data,
        }
