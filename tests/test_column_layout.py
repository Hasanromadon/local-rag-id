"""Urutan baca dua kolom: kolom kiri selesai dulu, baru kanan; satu kolom, tabel angka, dan baris selebar halaman aman."""
import pytest

from app.services.column_layout import order_columns
from app.services.layout_tables import Word

W = 612.0


def _line(y, text, x0, x1=None):
    """Satu baris kata berjarak rata dari x0; x1 menentukan lebar total."""
    parts = text.split()
    x1 = x1 or x0 + 7.0 * len(parts) * 5
    step = (x1 - x0) / len(parts)
    return [Word(p, x0 + i * step, x0 + i * step + step - 3, y, y + 10) for i, p in enumerate(parts)]


def _two_columns(n=12, start_y=100.0, tag=""):
    words = []
    for i in range(n):
        y = start_y + i * 12
        words += _line(y, f"kiri{tag} baris {i} isi kalimat panjang demi demi", 50, 285)
        words += _line(y, f"kanan{tag} baris {i} isi kalimat panjang demi demi", 325, 560)
    return words


def test_two_column_page_reads_left_column_then_right():
    text = order_columns(_two_columns(), W)
    lines = text.splitlines()
    assert text is not None
    left = [i for i, l in enumerate(lines) if l.startswith("kiri")]
    right = [i for i, l in enumerate(lines) if l.startswith("kanan")]
    assert len(left) == 12 and len(right) == 12
    assert max(left) < min(right), "seluruh kolom kiri harus mendahului kolom kanan"
    assert [lines[i].split()[2] for i in left] == [str(i) for i in range(12)]


def test_full_width_line_breaks_the_column_region_in_place():
    words = _line(80, "Judul selebar halaman yang melintasi kedua kolom sekaligus di atas", 50, 560)
    words += _two_columns(6, 100.0, "A")
    words += _line(180, "Gambar satu keterangan selebar halaman yang melintasi kedua kolom sekaligus", 50, 560)
    words += _two_columns(6, 200.0, "B")
    lines = order_columns(words, W).splitlines()
    idx = lambda prefix: [i for i, l in enumerate(lines) if l.startswith(prefix)]
    assert idx("Judul")[0] < min(idx("kiriA")) and idx("Gambar")[0] > max(idx("kananA")) and idx("Gambar")[0] < min(idx("kiriB"))
    assert max(idx("kiriA")) < min(idx("kananA")) and max(idx("kiriB")) < min(idx("kananB"))


def test_single_column_page_is_left_to_the_normal_path():
    words = []
    for i in range(30):
        words += _line(100 + i * 12, "ini satu kolom penuh dengan banyak kata yang mengalir sepanjang halaman tanpa lorong", 60, 550)
    assert order_columns(words, W) is None


def test_numeric_table_is_not_treated_as_columns():
    words = []
    for i in range(20):
        y = 100 + i * 12
        words += _line(y, f"Kabupaten Bekasi {i}", 50, 200) + _line(y, "5,999,443.00 12,5 3.100.000 77", 330, 560)
    assert order_columns(words, W) is None


def test_too_few_words_returns_none():
    assert order_columns(_line(100, "hanya beberapa kata", 50), W) is None


def test_label_value_pairs_are_not_split_into_labels_then_values():
    """Contoh hitungan 'label ... = nilai': sisi kanan pendek, jadi bukan dua kolom prosa (memisahkannya merusak pasangan)."""
    words = []
    for i in range(20):
        y = 100 + i * 12
        words += _line(y, f"Nilai Jual Objek Pajak Bumi dan Bangunan bagian nomor {i}", 50, 285)
        words += _line(y, "= Rp5.000.000,00", 325, 400)
    assert order_columns(words, W) is None


# --- Kolom yang barisnya tidak sejajar (mis. persamaan, gambar, atau spasi paragraf berbeda di salah satu kolom) ---

def _two_columns_offset(n=14, offset=6.0, start_y=100.0, tag="", right_text=None):
    """Kolom kanan bergeser `offset` pt: baris kiri dan kanan tidak lagi berada pada satu garis dasar."""
    words = []
    for i in range(n):
        y = start_y + i * 12
        words += _line(y, f"kiri{tag} baris {i} isi kalimat panjang demi demi", 50, 285)
        text = right_text(i) if right_text else f"kanan{tag} baris {i} isi kalimat panjang demi demi"
        words += _line(y + offset, text, 325, 560)
    return words


