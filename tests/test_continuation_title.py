"""Halaman tabel lanjutan membawa judul tabel dari halaman pertamanya.

Neraca atau lampiran yang melintasi beberapa halaman hanya memuat judul ("NERACA ... Per 31 Desember 2024") di halaman
pertama; halaman lanjutan berisi baris angka saja, sehingga potongannya tidak punya konteks untuk ditemukan."""
from app.services.layout_tables import layout_page
from app.services.table_extractor import PageTables, apply_continuation_title
from app.services.table_records import _Carry
from tests.test_layout_tables import _prose, _row, _table_words


def _pt(text="1 | a | 10", table_count=1, heading=""):
    return PageTables(text=text, table_count=table_count, row_count=1, heading=heading)


def test_heading_is_the_prose_right_above_the_table():
    assert layout_page(_table_words()).heading == "Daftar Tunjangan Karyawan"


def test_table_at_the_top_of_the_page_has_no_heading():
    words = _row(130, [(50, "Jabatan"), (200, "Kota"), (330, "Nilai")])
    words += _row(150, [(50, "Staf"), (200, "Jakarta"), (330, "1.500.000")])
    words += _row(170, [(50, "Manajer"), (200, "Bandung"), (330, "2.750.000")])
    words += _row(190, [(50, "Direktur"), (200, "Surabaya"), (330, "5.000.000")])
    assert layout_page(words).heading == ""


def test_a_long_block_of_prose_above_the_table_is_not_a_heading():
    words = []
    for k in range(7):
        words += _prose(20 + k * 14, "baris narasi nomor %d dari paragraf pembuka halaman ini" % k)
    words += [w for w in _table_words() if w.top >= 130]
    assert layout_page(words).heading == ""


def test_title_is_carried_to_consecutive_continuation_pages():
    carry = _Carry()
    p1 = _pt(heading="NERACA Per 31 Desember 2024")
    p2, p3 = _pt(), _pt()
    apply_continuation_title(p1, 1, carry)
    apply_continuation_title(p2, 2, carry)
    apply_continuation_title(p3, 3, carry)
    assert p1.text == "1 | a | 10"
    assert p2.text.startswith("NERACA Per 31 Desember 2024 (lanjutan)\n")
    assert p3.text.startswith("NERACA Per 31 Desember 2024 (lanjutan)\n")


def test_a_new_heading_replaces_the_carried_title():
    carry = _Carry()
    apply_continuation_title(_pt(heading="NERACA 2024"), 1, carry)
    p2 = _pt(heading="LAPORAN OPERASIONAL 2024")
    p3 = _pt()
    apply_continuation_title(p2, 2, carry)
    apply_continuation_title(p3, 3, carry)
    assert p2.text == "1 | a | 10"
    assert p3.text.startswith("LAPORAN OPERASIONAL 2024 (lanjutan)")


def test_a_gap_page_or_a_page_without_a_table_ends_the_carry():
    carry = _Carry()
    apply_continuation_title(_pt(heading="NERACA 2024"), 1, carry)
    gap = _pt()
    apply_continuation_title(gap, 3, carry)  # halaman 2 bukan halaman tabel
    assert gap.text == "1 | a | 10"
    prose_page = _pt(text="paragraf", table_count=0)
    apply_continuation_title(prose_page, 4, carry)
    assert prose_page.text == "paragraf"


def test_no_title_means_nothing_is_added():
    carry = _Carry()
    p = _pt()
    apply_continuation_title(p, 1, carry)
    assert p.text == "1 | a | 10"


def test_ruled_scan_table_exposes_the_title_above_it():
    """Jalur lattice (pindaian bergaris), jalur yang dipakai neraca hasil OCR."""
    from app.services.scan_rules import RuleMap
    from tests.test_layout_tables import _horizontal_mask

    words = _prose(-30, "NERACA KOMPARATIF Per 31 Desember 2024")
    words += _row(20, [(10, "NO"), (100, "PROVINSI"), (300, "NILAI")])
    words += _row(60, [(10, "1"), (300, "1.000.000")])
    words += _row(100, [(10, "2"), (100, "BANTEN"), (300, "2.000.000")])
    words += _row(140, [(10, "3"), (300, "3.000.000")])
    words += _row(180, [(10, "4"), (100, "RIAU"), (300, "4.000.000")])
    words += _row(220, [(10, "5"), (300, "5.000.000")])
    verticals = [(5, 0, 260), (60, 0, 260), (260, 0, 260), (400, 0, 260)]
    mask = _horizontal_mask(300, 420, [(45, 5, 400), (85, 5, 60), (85, 260, 400), (125, 5, 60), (125, 260, 400),
                                       (165, 5, 400), (205, 5, 60), (205, 260, 400)])
    layout = layout_page(words, rules=RuleMap(verticals=verticals, horizontal_mask=mask))
    assert layout.table_count == 1
    assert layout.heading == "NERACA KOMPARATIF Per 31 Desember 2024"


def test_heading_rejects_numeric_and_too_short_text():
    from app.services.layout_tables import heading_of

    assert heading_of(["837.403.679.701,11 915.818.176.349,29"]) == ""   # hanya angka
    assert heading_of(["ASET"]) == ""                                       # label bagian, bukan judul
    assert heading_of(["KEWAJIBAN"]) == ""
    assert heading_of(["NERACA KOMPARATIF Per 31 Desember 2024"]) == "NERACA KOMPARATIF Per 31 Desember 2024"


def _ruled_page(title_cells, first_rows):
    """Halaman bergaris: baris judul di dalam grid (satu-dua sel), lalu header berkolom banyak, lalu data."""
    from app.services.scan_rules import RuleMap
    from tests.test_layout_tables import _horizontal_mask

    words = list(title_cells)
    words += first_rows
    words += _row(140, [(10, "1"), (300, "1.000.000")])
    words += _row(180, [(10, "2"), (100, "BANTEN"), (300, "2.000.000")])
    words += _row(220, [(10, "3"), (300, "3.000.000")])
    words += _row(260, [(10, "4"), (100, "RIAU"), (300, "4.000.000")])
    verticals = [(5, 0, 300), (60, 0, 300), (260, 0, 300), (400, 0, 300)]
    mask = _horizontal_mask(340, 420, [(45, 5, 400), (85, 5, 400), (125, 5, 400), (165, 5, 400), (205, 5, 400), (245, 5, 400)])
    return layout_page(words, rules=RuleMap(verticals=verticals, horizontal_mask=mask))


def test_title_rows_inside_the_grid_become_the_heading():
    layout = _ruled_page(
        _row(20, [(100, "NERACA"), (150, "KOMPARATIF"), (230, "2024")]),
        _row(60, [(10, "NO"), (100, "URAIAN"), (300, "NILAI")]),
    )
    assert layout.table_count == 1
    assert layout.heading.startswith("NERACA KOMPARATIF")


def test_a_first_data_row_with_a_row_number_is_not_a_title():
    layout = _ruled_page(
        _row(20, [(10, "66"), (100, "Piutang Dana Perimbangan")]),
        _row(60, [(10, "67"), (100, "Piutang Insentif Fiskal"), (300, "5.000")]),
    )
    assert layout.heading == ""
