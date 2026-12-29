# Field Specification

This file defines the 9 required header fields extracted from every invoice or delivery note in `documents/`, plus the optional repeating `line_items` list.

## Header Fields

| # | Field | Type | Required | Rule | When Absent |
|---|---|---|---|---|---|
| 1 | `document_type` | enum (`invoice` \| `delivery_note`) | Yes | Normalise variants (`tax invoice`, `bill` -> `invoice`; `delivery challan`, `packing slip` -> `delivery_note`). | Reject / retry once; if still missing, fail document validation. |
| 2 | `invoice_number` | string | No (delivery notes may omit) | Preserve exact characters including prefixes and hyphens (e.g. `INV-2024005`, `35382296`). Scored case-insensitively without stripping punctuation. | Store `null` in JSON and `MISSING` in CSV; queue for review if `document_type == "invoice"`. |
| 3 | `invoice_date` | ISO date (`YYYY-MM-DD`) | Yes | Issue/invoice date printed on the document. Convert US `MM/DD/YYYY` (e.g. `07/19/2016` -> `2016-07-19`) and named months to ISO format. | Reject / retry once. |
| 4 | `due_date` | ISO date (`YYYY-MM-DD`) | No | Payment due date as literally printed. Do **not** alter or drop a due date that is earlier than `invoice_date` (e.g. `d5.pdf`, `d7.pdf`); keep it and flag `due_date_before_invoice_date` for review. | Store `null` in JSON and `MISSING` in CSV. |
| 5 | `vendor_name` | string | Yes | Legal/trading name of the seller, supplier, or issuer (excluding street address and tax ID). | Reject / retry once. |
| 6 | `customer_name` | string | No | Buyer, bill-to, or client name (excluding street address and tax ID). | Store `null` in JSON and `MISSING` in CSV; queue for review. |
| 7 | `currency` | 3-letter ISO 4217 code | Yes | Normalise symbols (`$` -> `USD`, `€` -> `EUR`, `£` -> `GBP`, `₹` / `Rs.` -> `INR`). | Reject / retry once. |
| 8 | `tax_amount` | `Decimal` (2 dp) | No | Printed tax/VAT amount as a non-negative number. If `$0.00` is explicitly printed, store `0.00` (not `MISSING`). Parse both US (`1,754.75`) and European (`1 754,75` / `1.754,75`) formats. | Store `null` in JSON and `MISSING` in CSV; queue for review if `document_type == "invoice"`. |
| 9 | `total_amount` | `Decimal` (2 dp) | Yes | Final gross/total due as literally printed (non-negative). Do not recompute from subtotal + tax if the document has an arithmetic mismatch (e.g. `d6.pdf`). | Reject / retry once. |

## Repeating Line Items (nested JSON output)

Stored under `line_items` in `outputs/extracted_invoices.json` (kept out of the flat CSV used for header-field scoring).

| Field | Type | Required | Rule |
|---|---|---|---|
| `description` | string | Yes | Item or service description. |
| `quantity` | `Decimal` \| `null` | No | Numeric quantity (European comma decimals normalised). |
| `unit_price` | `Decimal` \| `null` | No | Unit/net price as printed. |
| `line_total` | `Decimal` \| `null` | No | Line total (gross or net worth as printed in the rightmost total column). |

If no line items are printed or legible, store `[]`.

## Confidence & Human Review Rules

- Every extracted document includes a `confidence` object with one float (`0.0` to `1.0`) per header field.
- For OCR inputs (`scanned_pdf`, `image`), effective confidence is `min(llm_confidence, ocr_mean_confidence)`.
- A field is written to `outputs/review_queue.csv` when any of these hold:
  - Effective confidence `< CONFIDENCE_THRESHOLD` (default `0.75`).
  - `due_date` is earlier than `invoice_date`.
  - `invoice_number` or `tax_amount` is missing on an `invoice`.
  - `customer_name` is missing.
