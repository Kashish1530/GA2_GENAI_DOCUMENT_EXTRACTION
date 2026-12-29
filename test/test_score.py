from pathlib import Path

from src.score import evaluate_predictions, fields_match


def test_date_normalization_matches_different_formats() -> None:
    assert fields_match("invoice_date", "01/03/2026", "2026-03-01") is True
    assert fields_match("due_date", "15 Mar 2026", "2026-03-15") is True
    assert fields_match("invoice_date", "2026-03-01", "2026-03-02") is False


def test_amount_normalization_handles_symbols_commas_and_tolerance() -> None:
    assert fields_match("total_amount", "$1,250.50", "1250.5") is True
    assert fields_match("tax_amount", "180.00", "180.01") is True
    assert fields_match("total_amount", "1250.50", "1255.00") is False


def test_exact_id_and_text_rules() -> None:
    assert fields_match("invoice_number", "INV-1009", "inv-1009") is True
    assert fields_match("invoice_number", "INV-1009", "INV 1009") is False
    assert fields_match("vendor_name", "  BlueStar   Logistics ", "bluestar logistics") is True


def test_missing_markers_match_blank_ground_truth() -> None:
    assert fields_match("due_date", "", "MISSING") is True
    assert fields_match("due_date", "MISSING", "MISSING") is True
    assert fields_match("due_date", "2026-04-01", "MISSING") is False


def test_evaluate_predictions_per_field(tmp_path: Path) -> None:
    gt = tmp_path / "ground_truth.csv"
    pred = tmp_path / "extracted.csv"

    gt.write_text(
        "filename,document_type,invoice_number,invoice_date,due_date,vendor_name,customer_name,currency,tax_amount,total_amount\n"
        "doc1.pdf,invoice,INV-1,01/03/2026,31/03/2026,Acme Corp,Beta Ltd,USD,10.00,110.00\n"
        "doc2.pdf,delivery_note,,2026-03-05,,Acme Corp,Beta Ltd,USD,,0.00\n",
        encoding="utf-8",
    )
    pred.write_text(
        "filename,document_type,invoice_number,invoice_date,due_date,vendor_name,customer_name,currency,tax_amount,total_amount\n"
        "doc1.pdf,invoice,inv-1,2026-03-01,2026-03-31,acme corp,Beta Ltd,USD,$10.00,110\n"
        "doc2.pdf,delivery_note,MISSING,2026-03-05,MISSING,Acme Corp,Beta Ltd,USD,MISSING,MISSING\n",
        encoding="utf-8",
    )

    scores = {s.field_name: s for s in evaluate_predictions(gt, pred)}
    assert scores["invoice_number"].matched == 2
    assert scores["invoice_date"].matched == 2
    assert scores["total_amount"].matched == 1
