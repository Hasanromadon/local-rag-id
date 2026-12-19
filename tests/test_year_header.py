"""Header kolom berisi tahun ('NO | URAIAN | REFF | 2024 | 2023') adalah header, bukan baris data.

Pada neraca komparatif, tanpa header ini nilai tiap baris tidak punya nama kolom dan model menebak kolom 2024 atau 2023."""
from app.services.table_records import _Carry, _is_header, rows_to_records

YEAR_HEADER = ["", "NO", "URAIAN", "REFF", "2024", "2023"]
ROWS = [
    YEAR_HEADER,
    ["", "296", "EKUITAS", "", "", ""],
    ["", "307", "Ekuitas untuk Dikonsolidasikan", "", "319.892.037.324,00", "244.086.870.849,00"],
    ["", "310", "JUMLAH EKUITAS", "", "837.403.679.701,11", "915.818.176.349,29"],
]


def test_a_row_of_text_labels_and_years_is_a_header():
    assert _is_header(["NO", "URAIAN", "REFF", "2024", "2023"])
    assert _is_header(["Uraian", "2024 (Rp)", "2023 (Rp)"]) is True
    assert _is_header(["Uraian", "2024", "2023", "2022"])


def test_year_header_names_the_value_columns():
    carry = _Carry()
    records = rows_to_records([list(r) for r in ROWS], carry)
    assert carry.header is not None and "2024" in carry.header and "2023" in carry.header
    row = next(r for r in records if "Dikonsolidasikan" in r)
    assert "2024: 319.892.037.324,00" in row and "2023: 244.086.870.849,00" in row


def test_year_header_carries_to_the_next_page_without_a_header():
    carry = _Carry()
    rows_to_records([list(r) for r in ROWS], carry)
    page2 = [["", "311", "KEWAJIBAN", "", "1.000,00", "2.000,00"]]
    records = rows_to_records([list(r) for r in page2], carry)
    assert records == ["NO: 311; URAIAN: KEWAJIBAN; 2024: 1.000,00; 2023: 2.000,00"]


def test_only_year_like_numbers_qualify():
    assert not _is_header(["Uraian", "REFF", "1.000", "2.000"])         # angka biasa: data
    assert not _is_header(["Uraian", "REFF", "12345", "2023"])          # bukan tahun
    assert not _is_header(["Uraian", "2024"])                           # satu tahun saja
    assert not _is_header(["Pemasaran", "2000", "#N/A"])                # data: satu angka mirip tahun
    assert not _is_header(["Uraian", "1950", "2024"])                   # tahun berjauhan: bukan perbandingan
    assert not _is_header(["NO 65", "Piutang Transfer", "REFF", "2024", "2023"])  # label bernomor: baris data yang menyatu
    assert not _is_header(["2024", "2023"])                             # tanpa label sama sekali


def test_a_repeated_header_row_with_an_empty_cell_is_not_a_data_row():
    carry = _Carry()
    rows_to_records([list(r) for r in ROWS], carry)
    page2 = [list(YEAR_HEADER), ["", "311", "KEWAJIBAN", "", "1.000,00", "2.000,00"]]
    records = rows_to_records(page2, carry)
    assert records == ["NO: 311; URAIAN: KEWAJIBAN; 2024: 1.000,00; 2023: 2.000,00"]


def test_a_sparse_row_or_a_bullet_label_is_not_a_year_header():
    assert not _is_header(["", "", "", "", "Uraian", "2024", "2023"])    # kurang dari separuh sel terisi
    assert not _is_header(["a.", "Uraian", "2024", "2023"])              # penanda butir, bukan label kolom
