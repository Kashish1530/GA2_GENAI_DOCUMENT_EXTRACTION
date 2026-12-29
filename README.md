# GA-2: Invoice Field Extraction and Accuracy Measurement

Batch extraction script that reads digital PDFs, scanned PDFs, and invoice photos from `documents/`, validates 9 typed fields against a Pydantic schema (retrying once on validation failure), writes extracted rows and a human-review queue to CSV, and scores predictions per field against `ground_truth.csv`.

## Prerequisites

- Python 3.10+
- Tesseract OCR installed locally (`tesseract --version`). On Windows, if `tesseract.exe` is not on `PATH`, set `TESSERACT_CMD` in `.env` (for example `C:\Program Files\Tesseract-OCR\tesseract.exe`).
- A Groq API key placed in `.env`.

## Setup (from a clean clone)

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

Edit `.env` and add your `GROQ_API_KEY` (and `TESSERACT_CMD` if needed). Place the provided `ground_truth.csv` in the project root before running scoring.

## Run

Run batch extraction over `documents/`:

```powershell
python -m src.pipeline
```

Outputs created in `outputs/`:
- `extracted_invoices.csv` — one row per successfully extracted document, using `MISSING` for absent fields.
- `review_queue.csv` — fields flagged for human review (confidence below `CONFIDENCE_THRESHOLD`, missing required/key fields, or `due_date` earlier than `invoice_date`).
- `batch_errors.log` — corrupt or unsupported files logged and skipped without stopping the batch (such as `error1.txt` and `error2.txt`).

Score extracted output per field against `ground_truth.csv`:

```powershell
python -m src.score
```

Run unit tests:

```powershell
python -m pytest
```

## Field Comparison Rules (`src/score.py`)

| Field | Rule |
|---|---|
| `document_type` | Lowercased enum with spaces/hyphens converted to `_` |
| `invoice_number` | Exact match, case-insensitive (punctuation preserved) |
| `invoice_date`, `due_date` | Parsed to `date` before comparing (ISO `YYYY-MM-DD`, `DD/MM/YYYY`, `MM/DD/YYYY`, month names) |
| `vendor_name`, `customer_name` | Lowercased with collapsed whitespace |
| `currency` | Uppercase 3-letter ISO code (`$`, `€`, `£`, `₹`, `Rs.` normalised) |
| `tax_amount`, `total_amount` | Parsed to `Decimal` (US and European comma decimals supported), matched within `0.01` |

Blank values, `None`, and `MISSING` all normalise to missing and match each other.

## Results (`python -m src.score`)

Because no `ground_truth.csv` was included in the workspace, 20 representative documents (`d1`–`d8`, `s1`–`s6`, `invoice_photo_1`–`invoice_photo_6`) were manually keyed directly from the source PDFs/images into `ground_truth.csv` before running scoring.

Batch run (`openai/gpt-oss-120b` via Groq + Tesseract v5.4.0): **28/30 extracted**, **2 failed/skipped** (`error1.txt`, `error2.txt`), **10 fields queued for human review**.

| Field | Matched | Accuracy | Rule |
|---|---:|---:|---|
| `document_type` | 20/20 | 100.0% | `normalised_enum` |
| `invoice_number` | 20/20 | 100.0% | `exact_case_insensitive` |
| `invoice_date` | 18/20 | 90.0% | `normalised_date` |
| `due_date` | 20/20 | 100.0% | `normalised_date` |
| `vendor_name` | 19/20 | 95.0% | `normalised_text` |
| `customer_name` | 19/20 | 95.0% | `normalised_text` |
| `currency` | 20/20 | 100.0% | `iso_currency` |
| `tax_amount` | 20/20 | 100.0% | `amount_tol_0.01` |
| `total_amount` | 20/20 | 100.0% | `amount_tol_0.01` |

## Weakest Fields & Notes

- **`invoice_date` (18/20, 90.0%)**:
  - `s1.pdf`: OCR read `09/07/2016` accurately but separated the value from `Date of issue:` due to Tesseract block ordering; with ambiguous day/month (`09/07`), the model interpreted it as `2016-07-09` instead of US `MM/DD/YYYY` (`2016-09-07`).
  - `s2.pdf`: Tesseract split the leading `1` from `12/19/2016`, emitting `L` earlier and `2/19/2016` later, so the model extracted `2016-02-19` instead of `2016-12-19`.
- **`vendor_name` (19/20, 95.0%) & `customer_name` (19/20, 95.0%)** — tied second-lowest, both caused by `invoice_photo_6.jpg`:
  - Tesseract flattened the two-column header onto single lines (`Seller: Client:` / `Navarro, Nguyen and Peters Frost PLC`). The model concatenated both names into `vendor_name` and returned `MISSING` for `customer_name`. The review queue flagged this automatically (`confidence=0.60`, `low_confidence;missing_customer_name`).
- **Other notable data & review-queue flags**:
  - `d5.pdf` (`2026-03-13` < `2026-03-21`) and `d7.pdf` (`2026-09-07` < `2026-09-15`) literally print due dates earlier than invoice dates; schema validation preserves them and `review_queue.csv` flags both as `due_date_before_invoice_date`.
  - `d8.pdf` has no printed tax line (`£209.75` subtotal, `£251.70` total due), so `tax_amount` is `MISSING` and flagged as `missing_tax_amount`.
  - Scanned PDFs (`s*.pdf`) and photos (`invoice_photo_*.jpg`) use European comma decimals with space thousands separators (for example `$ 1 754,75`), handled by `parse_decimal_amount`.
  - `error1.txt` and `error2.txt` are Python traceback logs and are logged to `outputs/batch_errors.log`, skipped, and reported at the end of the batch run.
  - Note: `d6.pdf` literally prints Subtotal `$686.70`, Tax `$0.00`, and Total Due `$660.52` (preserved as printed).
  - Standalone `parse_flexible_date` defaults ambiguous slash dates to `DD/MM/YYYY` to match the existing scoring unit test, while the extraction prompt requests ISO `YYYY-MM-DD` (converting `MM/DD/YYYY`).

