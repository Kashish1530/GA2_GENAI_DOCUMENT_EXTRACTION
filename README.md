# GA-2: Invoice Field Extraction and Accuracy Measurement

Batch extraction script that reads digital PDFs, scanned PDFs, and invoice photos from `documents/`, validates 9 typed header fields (defined in [field_spec.md](field_spec.md)) plus nested repeating `line_items` against a Pydantic schema (retrying once on validation failure), writes flat CSV, nested JSON, and a human-review queue, scores predictions per field against `ground_truth.csv`, compares Text+OCR against a vision model, and includes a Streamlit review app.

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
- `extracted_invoices.csv` — one row per successfully extracted document (9 header fields), using `MISSING` for absent fields.
- `extracted_invoices.json` — full structured output including nested `line_items`, `source_type`, `ocr_mean_confidence`, and per-field confidence.
- `review_queue.csv` — fields flagged for human review (confidence below `CONFIDENCE_THRESHOLD`, missing required/key fields, or `due_date` earlier than `invoice_date`).
- `batch_errors.log` — corrupt, unsupported, or unreadable files logged and skipped without stopping the batch (`error1.txt`, `error2.txt`, `error3.png`).

Score extracted output per field against `ground_truth.csv`:

```powershell
python -m src.score
```

Compare a vision model (`qwen/qwen3.8-27b`) reading page images directly against Text+OCR (`openai/gpt-oss-120b` + Tesseract):

```powershell
python -m src.compare
```

Launch the Streamlit side-by-side review app:

```powershell
streamlit run app.py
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

## Results (`python -m src.score` & `python -m src.compare`)

Because no `ground_truth.csv` was included in the workspace, 21 representative documents (`d1`–`d8`, `s1`–`s6`, `invoice_photo_1`–`invoice_photo_6`, and `delivery_note_1.pdf`) were manually keyed directly from the source PDFs/images into `ground_truth.csv` before running scoring.

Latest batch run (Text+OCR: `openai/gpt-oss-120b` via Groq + Tesseract v5.4.0): **29/32 extracted**, **3 failed/skipped** (`error1.txt`, `error2.txt`, and blurred `error3.png`), **14 fields queued for human review**.

| Field | Text+OCR | Vision (`qwen/qwen3.8-27b`) | Delta | Rule |
|---|---:|---:|---:|---|
| `document_type` | 21/21 (100.0%) | 21/21 (100.0%) | +0.0% | `normalised_enum` |
| `invoice_number` | 21/21 (100.0%) | 21/21 (100.0%) | +0.0% | `exact_case_insensitive` |
| `invoice_date` | 18/21 (85.7%) | 18/21 (85.7%) | +0.0% | `normalised_date` |
| `due_date` | 21/21 (100.0%) | 21/21 (100.0%) | +0.0% | `normalised_date` |
| `vendor_name` | 20/21 (95.2%) | 21/21 (100.0%) | +4.8% | `normalised_text` |
| `customer_name` | 20/21 (95.2%) | 21/21 (100.0%) | +4.8% | `normalised_text` |
| `currency` | 21/21 (100.0%) | 21/21 (100.0%) | +0.0% | `iso_currency` |
| `tax_amount` | 21/21 (100.0%) | 21/21 (100.0%) | +0.0% | `amount_tol_0.01` |
| `total_amount` | 21/21 (100.0%) | 21/21 (100.0%) | +0.0% | `amount_tol_0.01` |

## Weakest Fields & Notes

- **`invoice_date` (18/21, 85.7% on both Text+OCR and Vision)**:
  - Text+OCR missed `s1.pdf` (`09/07/2016` -> `2016-07-09`), `s2.pdf` (Tesseract split the leading `1` off `12/19/2016`, emitting `L` earlier and `2/19/2016` later -> `2016-02-19`), and `s4.pdf` (`05/11/2021` -> `2021-11-05`).
  - Vision fixed the OCR digit drop on `s2.pdf` (`2016-12-19`) but still flipped ambiguous `MM/DD/YYYY` dates on `s1.pdf`, `s3.pdf` (`04/06/2012` -> `2012-06-04`), and `s4.pdf`.
- **`vendor_name` & `customer_name` (20/21, 95.2% on Text+OCR; 21/21 on Vision)**:
  - On `invoice_photo_6.jpg`, Tesseract flattened the two-column header onto single lines (`Seller: Client:` / `Navarro, Nguyen and Peters Frost PLC`), so Text+OCR concatenated both into `vendor_name` and left `customer_name` as `MISSING` (flagged in `review_queue.csv`). Vision read the columns visually and got both right.
- **New blurred PNG test (`error3.png`)**:
  - Tesseract extracted only 16 garbled characters (`mean confidence 0.32`), so `loader.py` cleanly rejected and logged it to `outputs/batch_errors.log`.
  - Spot-testing `error3.png` with the vision model returned `invoice_number=1000108`, `due_date=2020-05-15`, `currency=USD`, `total_amount=12000.00` with self-reported confidence `0.95` despite heavy blur and a cropped total section — showing that vision models can stay overconfident on degraded scans, while OCR confidence reliably gates unreadable files.
- **Other notable data & review-queue flags**:
  - `d5.pdf` (`2026-03-13` < `2026-03-21`) and `d7.pdf` (`2026-09-07` < `2026-09-15`) literally print due dates earlier than invoice dates; schema validation preserves them and `review_queue.csv` flags both as `due_date_before_invoice_date`.
  - `d8.pdf` has no printed tax line (`£209.75` subtotal, `£251.70` total due), so `tax_amount` is `MISSING` and flagged as `missing_tax_amount`.
  - Scanned PDFs (`s*.pdf`) and photos (`invoice_photo_*.jpg`) use European comma decimals with space thousands separators (for example `$ 1 754,75`), handled by `parse_decimal_amount` on both header amounts and `line_items`.
  - `d6.pdf` literally prints Subtotal `$686.70`, Tax `$0.00`, and Total Due `$660.52` (preserved as printed).
  - `error1.txt` and `error2.txt` are Python traceback logs and are logged to `outputs/batch_errors.log`, skipped, and reported at the end of the batch run.
  - Standalone `parse_flexible_date` defaults ambiguous slash dates to `DD/MM/YYYY` to match the existing scoring unit test, while the extraction prompt requests ISO `YYYY-MM-DD` (converting `MM/DD/YYYY`).

