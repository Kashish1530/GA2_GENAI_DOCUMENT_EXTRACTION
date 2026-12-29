import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

ROOT_DIR = Path(__file__).resolve().parent.parent
DOCUMENTS_DIR = ROOT_DIR / "documents"
GROUND_TRUTH_PATH = ROOT_DIR / "ground_truth.csv"
OUTPUTS_DIR = ROOT_DIR / "outputs"

EXTRACTED_CSV_PATH = OUTPUTS_DIR / "extracted_invoices.csv"
REVIEW_QUEUE_PATH = OUTPUTS_DIR / "review_queue.csv"
BATCH_ERROR_LOG_PATH = OUTPUTS_DIR / "batch_errors.log"

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_BASE_URL = os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1")
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
TESSERACT_CMD = os.getenv("TESSERACT_CMD", "")

CONFIDENCE_THRESHOLD = float(os.getenv("CONFIDENCE_THRESHOLD", "0.75"))
MIN_DIGITAL_TEXT_CHARS = 40
MISSING_MARKER = "MISSING"

SUPPORTED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp"}
