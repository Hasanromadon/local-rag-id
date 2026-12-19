"""Baris nomor baris pada urutan nomor bukan header.

Pada pindaian, baris data yang nilainya strip ('-') dan nomornya salah baca ('B6') hanya berisi dua sel teks, sehingga
tampak seperti header. Header palsu itu lalu terbawa ke halaman-halaman berikutnya lewat _Carry yang dipakai seluruh dokumen."""
from app.services.table_records import _Carry, rows_to_records

# halaman neraca lanjutan: judul kolom berisi angka tahun, jadi bukan header menurut _is_header
CONTINUATION = [
    ["", "NO 65", "Piutang Transfer Pemerintah Pusat", "REFF", "2024", "2023"],
    ["", "66", "Piutang Dana Perimbangan", "", "", ""],
    ["", "67", "Piutang Insentif Fiskal", "", "", ""],
    ["", "68", "Piutang Dana Bagi Hasil", "", "", ""],
    ["", "B6", "Beban Dibayar Dimuka-Sewa", "", "", ""],  # baris 86: nomor salah baca, nilai strip
    ["", "88", "Persediaan", "", "259.302.190,00", "756.336.000,00"],
    ["", "93", "JUMLAH ASET LANCAR", "", "437.612.467,56", "1.064.458.203,43"],
]


def test_a_data_row_with_two_text_cells_is_not_taken_as_the_header():
    carry = _Carry()
    records = rows_to_records([list(r) for r in CONTINUATION], carry)
    assert carry.header is None
    assert not any("Beban Dibayar Dimuka-Sewa:" in r for r in records)
    assert any("437.612.467,56" in r and "JUMLAH ASET LANCAR" in r for r in records)


def test_a_false_header_does_not_leak_into_the_next_page():
    carry = _Carry()
    rows_to_records([list(r) for r in CONTINUATION], carry)
    nxt = [["", "NO 213", "URAIAN", "REFF", "2024", "2023"], ["", "287", "Utang kepada Masyarakat", "", "1.000,00", "2.000,00"]]
    records = rows_to_records(nxt, carry)
    assert not any("Beban Dibayar Dimuka-Sewa" in r for r in records)


def test_a_real_header_before_the_data_is_still_detected():
    carry = _Carry()
    rows = [["Nama", "Jabatan", "Unit"], ["Ani", "Kepala", "Bagian A"], ["Budi", "Staf", "Bagian B"]]
    records = rows_to_records(rows, carry)
    assert carry.header == ["Nama", "Jabatan", "Unit"]
    assert records[0] == "Nama: Ani; Jabatan: Kepala; Unit: Bagian A"


def test_a_two_tier_header_before_the_data_is_still_detected():
    carry = _Carry()
    rows = [["", "Pelaksana", "", "Mutu Baku", ""], ["No", "Kabag", "Staf", "Waktu", "Output"], ["1", "ya", "tidak", "5 hari", "surat"]]
    rows_to_records(rows, carry)
    assert carry.header and "Pelaksana - Kabag" in carry.header


def test_a_header_row_in_the_middle_of_a_form_table_is_still_detected():
    """Form SOP: baris judul/nomor dokumen dulu, baru header 'Dasar Hukum | Kualifikasi Pelaksana' di tengah tabel."""
    carry = _Carry()
    rows = [
        ["KEMENTERIAN KELAUTAN DAN PERIKANAN SEKRETARIAT JENDERAL BIRO HUKUM", "Nomor SOP : SOP.006/SJ.4/XI/2024"],
        ["KEMENTERIAN KELAUTAN DAN PERIKANAN SEKRETARIAT JENDERAL BIRO HUKUM", "Tanggal Pembuatan : 19 November 2024"],
        ["KEMENTERIAN KELAUTAN DAN PERIKANAN SEKRETARIAT JENDERAL BIRO HUKUM", "Nama SOP : Publikasi Peraturan"],
        ["Dasar Hukum", "Kualifikasi Pelaksana"],
        ["Permen KP Nomor 43 Tahun 2021", "Memahami peraturan terkait JDIH"],
    ]
    records = rows_to_records(rows, carry)
    assert carry.header == ["Dasar Hukum", "Kualifikasi Pelaksana"]
    assert records[-1] == "Dasar Hukum: Permen KP Nomor 43 Tahun 2021; Kualifikasi Pelaksana: Memahami peraturan terkait JDIH"


def test_a_row_number_needs_an_established_sequence_to_veto_a_header():
    """Dua nomor baris belum membuktikan urutan: baris dengan tampilan header tetap boleh jadi header."""
    carry = _Carry()
    rows = [["1", "Alpha", "x"], ["2", "Beta", "y"], ["B3", "Nama Barang", "Keterangan"], ["4", "Delta", "z"]]
    rows_to_records(rows, carry)
    assert carry.header == ["B3", "Nama Barang", "Keterangan"]
