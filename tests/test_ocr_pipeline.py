import io

import pytest
from fastapi import HTTPException
from PIL import Image, ImageDraw, ImageFont

from app.core.config import settings
from app.services.document_parser import DocumentParserService
from app.services.ocr_engine import restore_spaces
from app.services.table_extractor import PdfTableExtractor

COL_X = [60, 180, 470, 880, 1100]  # NO | PROVINSI | KOTA | NILAI
ROW_H = 72
TOP = 60
DATA = [
    ("1", "Kota Serang", "4,665,927.94"),
    ("2", "Kota Cilegon", "5,469,922.59"),
    ("3", "Kabupaten Lebak", "3,330,010.62"),
    ("4", "Kabupaten Siak", "4,001,327.33"),
    ("5", "Kota Batam", "5,357,982.00"),
]
GROUPS = [("BANTEN", [0, 1, 2]), ("RIAU", [3, 4])]


def _scan_image(title=False):
    """Tabel bergaris: label provinsi bergabung (rowspan) dan ditulis di TENGAH rentangnya.
    title=True menambah pita judul selebar tabel (colspan) di dalam bingkai."""
    b0 = 1 if title else 0
    n = len(DATA) + 1
    total = n + b0
    img = Image.new("RGB", (COL_X[-1] + 60, TOP + ROW_H * total + 60), "white")
    d = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=34)
    group_of = {i: g for g, (_, rows) in enumerate(GROUPS) for i in rows}
    for x in COL_X:
        y_start = TOP if x in (COL_X[0], COL_X[-1]) else TOP + b0 * ROW_H
        d.line([(x, y_start), (x, TOP + total * ROW_H)], fill="black", width=3)
    for r in range(total + 1):
        y = TOP + r * ROW_H
        tr = r - b0  # indeks baris tabel di bawah garis ini (0 = header)
        merged = 2 <= tr <= len(DATA) and group_of[tr - 2] == group_of[tr - 1]
        spans = [(COL_X[0], COL_X[1]), (COL_X[2], COL_X[4])] if merged else [(COL_X[0], COL_X[4])]
        for a, b in spans:
            d.line([(a, y), (b, y)], fill="black", width=3)
    if title:
        d.text((COL_X[1] + 120, TOP + 18), "DAFTAR UMK 2026", fill="black", font=font)
    base = TOP + b0 * ROW_H
    for c, text in enumerate(["NO", "PROVINSI", "KOTA", "NILAI"]):
        d.text((COL_X[c] + 14, base + 18), text, fill="black", font=font)
    for i, (no, kota, nilai) in enumerate(DATA):
        y = base + (i + 1) * ROW_H + 18
        d.text((COL_X[0] + 14, y), no, fill="black", font=font)
        d.text((COL_X[2] + 14, y), kota, fill="black", font=font)
        d.text((COL_X[3] + 14, y), nilai, fill="black", font=font)
    for name, rows in GROUPS:
        top = base + (rows[0] + 1) * ROW_H
        d.text((COL_X[1] + 14, top + (len(rows) * ROW_H) / 2 - 17), name, fill="black", font=font)
    return img


def _png_bytes(img):
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _image_only_pdf(img):
    buf = io.BytesIO()
    img.save(buf, "PDF", resolution=216.0)
    return buf.getvalue()


def test_restore_spaces_handles_common_ocr_artifacts():
    assert restore_spaces("KabupatenSerang") == "Kabupaten Serang"
    assert restore_spaces("Pasal18") == "Pasal 18"
    assert restore_spaces("KEPUTUSANGUBERNURJAWABARAT") == "KEPUTUSAN GUBERNUR JAWA BARAT"
    assert restore_spaces("UMK2026（Rp)") == "UMK 2026(Rp)"
    assert restore_spaces("XYZABCDEFGH") == "XYZABCDEFGH"  # tak pasti: dibiarkan


def test_scanned_pdf_table_is_read_with_ocr_and_merged_labels_are_distributed():
    pages = PdfTableExtractor.extract(_image_only_pdf(_scan_image()))
    page = pages[1]
    assert page.ocr and page.mode == "ocr_table_records" and page.ocr_confidence and page.ocr_confidence > 0.8
    lines = page.text.splitlines()
    for no, kota, nilai in DATA:
        row = next((l for l in lines if l.startswith(f"NO: {no};")), None)
        assert row is not None, f"baris {no} hilang"
        assert nilai in row and kota in row
    by_no = {l.split(";")[0]: l for l in lines if l.startswith("NO:")}
    for name, rows in GROUPS:
        for i in rows:
            assert f"PROVINSI: {name}" in by_no[f"NO: {DATA[i][0]}"]


