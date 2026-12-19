"""Logika bersama: baris tabel mentah -> catatan mandiri "Kolom: nilai; ..."."""
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

_NUMERIC_RE = re.compile(r"^(?:Rp\.?\s*)?[\d.,\s%/\-]+$", re.IGNORECASE)
_NOT_HEADER_RE = re.compile(r"^\(?[0-9A-Za-z]{1,3}[.)]\)?$|^[-=+*\u2022]$")
# Sel judul kolom tahun: "2024", "2023 (Rp)", "TA 2024"
_YEAR_RE = re.compile(r"^(?:(?:TA|Tahun|Per)\s+)?(?:19|20)\d{2}(?:\s*\([^)]*\))?$", re.IGNORECASE)
_ROW_ID_RE = re.compile(r"^[A-Za-z]?\d{1,4}[A-Za-z]?$")
_MIN_ID_ROWS = 3  # baris data minimal yang membuktikan sebuah kolom berisi urutan nomor baris


@dataclass
class _Carry:
    header: Optional[List[str]] = None
    last_row: Dict[int, str] = field(default_factory=dict)
    title: Optional[str] = None  # judul tabel dari halaman pertamanya, dibawa ke halaman lanjutan
    title_page: int = 0  # halaman terakhir yang memuat tabel dengan judul itu (asli atau lanjutan)


def _clean(cell: Optional[str]) -> str:
    return re.sub(r"\s+", " ", cell).strip() if cell else ""


def _is_header(cells: List[str]) -> bool:
    filled = [c for c in cells if c]
    if not filled:
        return False
    # Header tabel berisi label ringkas; sel dengan kalimat naratif panjang (> 35 karakter) adalah data
    if any(len(c) > 35 for c in filled):
        return False
    if len(filled) * 2 >= len(cells) and _is_year_header(filled):
        return True
    return (
        len(filled) >= 2 and len(filled) * 2 >= len(cells)
        and not any(_NUMERIC_RE.match(c) or _NOT_HEADER_RE.match(c) for c in filled)
    )


def _is_year_header(filled: List[str]) -> bool:
    """Judul kolom neraca komparatif ('NO | URAIAN | REFF | 2024 | 2023'): label teks dan tahun.

    Label bersih dari angka: label bernomor ('NO 65') berarti header dan baris data pertama menyatu."""
    years = [c for c in filled if _YEAR_RE.match(c)]
    labels = [c for c in filled if not _YEAR_RE.match(c)]
    if not labels or any(any(ch.isdigit() for ch in c) or _NOT_HEADER_RE.match(c) for c in labels):
        return False
    # satu angka mirip tahun dalam baris data ("Pemasaran | 2000") bukan header; perbandingan butuh dua tahun berdekatan
    values = sorted({int(re.search(r"(?:19|20)\d{2}", c).group()) for c in years})
    return len(values) >= 2 and values[-1] - values[0] <= 10


def _row_id_in_sequence(cleaned: List[str], id_hits: Dict[int, int]) -> bool:
    """Sel nomor baris pada kolom yang sudah berisi urutan nomor: ini baris data, bukan header.

    Pada pindaian, baris dengan nilai strip dan nomor salah baca ('86' -> 'B6') hanya berisi nomor dan label teks,
    persis seperti header. Header palsu itu meracuni semua baris sesudahnya dan, lewat _Carry, halaman berikutnya."""
    return any(
        c and id_hits.get(i, 0) >= _MIN_ID_ROWS and _ROW_ID_RE.match(c)
        for i, c in enumerate(cleaned)
    )


def _is_hierarchical_parent(cells: List[str], ncols: int) -> bool:
    """Parent header memiliki sel bentang (colspan) sehingga jumlah sel terisi < ncols."""
    filled = [c for c in cells if c]
    if len(filled) < 2 or len(filled) >= ncols:
        return False
    if any(len(c) > 35 for c in filled):
        return False
    return not any(_NUMERIC_RE.match(c) or _NOT_HEADER_RE.match(c) for c in filled)


