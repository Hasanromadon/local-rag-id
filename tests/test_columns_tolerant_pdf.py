"""Kolom yang barisnya tidak sejajar pada PDF utuh: dibaca per kolom bila halaman tanpa tabel; bila ada tabel tanpa garis,
jalur tabel yang dipakai sehingga angka tidak terlepas dari barisnya."""
import re

from app.services.table_extractor import PdfTableExtractor

H = 792


def _pdf(ops, w=612, h=H) -> bytes:
    stream = "\n".join(ops).encode()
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


def _columns(n=22, top=110, offset=7):
    """Dua kolom prosa; kolom kanan bergeser `offset` pt sehingga garis dasarnya tidak sejajar dengan kolom kiri."""
    ops = []
    for i in range(n):
        y = H - top - i * 13
        ops.append(f"BT /F1 9 Tf 60 {y} Td (KIRI baris {i:02d} isi kalimat panjang demi demi pengujian) Tj ET")
        ops.append(f"BT /F1 9 Tf 330 {y - offset} Td (KANAN baris {i:02d} isi kalimat panjang demi demi pengujian) Tj ET")
    return ops


def _table(top=60, rows=6):
    ops = []
    data = [("Pajak penghasilan", "1.718,03", "1.818,2", "1.867,87"), ("Bea dan cukai", "303,19", "300,1", "286,34"),
            ("PNBP", "441,38", "515,8", "612,59"), ("Hibah", "0,4", "3,1", "16,96"), ("Jumlah", "2.463", "2.637,2", "2.783,78"),
            ("Cadangan", "12,5", "13,5", "14,5")][:rows]
    for r, row in enumerate(data):
        y = H - top - r * 14
        for x, cell in zip((60, 230, 330, 430), row):
            ops.append(f"BT /F1 9 Tf {x} {y} Td ({cell}) Tj ET")
    return ops


def _blocks(text):
    lines = [ln for ln in text.splitlines() if ln.strip()]
    seen = [t for ln in lines for t in ("KIRI", "KANAN") if ln.startswith(t)]
    return [t for i, t in enumerate(seen) if i == 0 or seen[i - 1] != t]


def test_misaligned_prose_columns_without_a_table_are_read_column_by_column():
    page = PdfTableExtractor.extract(_pdf(_columns()))[1]
    assert page.mode == "two_column_text"
    assert _blocks(page.text) == ["KIRI", "KANAN"]
    left = [int(re.search(r"baris (\d+)", ln).group(1)) for ln in page.text.splitlines() if ln.startswith("KIRI")]
    assert left == list(range(22))


def test_a_page_with_a_small_table_next_to_misaligned_columns_keeps_table_rows_intact():
    from app.services.document_parser import DocumentParserService

    items, _ = DocumentParserService.parse_bytes(_pdf(_table() + _columns(top=200)), "uji.pdf")
    rows = [ln for ln in items[0].content.splitlines() if "Pajak penghasilan" in ln]
    assert rows and "1.867,87" in rows[0], "angka tabel tidak boleh terlepas dari namanya"
