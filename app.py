import csv
import json
from pathlib import Path

import streamlit as st

from src.config import (
    BATCH_ERROR_LOG_PATH,
    DOCUMENTS_DIR,
    EXTRACTED_JSON_PATH,
    MISSING_MARKER,
    REVIEW_QUEUE_PATH,
    VISION_COMPARISON_CSV_PATH,
)
from src.loader import render_page_image
from src.schema import INVOICE_FIELDS


def _load_records(json_path: Path) -> list[dict]:
    if not json_path.exists():
        return []
    return json.loads(json_path.read_text(encoding="utf-8"))


def _load_review_map(review_path: Path) -> dict[tuple[str, str], dict[str, str]]:
    if not review_path.exists():
        return {}
    with review_path.open("r", newline="", encoding="utf-8") as fh:
        return {
            (row["filename"], row["field_name"]): row
            for row in csv.DictReader(fh)
        }


def _load_csv_rows(csv_path: Path) -> list[dict[str, str]]:
    if not csv_path.exists():
        return []
    with csv_path.open("r", newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _format_value(value: object) -> str:
    return MISSING_MARKER if value is None else str(value)


def main() -> None:
    st.set_page_config(page_title="Invoice Extraction Review", layout="wide")
    st.title("Invoice Extraction Review")

    records = _load_records(EXTRACTED_JSON_PATH)
    if not records:
        st.info("No extracted records found. Run `python -m src.pipeline` first.")
        return

    review_map = _load_review_map(REVIEW_QUEUE_PATH)
    flagged_files = {fn for fn, _ in review_map}

    with st.sidebar:
        st.header("Filter")
        only_flagged = st.checkbox("Flagged for review only", value=False)
        source_types = sorted({r.get("source_type", "unknown") for r in records})
        selected_source = st.selectbox("Source type", ["All", *source_types])

        filtered = [
            r
            for r in records
            if (not only_flagged or r["filename"] in flagged_files)
            and (selected_source == "All" or r.get("source_type") == selected_source)
        ]

        st.divider()
        st.caption(
            f"Extracted: {len(records)} | Flagged docs: {len(flagged_files)} | "
            f"Review items: {len(review_map)}"
        )

        if not filtered:
            st.warning("No documents match the current filters.")
            return

        labels = {
            r["filename"]: (
                f"[REVIEW] {r['filename']}" if r["filename"] in flagged_files else r["filename"]
            )
            for r in filtered
        }
        selected_name = st.selectbox(
            "Document",
            options=[r["filename"] for r in filtered],
            format_func=lambda name: labels[name],
        )

    record = next(r for r in filtered if r["filename"] == selected_name)
    review_tab, compare_tab, errors_tab = st.tabs(
        ["Document Review", "Text+OCR vs Vision", "Batch Errors"]
    )

    with review_tab:
        left, right = st.columns([1.15, 1])
        with left:
            st.subheader(selected_name)
            doc_path = DOCUMENTS_DIR / selected_name
            if doc_path.exists():
                image = render_page_image(doc_path)
                st.image(image, use_container_width=True)
            else:
                st.warning(f"Source file not found: {doc_path}")

        with right:
            ocr_conf = record.get("ocr_mean_confidence")
            ocr_label = f"{ocr_conf:.2f}" if ocr_conf is not None else "n/a (digital PDF)"
            st.caption(f"Source: `{record.get('source_type')}` | OCR mean confidence: `{ocr_label}`")

            confidences = record.get("confidence", {})
            header_rows = []
            doc_flags = []
            for field_name in INVOICE_FIELDS:
                flag = review_map.get((selected_name, field_name))
                conf_val = flag["confidence"] if flag else f"{confidences.get(field_name, 0.0):.2f}"
                reason = flag["reason"] if flag else ""
                if reason:
                    doc_flags.append(f"`{field_name}`: {reason}")
                header_rows.append(
                    {
                        "Field": field_name,
                        "Value": _format_value(record.get(field_name)),
                        "Confidence": conf_val,
                        "Review": reason or "OK",
                    }
                )

            if doc_flags:
                st.warning("Needs review: " + " | ".join(doc_flags))

            st.subheader("Header Fields")
            st.dataframe(header_rows, use_container_width=True, hide_index=True)

            line_items = record.get("line_items", [])
            st.subheader(f"Line Items ({len(line_items)})")
            if line_items:
                st.dataframe(line_items, use_container_width=True, hide_index=True)
            else:
                st.caption("No line items extracted.")

    with compare_tab:
        comparison_rows = _load_csv_rows(VISION_COMPARISON_CSV_PATH)
        if comparison_rows:
            st.subheader("Per-Field Accuracy: Text+OCR vs Vision")
            st.dataframe(comparison_rows, use_container_width=True, hide_index=True)
        else:
            st.info("No vision comparison yet. Run `python -m src.compare`.")

    with errors_tab:
        if BATCH_ERROR_LOG_PATH.exists():
            log_text = BATCH_ERROR_LOG_PATH.read_text(encoding="utf-8").strip()
            if log_text:
                st.code(log_text, language="text")
            else:
                st.success("No errors logged in the last batch run.")
        else:
            st.info("No batch error log found yet.")


if __name__ == "__main__":
    main()