def _fuse_hierarchical_headers(parent_row: List[str], child_row: List[str]) -> List[str]:
    """Menggabungkan header bertingkat (parent-child) dengan forward-fill horizontal."""
    filled_parents: List[str] = []
    current_parent = ""
    for c in parent_row:
        if c:
            current_parent = c
        filled_parents.append(current_parent)

    fused: List[str] = []
    ncols = max(len(parent_row), len(child_row))
    for i in range(ncols):
        p = filled_parents[i] if i < len(filled_parents) else ""
        c = child_row[i] if i < len(child_row) else ""
        if p and c and p != c:
            fused.append(f"{p} - {c}")
        elif c:
            fused.append(c)
        elif p:
            fused.append(p)
        else:
            fused.append(f"Kolom {i + 1}")
    return fused


def rows_to_records(rows: List[List[Optional[str]]], carry: _Carry) -> List[str]:
    """Ubah baris mentah tabel menjadi catatan.

    Mendukung:
    1. Multi-tier hierarchical header fusion (SOP alur / pelaksana & mutu baku).
    2. Vertical carry-over untuk sel gabungan (merged cells).
    3. Row continuation merger untuk teks membungkus (wrapped multi-line rows).
    """
    records: List[str] = []
    ncols = max((len(r) for r in rows), default=0)
    if carry.header is not None and len(carry.header) != ncols:
        carry.header, carry.last_row = None, {}
    repeated_header = carry.header

    pending_header: Optional[List[str]] = None
    id_hits: Dict[int, int] = {}  # kolom -> jumlah baris data yang selnya berupa nomor baris

    for raw in rows:
        raw = list(raw) + [None] * (ncols - len(raw))
        cleaned = [_clean(c) for c in raw]
        if not any(cleaned):
            continue

        if ncols > 1 and cleaned[0] and all(c is None for c in raw[1:]):
            continue  # baris judul tabel (satu sel gabungan selebar tabel)

        # Deteksi Header Bertingkat (Hierarchical Header) vs Single Header Normal
        if carry.header is None and not _row_id_in_sequence(cleaned, id_hits):
            if pending_header is None:
                if _is_hierarchical_parent(cleaned, ncols):
                    pending_header = cleaned
                    continue
                elif _is_header(cleaned):
                    carry.header = [c or f"Kolom {i + 1}" for i, c in enumerate(cleaned)]
                    continue
            else:
                if _is_header(cleaned):
                    # Baris kedua adalah sub-header -> fuse parent & child
                    carry.header = _fuse_hierarchical_headers(pending_header, cleaned)
                    pending_header = None
                    continue
                else:
                    # Baris kedua bukan header -> pending adalah single header
                    carry.header = [c or f"Kolom {i + 1}" for i, c in enumerate(pending_header)]
                    pending_header = None

        if repeated_header is not None and [c or f"Kolom {i + 1}" for i, c in enumerate(cleaned)] == repeated_header:
            repeated_header = None
            continue  # header yang diulang di halaman berikutnya

        # Jika masih ada pending header sebelum data baris diproses
        if carry.header is None and pending_header is not None:
            carry.header = [c or f"Kolom {i + 1}" for i, c in enumerate(pending_header)]
            pending_header = None

        for i, c in enumerate(cleaned):
            if c and _ROW_ID_RE.match(c):
                id_hits[i] = id_hits.get(i, 0) + 1

        filled: List[str] = []
        for i, cell in enumerate(raw):
            value = cleaned[i]
            if cell is None and i in carry.last_row:
                value = carry.last_row[i]
            filled.append(value)
        carry.last_row = {i: v for i, v in enumerate(filled) if v}

        header = carry.header or [f"Kolom {i + 1}" for i in range(ncols)]
        generic = all(h.startswith("Kolom ") for h in header)
        if generic:
            values = [v for v in filled if v]
            if values:
                records.append(" | ".join(values))
            continue

        # Deteksi Baris Kelanjutan (Row Continuation / Wrapped Lines)
        # Kasus: Kolom nomor/kunci kosong, kolom metrik akhir kosong, hanya ada teks aktivitas
        is_continuation = (
            len(records) > 0
            and not cleaned[0]  # Kolom No kosong
            and sum(1 for c in cleaned if c) == 1  # Hanya 1 sel yang terisi teks (misal Aktivitas)
            and any(filled[i] for i in range(1, len(filled) - 1))
        )

        if is_continuation:
            # Ambil sel yang terisi dan gabungkan ke teks di record sebelumnya
            extra_text = " ".join(c for c in cleaned if c)
            if extra_text and records:
                records[-1] = f"{records[-1]} {extra_text}"
            continue

        parts = [f"{h}: {v}" for h, v in zip(header, filled) if v]
        if parts:
            records.append("; ".join(parts))

    return records
