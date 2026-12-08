"""Urutan baca halaman dua kolom (makalah, laporan): kolom kiri selesai dulu, baru kolom kanan.

Ekstraksi teks berbasis tata letak menaruh kedua kolom berdampingan pada satu baris ("... abilities for LLMs and  time, often
suffering ..."), sehingga kalimat dan daftar tercecer dan tak ada potongan yang memuat satu butir pikiran utuh. Modul murni
(geometri kata), tanpa I/O. Halaman yang bukan dua kolom prosa (satu kolom, tabel, angka) dikembalikan None dan memakai jalur lama.
"""
import re
from statistics import median
from typing import List, Optional, Tuple

from app.services.layout_tables import Line, Word, group_lines

MIN_WORDS = 60
MIN_GUTTER = 8.0           # pt, lebar minimal lorong antar kolom
CENTRAL_BAND = (0.30, 0.70)  # lorong dicari di tengah halaman
MIN_GUTTER_LINES = 0.55    # sebagian besar baris ber-kata harus punya celah di lorong yang sama
MIN_WORDS_PER_SIDE = 4.5   # kolom prosa: rata-rata kata per baris, di SETIAP sisi
MAX_NUMERIC_RATIO = 0.25   # tabel angka bukan kolom prosa
_NUMERIC = re.compile(r"^[\(\-]?\d[\d.,%/\)]*$")
_EDGE = 2.0                # pt, toleransi kata yang menyentuh titik tengah
MIN_LINE_GAP = 6.0         # pt, celah minimal pada satu baris agar dianggap lorong (bukan spasi antar-kata)
_PARAGRAPH_GAP = 1.5       # jarak antar-baris (kelipatan median) yang dianggap pergantian paragraf


def _central_gap(line: Line, lo: float, hi: float) -> Optional[Tuple[float, float]]:
    """Celah horizontal terlebar antar kata berurutan yang berada di pita tengah halaman, atau None."""
    best: Optional[Tuple[float, float]] = None
    for a, b in zip(line.words, line.words[1:]):
        g0, g1 = a.x1, b.x0
        if g1 - g0 >= MIN_GUTTER and g0 >= lo - 1 and g1 <= hi + 1 and (best is None or g1 - g0 > best[1] - best[0]):
            best = (g0, g1)
    return best


def _gutter(lines: List[Line], page_width: float) -> Optional[float]:
    """Titik tengah lorong (pt), atau None bila sebagian besar baris tidak punya celah lorong di tempat yang sama."""
    lo, hi = page_width * CENTRAL_BAND[0], page_width * CENTRAL_BAND[1]
    wordy = [ln for ln in lines if len(ln.words) >= 6]
    if not wordy:
        return None
    gaps = [g for g in (_central_gap(ln, lo, hi) for ln in wordy) if g]
    if len(gaps) / len(wordy) < MIN_GUTTER_LINES:
        return None
    return median((g[0] + g[1]) / 2 for g in gaps)


PROJECTION_TOLERANCE = 0.04   # porsi kata yang boleh melintasi lorong (baris selebar halaman: judul, keterangan, persamaan)
MIN_PROJECTION_GUTTER = 10.0  # pt, lebar minimal lorong hasil proyeksi
MIN_SIDE_SHARE = 0.25         # tiap kolom minimal memuat porsi kata ini (jalur proyeksi)
MIN_SIDE_ROWS = 4


