"""Header, footer, dan nomor halaman berulang dibuang dari teks halaman; isi asli tidak boleh ikut terhapus.

Aturannya konservatif: hanya baris di tepi atas/bawah halaman, hanya bila berulang pada sebagian besar halaman, dan nomor
yang berubah hanya dianggap nomor halaman bila ia mengikuti urutan halaman."""
from app.services.page_furniture import strip_page_furniture

HEADER = "KEMENTERIAN KEUANGAN REPUBLIK INDONESIA"
TOPICS = ["anggaran", "pajak", "belanja", "hibah", "kinerja", "risiko", "digital", "aset", "utang", "defisit", "pegawai", "tabel"]


def _pages(n, header=HEADER, footer=lambda i: f"Halaman {i}", body=lambda i: [f"Kalimat pertama membahas {TOPICS[i - 1]} secara rinci.", f"Kalimat kedua mengulas {TOPICS[i - 1]} lebih lanjut."]):
    out = []
    for i in range(1, n + 1):
        lines = ([header] if header else []) + body(i) + ([footer(i)] if footer else [])
        out.append("\n".join(lines))
    return out


def test_constant_header_and_page_number_footer_are_removed():
    cleaned, removed = strip_page_furniture(_pages(8), list(range(1, 9)))
    assert removed == 16
    for i, text in enumerate(cleaned, 1):
        assert HEADER not in text and "Halaman" not in text
        assert f"Kalimat pertama membahas {TOPICS[i - 1]} secara rinci." in text and f"Kalimat kedua mengulas {TOPICS[i - 1]} lebih lanjut." in text


def test_page_numbers_follow_the_page_index_even_with_an_offset():
    pages = _pages(8, header=None, footer=lambda i: f"{i + 40}")
    cleaned, removed = strip_page_furniture(pages, list(range(1, 9)))
    assert removed == 8 and all(not t.strip().endswith(str(i + 40)) for i, t in enumerate(cleaned, 1))


def test_header_with_page_number_inside_the_line():
    pages = _pages(8, header=None, footer=lambda i: f"Laporan Kinerja 2023 {i + 40}")
    cleaned, removed = strip_page_furniture(pages, list(range(1, 9)))
    assert removed == 8 and not any("Laporan Kinerja" in t for t in cleaned)


def test_pasal_headings_that_do_not_follow_the_page_index_are_kept():
    pages = ["\n".join([f"Pasal {i * 7 % 23}", f"isi {TOPICS[i - 1]} " * 6, f"penutup {i * 5 % 17}"]) for i in range(1, 9)]
    cleaned, removed = strip_page_furniture(pages, list(range(1, 9)))
    assert removed == 0 and cleaned == pages


def test_repeated_table_column_header_is_not_removed():
    pages = _pages(8, header="No   Uraian   Nilai", footer=None)
    cleaned, removed = strip_page_furniture(pages, list(range(1, 9)))
    assert removed == 0 and all("No   Uraian   Nilai" in t for t in cleaned)


def test_records_with_semicolons_are_never_treated_as_furniture():
    pages = _pages(8, header="Komponen: Pajak; Target: 1.718,03; Realisasi: 1.867,87", footer=None)
    cleaned, removed = strip_page_furniture(pages, list(range(1, 9)))
    assert removed == 0


def test_footer_at_the_end_of_the_prose_part_of_a_table_page_is_removed():
    pages = []
    for i in range(1, 9):
        pages.append("\n".join([
            HEADER, f"Kalimat pertama membahas {TOPICS[i - 1]} secara rinci.", f"Kalimat kedua mengulas {TOPICS[i - 1]} lebih lanjut.",
            f"Halaman {i}", "",
            "Komponen: Pajak; Target: 1.718,03; Realisasi: 1.867,87", "Komponen: PNBP; Target: 441,38; Realisasi: 612,59",
            "Komponen: Hibah; Target: 0,4; Realisasi: 16,96", "Komponen: Total; Target: 2.463; Realisasi: 2.783,78",
        ]))
    cleaned, removed = strip_page_furniture(pages, list(range(1, 9)))
    assert removed == 16
    assert all("Halaman" not in t and HEADER not in t and "Komponen: Pajak; Target: 1.718,03" in t for t in cleaned)


