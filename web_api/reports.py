"""Headless reports built from the existing verified report model."""
from io import BytesIO
from pathlib import Path
import threading
import unicodedata
from core.inverse_report import build_inverse_report, format_inverse_value
from core.problem_document import ProblemDocument
from web_api.serialization import operation_text, exact

def _affine_text(expression, parameters):
    rendered = "" if expression.constant == 0 else exact(expression.constant)
    for column, coefficient in expression.free_coefficients:
        if not coefficient:
            continue
        magnitude = abs(coefficient)
        term = parameters[column] if magnitude == 1 else f"({exact(magnitude)}){parameters[column]}"
        rendered += ((" − " if coefficient < 0 else " + ") if rendered else ("−" if coefficient < 0 else "")) + term
    return rendered or "0"

def _parameter_names(free_columns, labels):
    reserved = set(labels)
    names = []
    for index, _column in enumerate(free_columns):
        name = "t" if len(free_columns) == 1 else f"t{index + 1}"
        while name in reserved:
            name = f"parameter_{name}"
        names.append(name)
        reserved.add(name)
    return names

def report_model(job, display, precision):
    p = job.problem
    doc = ProblemDocument.from_cells([row + [b] for row, b in zip(p["a"], p["b"])])
    return build_inverse_report(job.result, doc, variable_labels=p["labels"], display=display, significant_digits=precision)

def report_text(report, classification=None, classification_pending=False, classification_note=None):
    r = report.result
    fmt = lambda v: format_inverse_value(report, v)
    lines = ["MATRIX INVERSE — EXACT WORKED SOLUTION", "", "Variables: " + ", ".join(report.variable_labels),
             "Display: exact fractions" if report.display == "fraction" else f"Display: decimal, {report.significant_digits} significant digits; all verification remains exact.",
             "", "Original input (as entered)"]
    for i, row in enumerate(report.input_document.cells):
        lines.append(f"Equation {i+1}: " + "  ".join(row))
    def add_matrix(title, values, split=None):
        lines.append(title)
        for i, row in enumerate(values):
            values_text = [fmt(v) for v in row]
            if split is not None:
                values_text.insert(split, "|")
            lines.append(f"R{i+1}: [ " + "  ".join(values_text) + " ]")
    lines.extend(["", "1. Matrix equation AX = B"])
    add_matrix("A", r.original_matrix)
    lines.append("X: [ " + ", ".join(report.variable_labels) + " ]")
    add_matrix("B", [(v,) for v in r.right_hand_side])
    lines.extend(["", "2. Reduce [A | I]"])
    add_matrix("Initial augmented matrix", r.initial_augmented_matrix, r.variable_count)
    for i, record in enumerate(r.operations, 1):
        description, explanation = operation_text(record)
        lines.extend([f"Step {i}: {description}", explanation])
        add_matrix("After this operation", record.matrix_after, r.variable_count)
        for boundary in r.phase_boundaries:
            if boundary.operation_index == i and boundary.phase in ("ref", "rref"):
                lines.append(boundary.phase.upper() + " checkpoint")
    if r.status == "singular":
        lines.extend(["", r.failure_reason, "A is singular. Its inverse does not exist."])
        if classification is not None:
            lines.append("The original system's exact Gaussian classification and derivation follow.")
        elif not classification_note and not classification_pending:
            lines.append("Use Gaussian classification to determine whether the original system has no solutions or infinitely many solutions.")
    else:
        add_matrix("Inverse A^-1", r.inverse)
        add_matrix("Exact check A A^-1 = I", r.coefficient_identity_product)
        add_matrix("Exact check A^-1 A = I", r.reverse_identity_product)
        lines.extend(["", "3. X = A^-1 B"])
        relation = "≈" if report.display == "decimal" else "="
        for i, (label, value) in enumerate(zip(report.variable_labels, r.solution)):
            terms = " + ".join(f"({fmt(a)})({fmt(b)})" for a, b in zip(r.inverse[i], r.right_hand_side))
            lines.append(f"{label} {relation} {terms} {relation} {fmt(value)}")
        lines.append("Substitution into the original equations")
        for i, row in enumerate(r.original_matrix):
            terms = " + ".join(f"({fmt(a)})({fmt(x)})" for a, x in zip(row, r.solution))
            lines.append(f"Equation {i+1}: {terms} {relation} {fmt(r.original_product[i])}; B {relation} {fmt(r.right_hand_side[i])}")
        lines.append("Verified exactly: A A^-1 = I, A^-1 A = I, and AX = B.")
        if report.display == "decimal":
            lines.append("Exact solution: " + ", ".join(f"{label}={exact(v)}" for label, v in zip(report.variable_labels, r.solution)))
    if r.status == "singular":
        section, note = _classification_section(classification, report.variable_labels, classification_pending)
        if classification_note:
            note = classification_note
        if section:
            lines.extend(["", section])
        elif note:
            lines.extend(["", note])
    return "\n".join(lines) + "\n"