def _projection_gutter(words: List[Word], page_width: float) -> Optional[float]:
    """Titik tengah lorong dari proyeksi horizontal kata, atau None.

    Pencarian per-baris (`_gutter`) mensyaratkan baris kiri dan kanan sejajar. Bila satu kolom punya persamaan, gambar, atau spasi
    paragraf yang berbeda, garis dasar kedua kolom bergeser dan tiap baris hanya berisi satu sisi. Proyeksi tidak peduli garis
    dasar: ia mencari pita vertikal di tengah halaman yang nyaris tak dilintasi kata. Baris selebar halaman (judul, keterangan)
    menambah hitungan pada setiap titik pita, jadi ada toleransi."""
    lo, hi = int(page_width * CENTRAL_BAND[0]), int(page_width * CENTRAL_BAND[1])
    if hi <= lo or not words:
        return None
    allowed = max(2, int(PROJECTION_TOLERANCE * len(words)))
    crossing = [0] * (hi - lo)
    for w in words:
        for x in range(max(lo, int(w.x0)), min(hi, int(w.x1) + 1)):
            crossing[x - lo] += 1
    best_len = best_start = run = 0
    for i, c in enumerate(crossing):
        run = run + 1 if c <= allowed else 0
        if run > best_len:
            best_len, best_start = run, i - run + 1
    if best_len < MIN_PROJECTION_GUTTER:
        return None
    return lo + best_start + best_len / 2


def _split(line: Line, center: float) -> Optional[Tuple[List[Word], List[Word]]]:
    """(kiri, kanan) untuk baris yang menghormati lorong; None untuk baris selebar halaman (judul, keterangan gambar).

    Baris selebar halaman: ada kata yang melintasi titik tengah, atau kata kiri dan kanan nyaris bersentuhan (hanya spasi
    antar-kata, bukan lorong). Tepi kanan kolom kiri tidak rata, jadi yang diperiksa adalah celah pada baris itu sendiri."""
    left = [w for w in line.words if (w.x0 + w.x1) / 2 < center]
    right = [w for w in line.words if (w.x0 + w.x1) / 2 >= center]
    if any(w.x0 < center - _EDGE and w.x1 > center + _EDGE for w in line.words):
        return None
    if left and right and right[0].x0 - left[-1].x1 < MIN_LINE_GAP:
        return None
    return left, right


SPREAD_ASPECT = (1.25, 1.65)  # lebar/tinggi: 2 x A4 = 1,41; 2 x letter = 1,55. Slide 16:9 (1,78) tidak termasuk
SPREAD_MIN_WORDS = 80
SPREAD_CORRIDOR = 15.0        # pt, setengah lebar lorong tengah yang harus bebas kata
SPREAD_MIN_SIDE = 0.15        # tiap halaman harus memuat sedikitnya porsi kata ini


def spread_gutter(words: List[Word], page_width: float, page_height: float) -> Optional[float]:
    """Titik lipatan (pt) bila lembar ini dua halaman berdampingan, atau None.

    Pracetak laporan (mis. A3 lanskap berisi dua halaman A4) membuat ekstraksi teks mencampur baris halaman kiri dan kanan.
    Ciri lembar ganda: rasio lanskap sekitar 1,4-1,55 dan lorong tengah KOSONG sepanjang lembar (tidak satu kata pun melintas),
    dengan isi di kedua sisi. Judul di tengah, tabel lebar, atau slide (isi melintasi tengah) tidak lolos."""
    if page_height <= 0 or not (SPREAD_ASPECT[0] <= page_width / page_height <= SPREAD_ASPECT[1]):
        return None
    if len(words) < SPREAD_MIN_WORDS:
        return None
    center = page_width / 2
    lo, hi = center - SPREAD_CORRIDOR, center + SPREAD_CORRIDOR
    if any(w.x1 > lo and w.x0 < hi for w in words):
        return None
    left = sum(1 for w in words if (w.x0 + w.x1) / 2 < center)
    right = len(words) - left
    if min(left, right) < SPREAD_MIN_SIDE * len(words):
        return None
    return center


