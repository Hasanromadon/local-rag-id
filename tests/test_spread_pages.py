"""Lembar ganda pada PDF nyata (dibuat sintetis): kiri dibaca penuh dulu, baru kanan; tabel di salah satu sisi tetap jadi catatan."""
import re

from app.services.document_parser import DocumentParserService
from app.services.table_extractor import PdfTableExtractor

W, H = 1191, 842


def _pdf(stream: bytes, w=W, h=H) -> bytes:
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>" % (w, h),
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objs) + 1, xref)
    return out


def _prose(tag, x, top, n=26):
    ops = []
    for i in range(n):
        y = H - top - i * 14
        ops.append(f"BT /F1 10 Tf {x} {y} Td ({tag} baris {i:02d} isi kalimat panjang demi pengujian urutan baca halaman) Tj ET")
    return ops


def _two_prose_pages() -> bytes:
    return _pdf("\n".join(_prose("KIRI", 60, 90) + _prose("KANAN", 660, 90)).encode())


def _prose_and_table() -> bytes:
    ops = _prose("KIRI", 60, 90)
    xs, y0, rh = [660, 760, 960, 1100], H - 110, 30
    rows = [("No", "Uraian", "Nilai"), ("1", "Pajak penghasilan", "1.867,87"), ("2", "Bea dan cukai", "286,34"), ("3", "PNBP", "612,59")]
    ops.append("0.5 w")
    for i in range(len(rows) + 1):
        ops.append(f"{xs[0]} {y0 - i * rh} m {xs[-1]} {y0 - i * rh} l S")
    for x in xs:
        ops.append(f"{x} {y0} m {x} {y0 - len(rows) * rh} l S")
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            ops.append(f"BT /F1 10 Tf {xs[c] + 5} {y0 - r * rh - 19} Td ({text}) Tj ET")
    return _pdf("\n".join(ops).encode())


def test_left_page_is_read_completely_before_the_right_page():
    page = PdfTableExtractor.extract(_two_prose_pages())[1]
    lines = [ln for ln in page.text.splitlines() if ln.strip()]
    left = [i for i, ln in enumerate(lines) if ln.startswith("KIRI")]
    right = [i for i, ln in enumerate(lines) if ln.startswith("KANAN")]
    assert len(left) == 26 and len(right) == 26, "tidak boleh ada baris yang hilang atau tercampur satu baris"
    assert max(left) < min(right)
    assert [int(re.search(r"baris (\d+)", lines[i]).group(1)) for i in left] == list(range(26))
    assert [int(re.search(r"baris (\d+)", lines[i]).group(1)) for i in right] == list(range(26))


def test_no_line_mixes_words_of_both_pages():
    page = PdfTableExtractor.extract(_two_prose_pages())[1]
    assert not [ln for ln in page.text.splitlines() if "KIRI" in ln and "KANAN" in ln]


def test_parser_returns_one_item_for_the_sheet_with_correct_order():
    items, _ = DocumentParserService.parse_bytes(_two_prose_pages(), "lembar.pdf")
    assert len(items) == 1 and (items[0].metadata or {}).get("page") == 1
    text = items[0].content
    assert text.index("KIRI baris 25") < text.index("KANAN baris 00")


def test_ruled_table_on_the_right_page_still_becomes_records():
    page = PdfTableExtractor.extract(_prose_and_table())[1]
    assert page.table_count == 1
    assert "1.867,87" in page.text and "Pajak penghasilan" in page.text
    assert page.text.index("KIRI baris 25") < page.text.index("Pajak penghasilan")


def test_a_portrait_page_is_untouched():
    portrait = _pdf("\n".join(_prose("SATU", 60, 90)).encode(), 612, 792)
    page_map = PdfTableExtractor.extract(portrait)
    assert page_map is not None  # tidak error; jalur lama


def _columns_text(tag, x, top=90, n=24):
    ops = []
    for i in range(n):
        ops.append(f"BT /F1 10 Tf {x} {H - top - i * 14} Td ({tag} baris {i:02d} kolom isi kalimat uji) Tj ET")
    return ops


def _four_columns() -> bytes:
    """Dua halaman berdampingan, masing-masing dua kolom (seperti makalah dua kolom yang disusun 2-up)."""
    ops = _columns_text("LA", 50) + _columns_text("LB", 320) + _columns_text("RA", 650) + _columns_text("RB", 920)
    return _pdf("\n".join(ops).encode())


def _prose_both_sides_and_table() -> bytes:
    ops = _prose("KIRI", 60, 90, n=24) + _prose("KANAN", 660, 90, n=10)
    xs, y0, rh = [660, 760, 960, 1100], H - 280, 30
    rows = [("No", "Uraian", "Nilai"), ("1", "Pajak penghasilan", "1.867,87"), ("2", "Bea dan cukai", "286,34")]
    ops.append("0.5 w")
    for i in range(len(rows) + 1):
        ops.append(f"{xs[0]} {y0 - i * rh} m {xs[-1]} {y0 - i * rh} l S")
    for x in xs:
        ops.append(f"{x} {y0} m {x} {y0 - len(rows) * rh} l S")
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            ops.append(f"BT /F1 10 Tf {xs[c] + 5} {y0 - r * rh - 19} Td ({text}) Tj ET")
    return _pdf("\n".join(ops).encode())


def _order(text, tags):
    lines = [ln for ln in text.splitlines() if ln.strip()]
    seen = []
    for ln in lines:
        for t in tags:
            if ln.startswith(t + " "):
                seen.append(t)
    # urutan kemunculan pertama tiap tag, dan setiap tag harus membentuk blok yang tidak terselip tag lain
    first = [t for i, t in enumerate(seen) if t not in seen[:i]]
    blocks = [t for i, t in enumerate(seen) if i == 0 or seen[i - 1] != t]
    return first, blocks


def test_four_columns_are_read_page_by_page_column_by_column():
    page = PdfTableExtractor.extract(_four_columns())[1]
    first, blocks = _order(page.text, ["LA", "LB", "RA", "RB"])
    assert first == ["LA", "LB", "RA", "RB"]
    assert blocks == ["LA", "LB", "RA", "RB"], f"kolom terselip satu sama lain: {blocks}"


def test_prose_on_both_pages_around_a_table_keeps_page_order():
    page = PdfTableExtractor.extract(_prose_both_sides_and_table())[1]
    assert page.table_count == 1 and "1.867,87" in page.text
    first, blocks = _order(page.text, ["KIRI", "KANAN"])
    assert first == ["KIRI", "KANAN"]
    assert blocks == ["KIRI", "KANAN"], f"prosa kiri dan kanan tercampur: {blocks}"
