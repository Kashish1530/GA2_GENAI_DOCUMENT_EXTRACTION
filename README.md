# GA-2 Invoice Extraction

Reads PDFs and photos from `documents/`, extracts 9 typed header fields (see `field_spec.md`) plus nested `line_items`, writes CSV + JSON + a human-review queue, and scores predictions per field against `ground_truth.csv`.

Also includes a Text+OCR vs vision comparison script (`src/compare.py`) and a small Streamlit review app (`app.py`).

## Setup

Needs Python 3.10+, Tesseract OCR (`tesseract --version`), and a Groq API key. On Windows, if Tesseract isn't on `PATH`, set `TESSERACT_CMD` in `.env`.

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

Put your `GROQ_API_KEY` in `.env`. Make sure `ground_truth.csv` is in the project root before scoring.

## Running

```powershell
python -m src.pipeline      # batch extract documents/ -> outputs/
python -m src.score         # per-field accuracy vs ground_truth.csv
python -m src.compare       # Text+OCR (gpt-oss-120b) vs vision (qwen3.8-27b)
streamlit run app.py        # side-by-side review UI
python -m pytest            # unit tests (use python -m so src imports cleanly)
```

Outputs in `outputs/`:
- `extracted_invoices.csv` - 9 header fields per extracted doc (`MISSING` when absent)
- `extracted_invoices.json` - header fields, nested `line_items`, OCR confidence, per-field confidence
- `review_queue.csv` - low-confidence or anomalous fields for human review
- `batch_errors.log` - unsupported, corrupt, or unreadable files skipped during the batch

## Scoring Rules (`src/score.py`)

- `document_type`: lowercased enum, spaces/hyphens -> `_`
- `invoice_number`: exact match, case-insensitive (punctuation kept)
- `invoice_date`, `due_date`: parsed to `date` before comparing
- `vendor_name`, `customer_name`: lowercased, extra whitespace collapsed
- `currency`: 3-letter ISO code (`$`, `€`, `£`, `₹`, `Rs.` normalised)
- `tax_amount`, `total_amount`: `Decimal` (US and European comma decimals), matched within `0.01`
- blank, `None`, and `MISSING` all count as missing and match each other

## Results

`ground_truth.csv` wasn't included in the starter folder, so I keyed 21 docs by hand from the source files (`d1`-`d8`, `s1`-`s6`, `invoice_photo_1`-`invoice_photo_6`, `delivery_note_1.pdf`) before scoring.

Batch run (`openai/gpt-oss-120b` + Tesseract 5.4.0): 29/32 extracted, 3 skipped (`error1.txt`, `error2.txt`, blurred `error3.png`), 14 fields flagged in `review_queue.csv`.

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

- `invoice_date` (18/21, 85.7% on both):
  - Text+OCR flipped `s1.pdf` (`09/07/2016` -> `2016-07-09`) and `s4.pdf` (`05/11/2021` -> `2021-11-05`) because `MM/DD/YYYY` is ambiguous, and misread `s2.pdf` (`2016-02-19`) because Tesseract split the leading `1` off `12/19/2016`.
  - Vision got `s2.pdf` right, but still flipped `s1.pdf`, `s3.pdf` (`04/06/2012`), and `s4.pdf`.
- `vendor_name` and `customer_name` (20/21, 95.2% on Text+OCR; 21/21 on Vision):
  - On `invoice_photo_6.jpg`, Tesseract flattened the two-column header onto one line (`Navarro, Nguyen and Peters Frost PLC`), so the text model put both in `vendor_name` and left `customer_name` as `MISSING` (flagged in `review_queue.csv`). Vision read the two columns cleanly.
- `error3.png`: heavily blurred and cropped at the bottom. Tesseract only pulled 16 garbled chars (mean confidence `0.32`), so `loader.py` skipped it and logged it. When spot-checked with the vision model directly, it returned `1000108`, `due_date=2020-05-15`, `currency=USD`, `total_amount=12000.00` at `0.95` confidence - good reminder that vision models stay overconfident on bad scans while OCR confidence gates them well.
- Weird source data kept as printed: `d5.pdf` and `d7.pdf` have `due_date < invoice_date` (flagged in review queue), `d6.pdf` total doesn't match subtotal + tax, `d8.pdf` has no tax line (flagged `missing_tax_amount`). Scanned PDFs/photos use European comma decimals (`$ 1 754,75`), handled in `parse_decimal_amount`.
- `error1.txt` and `error2.txt` are Python traceback text files and get skipped cleanly.
- `parse_flexible_date` defaults ambiguous slash dates to `DD/MM/YYYY` to match the unit test, while the extraction prompt asks for ISO `YYYY-MM-DD` (converting `MM/DD/YYYY`).

## AI Use Note

Used an AI coding assistant for boilerplate, debugging OCR/decimal edge cases, the vision comparison script, the Streamlit review page, tests, and drafting docs.