def order_columns(words: List[Word], page_width: float, tolerant: bool = False) -> Optional[str]:
    """Teks dengan urutan baca dua kolom, atau None bila halaman bukan dua kolom prosa.

    `tolerant=True` menambah pencarian lorong lewat proyeksi untuk kolom yang barisnya tidak sejajar. Pemanggil hanya
    memakainya untuk halaman tanpa tabel: baris tabel yang tidak melintasi lorong ikut terpisah kiri-kanan dan angka tabel
    terlepas dari barisnya."""
    if len(words) < MIN_WORDS:
        return None
    lines = group_lines(words)
    gutter = _gutter(lines, page_width)
    projected = gutter is None
    if projected and tolerant:
        gutter = _projection_gutter(words, page_width)
    if gutter is None:
        return None
    split = [_split(ln, gutter) for ln in lines]

    cols = [s for s in split if s is not None]
    both = [s for s in cols if s[0] and s[1]]
    if projected:
        # Garis dasar kolom tidak sejajar: baris kebanyakan satu sisi, jadi syaratnya per kolom, bukan per baris dua sisi
        rows_left, rows_right = [s[0] for s in cols if s[0]], [s[1] for s in cols if s[1]]
        if len(rows_left) < MIN_SIDE_ROWS or len(rows_right) < MIN_SIDE_ROWS:
            return None
        n_left, n_right = sum(len(r) for r in rows_left), sum(len(r) for r in rows_right)
        if min(n_left, n_right) < MIN_SIDE_SHARE * (n_left + n_right):
            return None
        # Baris dua sisi yang salah satu sisinya pendek atau berangka adalah baris tabel (nama + nilai); memisahkannya kiri-kanan
        # melepaskan angka dari namanya, jadi halaman seperti itu ditolak seluruhnya.
        tableish = [s for s in both if min(len(s[0]), len(s[1])) <= 2
                    or sum(1 for w in s[1] if _NUMERIC.match(w.text)) * 2 > len(s[1])]
        if len(tableish) >= 2:
            return None
        sides = [rows_left, rows_right]
        tokens = [w.text for rows in sides for r in rows for w in r]
    else:
        if len(both) < 0.4 * len(lines) or len(both) < 4:
            return None
        sides = [[s[0] for s in both], [s[1] for s in both]]
        tokens = [w.text for s in both for side in s for w in side]
    # Kolom prosa punya baris panjang di KEDUA sisi; pasangan "label ... = nilai" punya sisi kanan pendek, dan memisahkannya
    # (semua label dulu, nilainya kemudian) merusak hubungan keduanya. Periksa tiap sisi sendiri-sendiri. Median, bukan rata-rata:
    # akhir paragraf yang pendek tidak boleh menggugurkan kolom prosa yang sebenarnya.
    if min(median(len(r) for r in rows) for rows in sides) < MIN_WORDS_PER_SIDE:
        return None
    if sum(1 for t in tokens if _NUMERIC.match(t)) / max(len(tokens), 1) > MAX_NUMERIC_RATIO:
        return None

    pitches = [b.words[0].center_y - a.words[0].center_y for a, b in zip(lines, lines[1:]) if b.words[0].center_y > a.words[0].center_y]
    pitch = median(pitches) if pitches else 0.0

    out: List[str] = []
    region_left: List[List[Word]] = []
    region_right: List[List[Word]] = []

    def column_text(rows: List[List[Word]]) -> List[str]:
        text: List[str] = []
        prev = None
        for row in rows:
            top = row[0].center_y
            if prev is not None and pitch and top - prev > _PARAGRAPH_GAP * pitch:
                text.append("")
            text.append(" ".join(w.text for w in row))
            prev = top
        return text

    def flush() -> None:
        if region_left or region_right:
            out.extend(column_text(region_left))
            if region_left and region_right:
                out.append("")
            out.extend(column_text(region_right))
        region_left.clear()
        region_right.clear()

    for ln, s in zip(lines, split):
        if s is None:  # baris selebar halaman (judul, keterangan gambar): memutus wilayah dua kolom
            flush()
            out.append(ln.text)
            continue
        left, right = s
        if left:
            region_left.append(left)
        if right:
            region_right.append(right)
    flush()
    return "\n".join(out).strip()