def test_photo_upload_goes_through_the_same_pipeline():
    docs, name = DocumentParserService.parse_bytes(_png_bytes(_scan_image()), "foto tabel.png")
    meta = docs[0].metadata
    assert name.endswith(".png") and meta["ocr"] is True and meta["extraction_mode"] == "ocr_table_records"
    assert meta["contains_table"] and meta["ocr_confidence"] > 0.8
    assert "PROVINSI: RIAU" in docs[0].content and "5,357,982.00" in docs[0].content


def test_scanned_pdf_via_parser_marks_ocr_metadata():
    docs, _ = DocumentParserService.parse_bytes(_image_only_pdf(_scan_image()), "scan.pdf")
    meta = docs[0].metadata
    assert meta["ocr"] is True and meta["contains_scanned_image"] is True
    assert meta["extraction_mode"] == "ocr_table_records"


def test_blank_image_is_rejected_with_clear_error():
    blank = _png_bytes(Image.new("RGB", (400, 300), "white"))
    with pytest.raises(HTTPException) as exc:
        DocumentParserService.parse_bytes(blank, "kosong.png")
    assert exc.value.status_code == 400


def test_ocr_disabled_rejects_images_and_scanned_pdf_keeps_placeholder(monkeypatch):
    monkeypatch.setattr(settings, "OCR_ENABLED", False)
    with pytest.raises(HTTPException) as exc:
        DocumentParserService.parse_bytes(_png_bytes(_scan_image()), "foto.png")
    assert "OCR dinonaktifkan" in exc.value.detail
    docs, _ = DocumentParserService.parse_bytes(_image_only_pdf(_scan_image()), "scan.pdf")
    assert docs[0].metadata["extraction_mode"] == "vision_ocr"
    assert docs[0].metadata["ocr"] is False


def test_ocr_page_budget_is_enforced(monkeypatch):
    monkeypatch.setattr(settings, "OCR_MAX_PAGES", 0)
    docs, _ = DocumentParserService.parse_bytes(_image_only_pdf(_scan_image()), "scan.pdf")
    assert docs[0].metadata["ocr"] is False


def _assert_all_rows(page_text):
    lines = page_text.splitlines()
    by_no = {l.split(";")[0]: l for l in lines if l.startswith("NO:")}
    for no, kota, nilai in DATA:
        row = by_no.get(f"NO: {no}")
        assert row is not None, f"baris {no} hilang"
        assert kota in row and nilai in row, row
    for name, rows in GROUPS:
        for i in rows:
            assert f"PROVINSI: {name}" in by_no[f"NO: {DATA[i][0]}"]


def test_title_band_spanning_all_columns_is_a_caption_not_a_header():
    page = PdfTableExtractor.extract(_image_only_pdf(_scan_image(title=True)))[1]
    assert "Kolom" not in page.text
    assert "DAFTAR UMK 2026" in page.text.splitlines()[0]
    _assert_all_rows(page.text)


def test_tilted_photo_is_deskewed_so_values_stay_on_their_rows():
    tilted = _scan_image().rotate(1.6, expand=True, fillcolor=(255, 255, 255), resample=Image.BICUBIC)
    page = PdfTableExtractor.extract(_image_only_pdf(tilted))[1]
    _assert_all_rows(page.text)


def test_separator_misreads_are_normalised_but_digits_are_never_changed():
    from app.services.layout_tables import normalize_numeric_columns

    rows = [["N", "V"], ["1", "5,999,443.00"], ["2", "5.886,853.00"], ["3", "3.737.482.00"], ["4", "2,455,038.01"]]
    normalize_numeric_columns(rows)
    assert [r[1] for r in rows[1:]] == ["5,999,443.00", "5,886,853.00", "3,737,482.00", "2,455,038.01"]


def _borderless_scan(rows):
    img = Image.new("RGB", (1100, 90 + 70 * len(rows)), "white")
    d = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=34)
    for r, row in enumerate(rows):
        for x, text in zip((60, 420, 800), row):
            d.text((x, 40 + r * 70), text, fill="black", font=font)
    return img


def test_scanned_table_without_any_ruling_lines_is_still_structured():
    rows = [("JABATAN", "KOTA", "NILAI")] + [
        ("Staf", "Jakarta", "1,500,000"), ("Manajer", "Bandung", "2,750,000"),
        ("Direktur", "Surabaya", "5,000,000"), ("Analis", "Medan", "2,100,000"),
    ]
    page = PdfTableExtractor.extract(_image_only_pdf(_borderless_scan(rows)))[1]
    assert page.mode == "ocr_table_records"
    assert "JABATAN: Manajer; KOTA: Bandung; NILAI: 2,750,000" in page.text.splitlines()