def _order_of(text, tags=("kiri", "kanan")):
    lines = [ln for ln in text.splitlines() if ln.strip()]
    seen = [t for ln in lines for t in tags if ln.startswith(t)]
    return [t for i, t in enumerate(seen) if i == 0 or seen[i - 1] != t]


def test_misaligned_columns_are_still_read_column_by_column():
    text = order_columns(_two_columns_offset(), W, tolerant=True)
    assert text is not None
    assert _order_of(text) == ["kiri", "kanan"], "kolom kiri harus selesai dulu, tanpa terselip baris kanan"
    left = [ln for ln in text.splitlines() if ln.startswith("kiri")]
    assert [int(ln.split()[2]) for ln in left] == list(range(14))


def test_misaligned_columns_with_full_width_title_and_caption_between_regions():
    words = _line(70, "Judul selebar halaman yang melintasi kedua kolom sekaligus di atas", 50, 560)
    words += _two_columns_offset(5, 6.0, 100.0, "A")
    words += _line(190, "Gambar 1 keterangan selebar halaman yang melintasi kedua kolom sekaligus", 50, 560)
    words += _two_columns_offset(5, 6.0, 215.0, "B")
    text = order_columns(words, W, tolerant=True)
    assert text is not None
    assert _order_of(text, ("Judul", "Gambar", "kiriA", "kananA", "kiriB", "kananB")) == [
        "Judul", "kiriA", "kananA", "Gambar", "kiriB", "kananB",
    ]


def test_short_lines_at_paragraph_ends_do_not_disqualify_a_prose_column():
    def right(i):
        return f"kanan baris {i} ya" if i % 5 in (2, 4) else f"kanan baris {i} isi kalimat panjang demi demi demi"
    text = order_columns(_two_columns_offset(right_text=right), W, tolerant=True)
    assert text is not None and _order_of(text) == ["kiri", "kanan"]


def test_misaligned_label_value_table_is_not_split_into_columns():
    words = []
    for i in range(16):
        words += _line(100 + i * 12, f"label{i} nama", 50, 140)
        words += _line(106 + i * 12, f"= nilai{i}", 330, 400)
    assert order_columns(words, W, tolerant=True) is None


def test_misaligned_numeric_table_is_not_treated_as_prose_columns():
    words = []
    for i in range(16):
        words += _line(100 + i * 12, " ".join(str(1000 + i * 7 + j) for j in range(7)), 50, 285)
        words += _line(106 + i * 12, " ".join(str(2000 + i * 5 + j) for j in range(7)), 325, 560)
    assert order_columns(words, W, tolerant=True) is None


def test_single_wide_column_with_a_few_gaps_is_not_split():
    words = []
    for i in range(30):
        words += _line(100 + i * 12, "satu kolom penuh dengan banyak kata yang melintasi tengah halaman seluruhnya ya", 50, 560)
    assert order_columns(words, W, tolerant=True) is None


def test_strict_mode_does_not_use_the_projection_path():
    """Tanpa tolerant, kolom yang tidak sejajar tetap ditolak: jalur proyeksi hanya untuk halaman tanpa tabel."""
    assert order_columns(_two_columns_offset(), W) is None


def test_misaligned_columns_next_to_a_table_block_are_not_split():
    """Baris tabel (dua sisi, satu sisi pendek dan berangka) di halaman dengan kolom tak sejajar: seluruh halaman ditolak,
    karena memisah kiri-kanan melepaskan angka dari namanya."""
    words = _two_columns_offset(n=16, start_y=200.0)
    for i, (label, a, b) in enumerate([("Pajak penghasilan", "1.718,03", "1.867,87"), ("Bea dan cukai", "303,19", "286,34"),
                                       ("PNBP", "441,38", "612,59"), ("Hibah", "0,4", "16,96"), ("Jumlah", "2.463", "2.783,78")]):
        y = 60 + i * 12
        words += _line(y, label + " " + a, 50, 200)
        words += _line(y, b, 330, 380)
    assert order_columns(words, W, tolerant=True) is None


def test_chance_aligned_prose_lines_do_not_count_as_table_rows():
    """Dua baris prosa yang kebetulan sejajar (kedua sisi panjang dan tanpa angka) tidak menggugurkan kolom."""
    words = _two_columns_offset(n=14)
    words += _line(300, "kiri baris khusus isi kalimat panjang demi demi demi", 50, 285)
    words += _line(300, "kanan baris khusus isi kalimat panjang demi demi demi", 325, 560)
    text = order_columns(words, W, tolerant=True)
    assert text is not None
