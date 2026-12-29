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

## Weakest Fields & Notes

- **Tesseract OCR verified**: Installed Tesseract v5.4.0 and verified `load_document` across all 30 files in `documents/` — 28 loaded (10 digital PDFs, 10 scanned PDFs with mean OCR confidence `0.90–0.94`, 8 photos with `0.92–0.95`), and 2 skipped (`error1.txt`, `error2.txt`).
- **Live extraction & scoring pending**: `GROQ_API_KEY` and `ground_truth.csv` are not yet present. Once both are added, run `python -m src.pipeline` and `python -m src.score`, then record the two lowest-scoring fields and explanations here.
- **Known data quirks observed in `documents/`**:
  - `d5.pdf` literally prints `Due Date: 2026-03-13` earlier than `Invoice Date: 2026-03-21`. Schema validation preserves the literal value, and `review_queue.csv` flags it as `due_date_before_invoice_date`.
  - Scanned PDFs (`s*.pdf`) and photos (`invoice_photo_*.jpg`) use European comma decimals with space thousands separators (for example `$ 1 754,75`), handled by `parse_decimal_amount`.
  - Scanned PDFs and photos use `MM/DD/YYYY` (`07/19/2016`, `12/19/2016`). The extraction prompt instructs the model to emit ISO `YYYY-MM-DD`; standalone `parse_flexible_date` defaults ambiguous slash dates to `DD/MM/YYYY` to match the existing scoring test case.
  - `error1.txt` and `error2.txt` are Python traceback logs and are logged, skipped, and reported at the end of the batch run.

## AI Assistance Disclosure

An AI coding assistant was used to plan the module layout, fix decimal/date edge cases found while inspecting `documents/`, write `loader.py`, `extractor.py`, `pipeline.py`, `score.py`, tests, and this README.
