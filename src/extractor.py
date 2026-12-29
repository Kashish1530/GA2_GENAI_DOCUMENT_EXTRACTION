import base64
from io import BytesIO
import json
from typing import Any, Optional

from openai import OpenAI
from PIL import Image
from pydantic import ValidationError

from src.config import GROQ_API_KEY, GROQ_BASE_URL, GROQ_MODEL, GROQ_VISION_MODEL
from src.loader import LoadedDocument
from src.schema import InvoiceExtraction

SYSTEM_PROMPT = """You extract structured fields from invoices and delivery notes.
Return ONLY a JSON object with these exact top-level keys:
- document_type: "invoice" or "delivery_note"
- invoice_number: string or null
- invoice_date: ISO date "YYYY-MM-DD" (required)
- due_date: ISO date "YYYY-MM-DD" or null
- vendor_name: seller/supplier company name (required)
- customer_name: buyer/bill-to/client company name or null
- currency: 3-letter ISO code such as "USD", "EUR", "GBP", "INR" (required)
- tax_amount: decimal number (e.g. 175.48) or null
- total_amount: decimal number (e.g. 1930.23) (required)
- line_items: list of objects, each with:
  - description: string
  - quantity: decimal number or null
  - unit_price: decimal number or null
  - line_total: decimal number or null
- confidence: object with float values from 0.0 to 1.0 for each of the 9 header fields above

Rules:
- Copy literal values from the document; do not guess absent fields, use null.
- Use [] for line_items if no line items are printed or legible.
- If a date is printed in MM/DD/YYYY (e.g. "07/19/2016"), convert it to "2016-07-19".
- If a due date looks earlier than the invoice date, still return the printed value.
- Convert European decimal format (e.g. "$ 1 754,75" or "1.754,75") to standard JSON numbers (1754.75).
- If tax is explicitly shown as "$0.00", return 0.0.
- Lower the confidence score for any field that is ambiguous, partially cut off, or noisy from OCR.
"""


class ExtractionError(Exception):
    """Raised when extraction fails validation after retrying once."""


def build_client() -> OpenAI:
    if not GROQ_API_KEY:
        raise RuntimeError(
            "GROQ_API_KEY is not set. Add it to your .env file (see .env.example)."
        )
    return OpenAI(api_key=GROQ_API_KEY, base_url=GROQ_BASE_URL, timeout=60.0)


def _encode_image_data_url(image: Image.Image, max_side: int = 1600) -> str:
    rgb = image.convert("RGB")
    if max(rgb.size) > max_side:
        rgb = rgb.copy()
        rgb.thumbnail((max_side, max_side))
    buf = BytesIO()
    rgb.save(buf, format="JPEG", quality=88)
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def _call_llm(client: OpenAI, model: str, messages: list[dict[str, Any]]) -> str:
    response = client.chat.completions.create(
        model=model,
        messages=messages,
        response_format={"type": "json_object"},
        temperature=0,
    )
    content = response.choices[0].message.content
    if not content:
        raise ExtractionError("Model returned an empty response")
    return content


def _run_with_retry(
    client: OpenAI,
    model: str,
    messages: list[dict[str, Any]],
    filename: str,
) -> InvoiceExtraction:
    last_error: Optional[Exception] = None
    # One initial attempt plus one corrective retry on invalid JSON or schema mismatch.
    for attempt in range(2):
        raw_output = _call_llm(client, model, messages)
        try:
            payload = json.loads(raw_output)
            return InvoiceExtraction.model_validate(payload)
        except (json.JSONDecodeError, ValidationError) as exc:
            last_error = exc
            if attempt == 0:
                messages.append({"role": "assistant", "content": raw_output})
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            "Your previous output failed validation:\n"
                            f"{exc}\n\n"
                            "Return a corrected JSON object that satisfies the schema."
                        ),
                    }
                )

    raise ExtractionError(f"Validation failed after retry for {filename}: {last_error}")


def extract_invoice(
    document: LoadedDocument,
    client: Optional[OpenAI] = None,
) -> InvoiceExtraction:
    active_client = client or build_client()
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": f"Filename: {document.filename}\n\nDocument text:\n{document.text}",
        },
    ]
    return _run_with_retry(active_client, GROQ_MODEL, messages, document.filename)


def extract_invoice_vision(
    image: Image.Image,
    filename: str,
    client: Optional[OpenAI] = None,
) -> InvoiceExtraction:
    active_client = client or build_client()
    data_url = _encode_image_data_url(image)
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": f"Extract all fields and line items from this document ({filename}).",
                },
                {"type": "image_url", "image_url": {"url": data_url}},
            ],
        },
    ]
    return _run_with_retry(active_client, GROQ_VISION_MODEL, messages, filename)