def report_answer(report, classification=None, classification_pending=False, classification_note=None):
    r = report.result
    if r.status == "singular":
        lines = ["A is singular; the inverse does not exist."]
        if classification is None:
            if classification_note:
                lines.append(classification_note)
            elif classification_pending:
                lines.append("Gaussian classification is still running; no solution family or contradiction is included.")
            else:
                lines.append("Gaussian classification was not requested; no solution family or contradiction is included.")
        elif classification.kind == "no_solution":
            evidence = classification.verification.contradiction
            lines.append(f"No solution: the exact reduced system contains the contradiction 0 = {exact(evidence.right_hand_side)}.")
        elif classification.kind == "infinite":
            family = classification.family
            parameters = dict(zip(family.free_columns, _parameter_names(family.free_columns, report.variable_labels)))
            lines.append("Infinitely many solutions:")
            lines.append("Free variables: " + ", ".join(f"{report.variable_labels[column]} = {parameters[column]}" for column in family.free_columns))
            for expression in family.expressions:
                lines.append(f"{report.variable_labels[expression.variable_index]} = " + _affine_text(expression, parameters))
            lines.append("Each free parameter may be any real number.")
        else:
            lines.append("Unique solution: " + ", ".join(f"{label} = {exact(value)}" for label, value in zip(report.variable_labels, classification.solution)))
        return "\n".join(lines) + "\n"
    fmt = lambda v: format_inverse_value(report, v)
    relation = "≈" if report.display == "decimal" else "="
    return "\n".join(f"{label} {relation} {fmt(value)}" for label, value in zip(report.variable_labels, r.solution)) + "\n"

def _classification_section(raw, labels, pending=False):
    if raw is None:
        return ("", "Gaussian classification is still running; its derivation is omitted from this report." if pending else "Gaussian classification was not completed; its derivation is omitted from this report.")
    lines = ["", "4. Gaussian classification of [A | B]", f"Result: {raw.kind}",
             f"Coefficient rank: {raw.coefficient_rank}; augmented rank: {raw.augmented_rank}",
             f"Pivot columns: " + ", ".join(str(column + 1) for _row, column in raw.coefficient_pivots),
             "Recorded [A | B] row operations:"]
    for index, record in enumerate(raw.steps, 1):
        description, explanation = operation_text(record)
        lines.extend([f"Classification step {index}: {description}", explanation,
                      "After this operation: " + " ; ".join("[ " + "  ".join(exact(value) for value in row) + " ]" for row in record.matrix_after)])
    if raw.kind == "no_solution":
        evidence = raw.verification.contradiction
        lines.extend([f"Contradiction row: 0 = {exact(evidence.right_hand_side)}", "Therefore the system has no solution."])
    elif raw.kind == "infinite":
        parameter = dict(zip(raw.family.free_columns, _parameter_names(raw.family.free_columns, labels)))
        lines.append("Free variables: " + ", ".join(f"{labels[column]} = {parameter[column]}" for column in raw.family.free_columns))
        lines.append("Particular solution: " + ", ".join(exact(value) for value in raw.family.particular))
        lines.append("Basis vectors: " + "; ".join(f"{parameter[column]}: (" + ", ".join(exact(value) for value in vector) + ")" for column, vector in zip(raw.family.free_columns, raw.family.basis_vectors)))
        for expression in raw.family.expressions:
            lines.append(f"{labels[expression.variable_index]} = " + _affine_text(expression, parameter))
        lines.append("Complete family: the expressions above hold for arbitrary values of each free parameter.")
    else:
        lines.append("Unique solution: " + ", ".join(exact(value) for value in raw.solution))
    return "\n".join(lines), None

