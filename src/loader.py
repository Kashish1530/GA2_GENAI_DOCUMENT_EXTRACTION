from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Optional

from PIL import Image, ImageOps, UnidentifiedImageError
from pypdf import PdfReader
from pypdf.errors import PdfReadError
import pypdfium2 as pdfium
import pytesseract
from pytesseract import Output, TesseractNotFoundError

from src.config import MIN_DIGITAL_TEXT_CHARS, SUPPORTED_EXTENSIONS, TESSERACT_CMD

SourceType = Literal["digital_pdf", "scanned_pdf", "image"]


class DocumentLoadError(Exception):
    """Raised when a document cannot be read, parsed, or OCR'd."""


@dataclass(frozen=True)
class LoadedDocument:
    path: Path
    filename: str
    source_type: SourceType
    text: str
    ocr_mean_confidence: Optional[float] = None


def discover_documents(documents_dir: Path) -> list[Path]:
    if not documents_dir.is_dir():
        raise FileNotFoundError(f"Documents directory not found: {documents_dir}")
    return sorted(p for p in documents_dir.iterdir() if p.is_file())


def _ocr_image(image: Image.Image) -> tuple[str, Optional[float]]:
    if TESSERACT_CMD:
        pytesseract.pytesseract.tesseract_cmd = TESSERACT_CMD

    prepared = ImageOps.exif_transpose(image).convert("L")
    try:
        data = pytesseract.image_to_data(prepared, output_type=Output.DICT)
    except TesseractNotFoundError as exc:
        raise DocumentLoadError(
            "Tesseract executable not found. Install Tesseract OCR or set TESSERACT_CMD in .env."
        ) from exc

    lines: dict[tuple[int, int, int], list[str]] = {}
    confidences: list[float] = []
    block_nums = data.get("block_num", [])
    par_nums = data.get("par_num", [])
    line_nums = data.get("line_num", [])
    for idx, (raw_word, raw_conf) in enumerate(
        zip(data.get("text", []), data.get("conf", []))
    ):
        word = raw_word.strip()
        if not word:
            continue
        key = (
            block_nums[idx] if idx < len(block_nums) else 0,
            par_nums[idx] if idx < len(par_nums) else 0,
            line_nums[idx] if idx < len(line_nums) else 0,
        )
        lines.setdefault(key, []).append(word)
        try:
            conf = float(raw_conf)
        except (TypeError, ValueError):
            continue
        if conf >= 0:
            confidences.append(conf / 100.0)

    text = "\n".join(" ".join(words) for words in lines.values()).strip()
    mean_conf = sum(confidences) / len(confidences) if confidences else None
    return text, mean_conf


def _load_pdf(path: Path) -> LoadedDocument:
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            raise DocumentLoadError("PDF is encrypted")
        digital_pages = [page.extract_text() or "" for page in reader.pages]
    except PdfReadError as exc:
        raise DocumentLoadError(f"Corrupt or unreadable PDF: {exc}") from exc

    digital_text = "\n\n".join(p.strip() for p in digital_pages if p.strip()).strip()
    if len(digital_text) >= MIN_DIGITAL_TEXT_CHARS:
        return LoadedDocument(
            path=path,
            filename=path.name,
            source_type="digital_pdf",
            text=digital_text,
        )

    # Fall back to rendering pages and running OCR for scanned/image-only PDFs.
    try:
        pdf_doc = pdfium.PdfDocument(str(path))
    except Exception as exc:
        raise DocumentLoadError(f"Failed to render PDF for OCR: {exc}") from exc

    page_texts: list[str] = []
    page_confs: list[float] = []
    try:
        for page_index in range(len(pdf_doc)):
            page = pdf_doc[page_index]
            bitmap = page.render(scale=2.5)
            pil_image = bitmap.to_pil()
            text, conf = _ocr_image(pil_image)
            if text:
                page_texts.append(text)
            if conf is not None:
                page_confs.append(conf)
    finally:
        pdf_doc.close()

    ocr_text = "\n\n".join(page_texts).strip()
    if not ocr_text:
        raise DocumentLoadError("No text extracted from PDF via text layer or OCR")

    mean_conf = sum(page_confs) / len(page_confs) if page_confs else None
    return LoadedDocument(
        path=path,
        filename=path.name,
        source_type="scanned_pdf",
        text=ocr_text,
        ocr_mean_confidence=mean_conf,
    )


def render_page_image(path: Path, page_index: int = 0, scale: float = 2.0) -> Image.Image:
    """Render the first page of a PDF or open an image file as an RGB PIL Image."""
    ext = path.suffix.lower()
    if ext == ".pdf":
        pdf_doc = pdfium.PdfDocument(str(path))
        try:
            return pdf_doc[page_index].render(scale=scale).to_pil().convert("RGB")
        finally:
            pdf_doc.close()
    if ext in SUPPORTED_EXTENSIONS:
        with Image.open(path) as img:
            return ImageOps.exif_transpose(img).convert("RGB")
    raise DocumentLoadError(f"Unsupported file extension: {ext or '<none>'}")


def _load_image(path: Path) -> LoadedDocument:
    try:
        with Image.open(path) as img:
            img.load()
            text, mean_conf = _ocr_image(img)
    except (UnidentifiedImageError, OSError) as exc:
        raise DocumentLoadError(f"Corrupt or unreadable image: {exc}") from exc

    if len(text) < MIN_DIGITAL_TEXT_CHARS:
        conf_note = f"{mean_conf:.2f}" if mean_conf is not None else "n/a"
        raise DocumentLoadError(
            f"Image unreadable via OCR (extracted {len(text)} chars, mean confidence {conf_note})"
        )

    return LoadedDocument(
        path=path,
        filename=path.name,
        source_type="image",
        text=text,
        ocr_mean_confidence=mean_conf,
    )


def load_document(path: Path) -> LoadedDocument:
    ext = path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise DocumentLoadError(f"Unsupported file extension: {ext or '<none>'}")
    if path.stat().st_size == 0:
        raise DocumentLoadError("File is empty")

    if ext == ".pdf":
        return _load_pdf(path)
    return _load_image(path)
