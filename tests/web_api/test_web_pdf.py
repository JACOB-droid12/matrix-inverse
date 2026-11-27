from io import BytesIO
from types import SimpleNamespace

import pytest

from core.inverse_solver import solve_inverse_system
from web_api.reports import pdf_report, report_model, report_text


def _job(labels=("x", "y")):
    problem = {
        "a": [["2", "1"], ["5", "3"]],
        "b": ["1", "2"],
        "labels": list(labels),
        "generation": 1,
    }
    return SimpleNamespace(problem=problem, result=solve_inverse_system(problem["a"], problem["b"]))


def test_report_model_validates_snapshot_and_text_keeps_exact_evidence():
    job = _job()
    snapshot = report_model(job, "fraction", 6)
    text = report_text(snapshot)

    assert "MATRIX INVERSE" in text
    assert "Exact check A A^-1 = I" in text
    assert "Exact check A^-1 A = I" in text
    assert "Verified exactly: A A^-1 = I, A^-1 A = I, and AX = B." in text
    job.problem["a"][0][0] = "3"
    with pytest.raises(ValueError, match="do not match"):
        report_model(job, "fraction", 6)


def test_decimal_report_marks_every_displayed_calculation_approximate():
    text = report_text(report_model(_job(), "decimal", 6))
    solution_lines = [line for line in text.splitlines() if line.startswith(("x ≈", "y ≈"))]
    substitution_lines = [line for line in text.splitlines() if line.startswith("Equation ") and ": (" in line]

    assert solution_lines and all(line.count("≈") >= 2 for line in solution_lines)
    assert substitution_lines and all("≈" in line for line in substitution_lines)
    assert "Exact check A A^-1 = I" in text


def test_pdf_has_selectable_latin_cjk_arabic_and_literal_markup():
    from pypdf import PdfReader
    from reportlab.pdfbase.ttfonts import ShapedStr, shapeStr

    snapshot = report_model(_job(("中文变量", "مرحبا")), "fraction", 6)
    literal = report_text(snapshot) + "\nLatin x; <b>literal & text</b>"
    data = pdf_report(literal)
    assert data.startswith(b"%PDF-")
    reader = PdfReader(BytesIO(data))
    extracted = "\n".join(page.extract_text() or "" for page in reader.pages)

    assert "Latin x;" in extracted
    assert "中文变量" in extracted
    # Some PDF text extractors infer a space across font/text-run boundaries.
    assert "".join(extracted.split()).find("<b>literal&text</b>") >= 0
    # Verify HarfBuzz formed joining glyphs, and retain the original logical
    # label under ActualText for copy/extraction instead of private glyph IDs.
    arabic = "مرحبا"
    shaped = shapeStr(arabic, "InverseArabic", 9)
    assert isinstance(shaped, ShapedStr)
    assert str(shaped) != arabic
    assert any(0xFB50 <= ord(char) <= 0xFEFF for char in extracted)
    actual_text = f"/ActualText <FEFF{arabic.encode('utf-16-be').hex().upper()}>>>"
    assert actual_text.encode("ascii") in reader.pages[0].get_contents().get_data()


def test_pdf_wraps_and_preserves_a_2048_digit_fraction():
    from pypdf import PdfReader

    fraction = "7/" + "9" * 2048
    reader = PdfReader(BytesIO(pdf_report("Exact value: " + fraction)))
    extracted = "".join(page.extract_text() or "" for page in reader.pages)
    normalized = "".join(extracted.split())

    assert "Exactvalue:" + fraction in normalized


def test_pdf_matrix_rows_continue_across_horizontal_bands_with_page_numbers():
    from pypdf import PdfReader

    values = [str(i) for i in range(1, 40)]
    values.insert(19, "|")
    reader = PdfReader(BytesIO(pdf_report("MATRIX\nR1: [ " + "  ".join(values) + " ]")))
    extracted = "\n".join(page.extract_text() or "" for page in reader.pages)
    normalized = " ".join(extracted.split())
    assert "columns" in normalized and "continued" in normalized
    assert all(value in normalized for value in map(str, range(1, 40)))
    assert "Page 1" in normalized
    assert reader.pages[0].mediabox.width > reader.pages[0].mediabox.height


def test_pdf_uses_fallback_glyphs_for_row_operation_and_solution_symbols():
    from pypdf import PdfReader
    from reportlab.pdfbase import pdfmetrics

    symbols = "← ↔ ≈ − →"
    reader = PdfReader(BytesIO(pdf_report("Operations: " + symbols)))
    extracted = "\n".join(page.extract_text() or "" for page in reader.pages)
    sans = set(pdfmetrics.getFont("InverseSans").face.charWidths)
    cjk = set(pdfmetrics.getFont("InverseCJK").face.charWidths)
    assert any(ord(char) not in sans and ord(char) in cjk for char in symbols if char != " ")
    assert all(char in extracted for char in symbols.split())
