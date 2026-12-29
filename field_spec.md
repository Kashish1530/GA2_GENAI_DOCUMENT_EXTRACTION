# Field Spec (GA-2)
 
The 9 header fields extracted from every invoice or delivery note in `documents/`, plus nested `line_items` stored in JSON.

## Header Fields

- `document_type` (required): `"invoice"` or `"delivery_note"`. Map common variants (`tax invoice`, `bill` -> `invoice`; `delivery challan`, `packing slip` -> `delivery_note`). Retry once if missing.
- `invoice_number` (optional): Exact string with prefixes/hyphens kept (e.g. `INV-2024005`). Scored case-insensitively. Missing -> `null` / `MISSING`, flagged for review if `invoice`.
- `invoice_date` (required): Printed issue date as `YYYY-MM-DD`. Convert `MM/DD/YYYY` and named months to ISO. Retry once if invalid/missing.
- `due_date` (optional): Printed due date as `YYYY-MM-DD`. Keep literal values even if earlier than `invoice_date` (like `d5.pdf`, `d7.pdf`) and flag for review. Missing -> `null` / `MISSING`.
- `vendor_name` (required): Seller/issuer name without address or tax ID. Retry once if missing.
- `customer_name` (optional): Buyer/bill-to/client name without address or tax ID. Missing -> `null` / `MISSING`, flagged for review.
- `currency` (required): 3-letter ISO code (`$` -> `USD`, `€` -> `EUR`, `£` -> `GBP`, `₹` / `Rs.` -> `INR`). Retry once if invalid.
- `tax_amount` (optional): Non-negative `Decimal` (2 dp). Explicitly printed `$0.00` stays `0.00`, not `MISSING`. Parse US (`1,754.75`) and European (`1 754,75` / `1.754,75`) formats. Missing -> `null` / `MISSING`, flagged for review if `invoice`.
- `total_amount` (required): Non-negative final printed total (`Decimal`, 2 dp). Keep what's printed even if subtotal + tax doesn't add up (like `d6.pdf`). Retry once if invalid.

## Line Items (JSON only)

Saved under `line_items` in `outputs/extracted_invoices.json` (kept out of the flat CSV used for scoring):
- `description` (required string)
- `quantity`, `unit_price`, `line_total` (optional `Decimal`)

Use `[]` if there are no readable line items.

## Review Routing

Each doc carries a `0.0-1.0` confidence score per header field. For OCR inputs (`scanned_pdf`, `image`), effective confidence is `min(llm_confidence, ocr_mean_confidence)`.

A field goes to `outputs/review_queue.csv` when:
- effective confidence `< CONFIDENCE_THRESHOLD` (`0.75` default)
- `due_date < invoice_date`
- `invoice_number` or `tax_amount` is missing on an `invoice`
- `customer_name` is missing