def test_scanned_prose_without_lines_is_not_turned_into_a_table():
    img = Image.new("RGB", (1500, 520), "white")
    d = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=34)
    lines = [
        "Karyawan berhak atas cuti tahunan selama dua belas hari kerja",
        "setiap tahun dengan persetujuan atasan langsung melalui sistem",
        "pengajuan dilakukan minimal tiga hari sebelum tanggal cuti dimulai",
        "serta dilengkapi alasan yang dapat dipertanggungjawabkan oleh karyawan",
    ]
    for i, t in enumerate(lines):
        d.text((60, 40 + i * 70), t, fill="black", font=font)
    page = PdfTableExtractor.extract(_image_only_pdf(img))[1]
    assert page.mode == "ocr_text" and page.table_count == 0
    assert "cuti tahunan" in page.text


def test_text_free_photo_page_is_not_indexed_as_a_scanned_document():
    """Halaman yang hanya berisi foto (OCR sukses, nol kata) tidak boleh menjadi chunk 'dokumen scan'."""
    photo_like = Image.new("RGB", (600, 800), (90, 140, 200))  # tanpa teks
    with pytest.raises(HTTPException) as exc:
        DocumentParserService.parse_bytes(_image_only_pdf(photo_like), "foto.pdf")
    assert exc.value.status_code == 400  # tidak ada konten teks sama sekali -> ditolak jelas, bukan penanda palsu


def test_photo_page_is_skipped_but_text_pages_of_the_same_pdf_are_kept(monkeypatch):
    from pypdf import PdfWriter

    from app.services import ocr_engine

    base = _image_only_pdf(_scan_image())
    pdf = PdfWriter()
    from pypdf import PdfReader

    for _ in range(2):
        pdf.add_page(PdfReader(io.BytesIO(base)).pages[0])
    buf = io.BytesIO()
    pdf.write(buf)
    real = ocr_engine.ocr_pdf_page
    calls = {"n": 0}

    def fake_ocr(content, index):
        calls["n"] += 1
        return real(content, index) if index == 0 else ([], None)

    monkeypatch.setattr(ocr_engine, "ocr_pdf_page", fake_ocr)
    # PdfTableExtractor memakai ocr_engine juga; hanya cabang placeholder yang diuji lewat halaman tanpa teks hasil table-extractor
    docs, _ = DocumentParserService.parse_bytes(buf.getvalue(), "campur.pdf")
    pages = [d.metadata["page"] for d in docs]
    assert 1 in pages
    assert not any("DOKUMEN SCAN / GAMBAR RESMI" in d.content for d in docs if d.metadata["page"] == 2)


def test_financial_statement_labels_that_lost_their_spaces_are_restored():
    from app.services.ocr_engine import restore_spaces

    assert restore_spaces("RKPPKD") == "RK PPKD"
    assert restore_spaces("JUMLAHEKUITAS") == "JUMLAH EKUITAS"
    assert restore_spaces("NERACAKOMPARATIF") == "NERACA KOMPARATIF"
    assert restore_spaces("LAPORANPERUBAHANEKUITAS") == "LAPORAN PERUBAHAN EKUITAS"
    assert restore_spaces("JUMLAHPENDAPATANDAERAH") == "JUMLAH PENDAPATAN DAERAH"
    assert restore_spaces("DINASKEPEMUDAAN,OLAHRAGADANPARIWISATA") == "DINAS KEPEMUDAAN,OLAHRAGA DAN PARIWISATA"


def test_a_word_glued_to_a_following_function_word_is_split():
    from app.services.ocr_engine import restore_spaces

    assert restore_spaces("Pinjamankepada") == "Pinjaman kepada"
    assert restore_spaces("Investasidalam") == "Investasi dalam"
    assert restore_spaces("Keuntungandari") == "Keuntungan dari"
    assert restore_spaces("Lainnyasesuaidengan") == "Lainnya sesuai dengan"


def test_legitimate_words_are_not_split():
    from app.services.ocr_engine import restore_spaces

    for word in ["Terbayang", "Kualitas", "Kepada", "Sayang", "Batas", "Dibatas", "Pedalaman", "TENGAH", "URAIAN",
                 "PEMERINTAH", "SALDO", "KEPALA", "DAERAH", "TAHUNAN", "DAN", "PROVINSI", "REALISASI", "ANGGARAN",
                 "Mengatasi", "menghindari", "dihindari", "terhindari", "Perdagangan", "Tanggungjawab", "Berdasarkan", "Dibayar", "Kewajiban"]:
        assert restore_spaces(word) == word, word


def test_function_word_split_needs_a_long_enough_prefix_and_a_word_boundary():
    from app.services.ocr_engine import restore_spaces

    assert restore_spaces("Sedengan") == "Sedengan"            # awalan 2 huruf terlalu pendek untuk kata panjang
    assert restore_spaces("Pengaturanyangan") == "Pengaturanyangan"   # tail diikuti huruf: bukan kata terpisah
    assert restore_spaces("Pengaturanyang") == "Pengaturan yang"