def test_footer_before_pipe_separated_rows_is_removed():
    pages = ["\n".join([f"Kalimat membahas {TOPICS[i - 1]} secara rinci.", f"Lanjutan tentang {TOPICS[i - 1]} di sini.", f"Halaman {i}", "",
                        "1 | pajak | 1.867,87", "2 | hibah | 16,96"]) for i in range(1, 9)]
    cleaned, removed = strip_page_furniture(pages, list(range(1, 9)))
    assert removed == 8 and all("Halaman" not in t and "1 | pajak | 1.867,87" in t for t in cleaned)


def test_short_documents_are_left_alone():
    pages = _pages(3)
    cleaned, removed = strip_page_furniture(pages, [1, 2, 3])
    assert removed == 0 and cleaned == pages


def test_a_line_repeated_only_in_the_middle_of_pages_is_kept():
    def page(i):
        before = [f"alinea awal {j} membahas {TOPICS[(i + j) % 12]}" for j in range(4)]
        after = [f"alinea akhir {j} mengulas {TOPICS[(i + 5 + j) % 12]}" for j in range(4)]
        return "\n".join([f"judul unik {TOPICS[i - 1]}"] + before + ["BARIS TENGAH BERULANG"] + after + [f"penutup {TOPICS[-i]}"])

    pages = [page(i) for i in range(1, 9)]
    cleaned, removed = strip_page_furniture(pages, list(range(1, 9)))
    assert removed == 0 and all("BARIS TENGAH BERULANG" in t for t in cleaned)


def test_a_line_on_less_than_most_pages_is_kept():
    pages = _pages(10)
    pages = [t.replace(HEADER, f"Judul bab {i}") if i >= 4 else t for i, t in enumerate(pages)]  # header hanya di 4 dari 10 halaman
    cleaned, removed = strip_page_furniture(pages, list(range(1, 11)))
    assert all(HEADER in t for t in cleaned[:4])


def test_a_page_that_would_become_empty_keeps_its_text():
    pages = [HEADER] * 8
    cleaned, removed = strip_page_furniture(pages, list(range(1, 9)))
    assert all(t.strip() for t in cleaned)


def _multi_page_pdf(page_lines):
    """PDF potret berhalaman banyak; tiap elemen = daftar (y, teks) untuk satu halaman."""
    n = len(page_lines)
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(n))
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode()]
    for i, lines in enumerate(page_lines):
        stream = "\n".join(f"BT /F1 11 Tf 60 {y} Td ({t}) Tj ET" for y, t in lines).encode()
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {4 + 2 * i} 0 R /Resources << /Font << /F1 {3 + 2 * n} 0 R >> >> >>".encode())
        objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objs) + 1, xref)
    return out


def test_parser_removes_running_header_and_page_numbers_from_a_real_pdf():
    from app.services.document_parser import DocumentParserService

    pages = []
    for i in range(1, 8):
        topic = TOPICS[i - 1]
        pages.append([
            (760, "MENTERI PENDAYAGUNAAN APARATUR NEGARA DAN REFORMASI BIROKRASI"),
            (700, f"Alinea pertama membahas {topic} dengan angka 1.867,87 triliun rupiah."),
            (680, f"Alinea kedua menjelaskan {topic} untuk keperluan pengujian parser dokumen."),
            (660, f"Alinea ketiga menutup uraian tentang {topic} pada halaman ini saja."),
            (40, f"- {i} -"),
        ])
    items, _ = DocumentParserService.parse_bytes(_multi_page_pdf(pages), "uji.pdf")
    assert len(items) == 7
    for i, item in enumerate(items, 1):
        assert "MENTERI PENDAYAGUNAAN" not in item.content
        assert f"- {i} -" not in item.content
        assert f"membahas {TOPICS[i - 1]} dengan angka 1.867,87" in item.content  # isi asli utuh


def test_parser_keeps_a_header_that_appears_on_few_pages():
    from app.services.document_parser import DocumentParserService

    pages = []
    for i in range(1, 8):
        head = "BAB KHUSUS" if i <= 2 else f"Bagian {TOPICS[i]}"
        pages.append([(760, head), (700, f"Isi halaman tentang {TOPICS[i - 1]} yang cukup panjang untuk diekstrak."),
                      (680, f"Kalimat lanjutan tentang {TOPICS[i - 1]} dan hal lain yang relevan.")])
    items, _ = DocumentParserService.parse_bytes(_multi_page_pdf(pages), "uji.pdf")
    assert "BAB KHUSUS" in items[0].content and "BAB KHUSUS" in items[1].content