def pdf_report(text):
    """Render selectable, embedded-Unicode text without importing the desktop UI."""
    from reportlab.pdfgen import canvas
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont, shapeStr
    from reportlab.lib.pagesizes import A4, landscape

    with _font_lock:
        assets = Path(__file__).parent / "fonts"
        registered = set(pdfmetrics.getRegisteredFontNames())
        for name, filename in (
            ("InverseSans", "NotoSans-Regular.ttf"),
            ("InverseArabic", "NotoSansArabic-Regular.ttf"),
            ("InverseCJK", "NotoSansSC-Regular.ttf"),
        ):
            if name not in registered:
                pdfmetrics.registerFont(TTFont(name, str(assets / filename)))
    output = BytesIO()
    pdf = canvas.Canvas(output, pagesize=landscape(A4), pdfVersion=(1, 7))
    pdf.setTitle("Matrix Inverse — exact worked solution")
    width, height = landscape(A4)
    y = height - 44
    sans_characters = set(pdfmetrics.getFont("InverseSans").face.charWidths)
    cjk_characters = set(pdfmetrics.getFont("InverseCJK").face.charWidths)
    def face(char):
        code = ord(char)
        bidi = unicodedata.bidirectional(char)
        if bidi in ("R", "AL", "AN") or 0x0590 <= code <= 0x08FF or 0xFB1D <= code <= 0xFEFC:
            return "InverseArabic", "RTL"
        if (0x2E80 <= code <= 0x9FFF or 0xF900 <= code <= 0xFAFF
                or 0xFE30 <= code <= 0xFE4F or 0xFF00 <= code <= 0xFFEF):
            return "InverseCJK", "LTR"
        if code not in sans_characters and code in cjk_characters:
            return "InverseCJK", "LTR"
        return "InverseSans", "LTR"

    def runs(line):
        result = []
        for char in line:
            font, direction = face(char)
            if result and result[-1][:2] == (font, direction):
                result[-1] = (font, direction, result[-1][2] + char)
            else:
                result.append((font, direction, char))
        return result

    def draw_run(x, y, font, direction, value):
        pdf.setFont(font, 9)
        if direction == "RTL":
            # Canvas shaping depends on ReportLab's optional bidi extra. Shape
            # this isolated Arabic run directly with HarfBuzz instead; its
            # inferred RTL direction handles the joining forms and glyph order.
            shaped = shapeStr(value, font, 9)
            logical_utf16 = value.encode("utf-16-be").hex().upper()
            pdf._code.append(f"/Span <</ActualText <FEFF{logical_utf16}>>> BDC")
            pdf.drawString(x, y, shaped, shaping=False)
            pdf._code.append("EMC")
            return pdfmetrics.stringWidth(shaped, font, 9)
        pdf.drawString(x, y, value, shaping=False)
        return pdfmetrics.stringWidth(value, font, 9)

    usable_width = width - 88
    page_number = 1
    def new_page():
        nonlocal y, page_number
        pdf.setFont("InverseSans", 8)
        pdf.drawRightString(width - 44, 22, f"Page {page_number}")
        pdf.showPage()
        page_number += 1
        y = height - 44
    # Group each caption and its complete matrix before measuring widths. A
    # shared width vector gives every row the same column bands and alignment.
    import re
    row_pattern = re.compile(r"^(R\d+): \[ (.*) \]$")

    def draw_matrix_table(caption, row_lines):
        nonlocal y
        parsed = []
        column_count = None
        for line in row_lines:
            match = row_pattern.match(line)
            if not match:
                raise ValueError("A matrix row could not be parsed for PDF layout.")
            row_label, body = match.groups()
            cells = body.split()
            if column_count is None:
                column_count = len(cells)
            if len(cells) != column_count:
                raise ValueError("Matrix rows have inconsistent widths; use the selectable text report.")
            parsed.append((row_label, cells))
        if not parsed:
            return
        widths = [max(24, pdfmetrics.stringWidth("|" if any(row[1][i] == "|" for row in parsed) else f"C{i+1}", "InverseSans", 8) + 8)
                  for i in range(column_count)]
        column_labels = []
        number = 0
        for i in range(column_count):
            divider = any(row[1][i] == "|" for row in parsed)
            if divider:
                column_labels.append("|")
                widths[i] = max(widths[i], 10)
            else:
                number += 1
                column_labels.append(f"C{number}")
            for _row_label, cells in parsed:
                cell = cells[i]
                if cell != "|":
                    widths[i] = max(widths[i], pdfmetrics.stringWidth(cell, "InverseSans", 9) + 10)
        row_label_width = 36
        if any(width_value > usable_width - row_label_width for width_value in widths):
            raise ValueError("A matrix value is too wide for the PDF page; download the selectable text report to retain it.")
        bands = []
        start = 0
        while start < column_count:
            end, used = start, row_label_width
            while end < column_count and used + widths[end] <= usable_width:
                used += widths[end]
                end += 1
            if end == start:
                raise ValueError("A matrix column cannot fit on the PDF page; use the selectable text report instead.")
            bands.append((start, end))
            start = end

        def draw_heading(start, end, band_index):
            nonlocal y
            if y < 78:
                new_page()
            title = caption
            numeric = [column_labels[i][1:] for i in range(start, end) if column_labels[i] != "|"]
            if band_index > 0 and numeric:
                title += f" — columns {numeric[0]}–{numeric[-1]} continued"
            pdf.setFont("InverseSans", 9)
            pdf.drawString(44, y, title)
            y -= 15
            pdf.setFont("InverseSans", 8)
            pdf.drawString(44, y, "Row")
            x = 44 + row_label_width
            for i in range(start, end):
                if column_labels[i] == "|":
                    pdf.setStrokeColorRGB(.38, .43, .48)
                    pdf.line(x - 3, y - 2, x - 3, y + 9)
                    pdf.drawCentredString(x + widths[i] / 2, y, "|")
                else:
                    pdf.drawCentredString(x + widths[i] / 2, y, column_labels[i])
                x += widths[i]
            y -= 13
            pdf.setStrokeColorRGB(.68, .72, .76)
            pdf.line(44, y + 8, min(width - 44, 44 + row_label_width + sum(widths[start:end])), y + 8)

        for band_index, (start, end) in enumerate(bands):
            # Keep short teaching matrices together instead of orphaning one row.
            if len(parsed)<=5 and y < 48+28+14*len(parsed):
                new_page()
            draw_heading(start, end, band_index)
            for row_label, cells in parsed:
                if y < 48:
                    new_page()
                    draw_heading(start, end, band_index)
                pdf.setFont("InverseSans", 9)
                pdf.drawString(44, y, row_label)
                x = 44 + row_label_width
                for i in range(start, end):
                    if column_labels[i] == "|":
                        pdf.setStrokeColorRGB(.38, .43, .48)
                        pdf.line(x - 3, y - 3, x - 3, y + 10)
                    pdf.drawRightString(x + widths[i] - 4, y, cells[i])
                    x += widths[i]
                y -= 14
            y -= 9

    # Break by measured font width, including unbroken multi-thousand-digit
    # fractions. Character wrapping retains every codepoint, even when no
    # whitespace occurs for thousands of digits.
    raw_lines = text.splitlines()
    i = 0
    while i < len(raw_lines):
        caption = raw_lines[i]
        row_start = i + 1 if not row_pattern.match(caption) else i
        if row_start < len(raw_lines) and row_pattern.match(raw_lines[row_start]):
            end = row_start
            while end < len(raw_lines) and row_pattern.match(raw_lines[end]):
                end += 1
            draw_matrix_table("Matrix" if row_start == i else caption, raw_lines[row_start:end])
            i = end
            continue
        raw = caption
        pieces = []
        piece = ""
        current = 0.0
        for char in raw:
            font, _direction = face(char)
            advance = pdfmetrics.stringWidth(char, font, 9)
            if current + advance > usable_width and piece:
                pieces.append(piece)
                piece, current = "", 0.0
            piece += char
            current += advance
        pieces.append(piece)
        for piece in pieces:
            if y < 44:
                new_page()
            x = 44
            for font, direction, segment in runs(piece):
                x += draw_run(x, y, font, direction, segment)
            y -= 14
        i += 1
    pdf.setFont("InverseSans", 8)
    pdf.drawRightString(width - 44, 22, f"Page {page_number}")
    pdf.save()
    return output.getvalue()

_font_lock = threading.Lock()
