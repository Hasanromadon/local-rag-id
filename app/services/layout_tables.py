"""Deteksi tabel tanpa garis dari posisi kata (PDF digital maupun hasil OCR).

Kata dikelompokkan menjadi baris, baris dipecah menjadi sel berdasarkan celah horizontal besar,
lalu kolom ditentukan dari proyeksi sel pada sumbu-x. Blok baru dianggap tabel bila cukup baris,
kolom, dan ada bukti struktur (kolom numerik atau baris judul)."""

from dataclasses import dataclass, field
from statistics import median
from typing import List, Optional, Tuple

from app.services.table_records import _Carry, rows_to_records
from app.services.numeric_normalizer import (
    _is_numeric,
    _is_amount,
    normalize_numeric_columns,
)
from app.services.layout_lattice import lattice_layout
from app.services.spatial_table_builder import (
    _column_ranges,
    _build_rows,
    _aligned_columns,
    _ranges_from_rules,
    _fill_merged_groups,
)

MIN_TABLE_ROWS = 3
MIN_COLUMNS = 2


@dataclass
class Word:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    conf: Optional[float] = None

    @property
    def height(self) -> float:
        return max(self.bottom - self.top, 0.1)

    @property
    def center_y(self) -> float:
        return (self.top + self.bottom) / 2


@dataclass
class Cell:
    text: str
    x0: float
    x1: float


@dataclass
class Line:
    words: List[Word]

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)


@dataclass
class TableBlock:
    first_line: int
    last_line: int
    rows: List[List[str]]
    spans: List[Tuple[float, float]] = field(default_factory=list)


@dataclass
class PageLayout:
    text: str
    table_count: int = 0
    row_count: int = 0
    mean_confidence: Optional[float] = None
    bboxes: List[List[float]] = field(default_factory=list)
    heading: str = ""  # baris prosa tepat di atas tabel pertama (judul tabel), bila pendek


HEADING_MAX_LINES = 5
HEADING_MAX_CHARS = 400
HEADING_MIN_CHARS = 12


def heading_of(lines: List[str]) -> str:
    """Judul tabel = prosa di atas tabel bila hanya beberapa baris pendek; blok narasi panjang bukan judul."""
    lines = [ln.strip() for ln in lines if ln and ln.strip()]
    if not lines or len(lines) > HEADING_MAX_LINES:
        return ""
    text = " ".join(lines)
    tokens = text.split()
    numeric = sum(1 for tok in tokens if any(ch.isdigit() for ch in tok))
    # label bagian satu kata ("ASET") dan deretan angka bukan judul
    if len(text) > HEADING_MAX_CHARS or len(text) < HEADING_MIN_CHARS or len(tokens) < 2 or numeric * 2 > len(tokens):
        return ""
    return text


def group_lines(words: List[Word]) -> List[Line]:
    words = [w for w in words if w.text.strip()]
    if not words:
        return []
    tol = max(1.0, 0.5 * median(w.height for w in words))
    ordered = sorted(words, key=lambda w: (w.center_y, w.x0))
    lines: List[List[Word]] = []
    centers: List[float] = []
    for w in ordered:
        if lines and abs(w.center_y - centers[-1]) <= tol:
            lines[-1].append(w)
            centers[-1] = sum(x.center_y for x in lines[-1]) / len(lines[-1])
        else:
            lines.append([w])
            centers.append(w.center_y)
    return [Line(sorted(ws, key=lambda w: w.x0)) for ws in lines]


def split_cells(line: Line, gap_threshold: float) -> List[Cell]:
    cells: List[Cell] = []
    for w in line.words:
        if cells and w.x0 - cells[-1].x1 <= gap_threshold:
            last = cells[-1]
            cells[-1] = Cell(f"{last.text} {w.text}", last.x0, max(last.x1, w.x1))
        else:
            cells.append(Cell(w.text, w.x0, w.x1))
    return cells


def _extend_trailing_continuations(lines, all_cells, candidate, pitches, max_pitch, i, j, rules, med) -> int:
    """Sertakan baris-baris lanjutan (teks terbungkus) tepat setelah baris tabel terakhir."""
    n = len(lines)
    first_col_end = min(c.x1 for k in range(i, j + 1) if candidate[k] for c in all_cells[k][:1])
    while j + 1 < n and not candidate[j + 1] and pitches[j] <= max_pitch and len(all_cells[j + 1]) == 1:
        cell = all_cells[j + 1][0]
        if cell.x0 <= first_col_end + med or _is_numeric(cell.text) or len(lines[j + 1].words) > 5:
            break
        j += 1
    return j


def _is_table(rows: List[List[str]], ncols: int, text_only_ok: bool = False) -> bool:
    """Tabel diakui bila ada kolom angka sungguhan atau ada bukti struktur lain."""
    if ncols < MIN_COLUMNS or len(rows) < MIN_TABLE_ROWS:
        return False
    body = rows[1:]
    multi = sum(1 for r in rows if sum(1 for v in r if v) >= 2)
    if multi < MIN_TABLE_ROWS or multi / len(rows) < 0.6:
        return False
    for col in range(ncols):
        vals = [r[col] for r in body if r[col]]
        if len(vals) >= 2 and sum(_is_amount(v) for v in vals) / len(vals) >= 0.6:
            return True
    if not text_only_ok:
        return False
    header = [v for v in rows[0] if v]
    cells = [v for r in rows for v in r if v]
    avg_len = sum(len(v) for v in cells) / max(len(cells), 1)
    return (
        len(header) >= 2 and not any(_is_numeric(v) for v in header)
        and len(rows) >= 4 and avg_len <= 30 and max(len(v) for v in header) <= 40
    )


def detect_table_blocks(lines: List[Line], rules=None, normalize_numbers: bool = False) -> List[TableBlock]:
    """Deteksi blok tabel dalam daftar baris."""
    if len(lines) < MIN_TABLE_ROWS:
        return []
    med = median(w.height for ln in lines for w in ln.words)
    gap = max(med * 0.9, 2.0)
    all_cells = [split_cells(ln, gap) for ln in lines]
    candidate = [len(cs) >= MIN_COLUMNS for cs in all_cells]
    ruled = rules is not None and bool(getattr(rules, "verticals", None))
    tops = [min(w.top for w in ln.words) for ln in lines]
    pitches = [tops[k + 1] - tops[k] for k in range(len(lines) - 1)]
    max_pitch = 1.7 * median(pitches) if pitches else float("inf")

    blocks: List[TableBlock] = []
    i, n = 0, len(lines)
    while i < n:
        if not candidate[i]:
            i += 1
            continue
        j = i
        while j + 1 < n:
            if pitches[j] > max_pitch:
                break
            if candidate[j + 1]:
                j += 1
            elif j + 2 < n and candidate[j + 2] and len(all_cells[j + 1]) == 1 and pitches[j + 1] <= max_pitch:
                j += 2
            else:
                break
        j = _extend_trailing_continuations(lines, all_cells, candidate, pitches, max_pitch, i, j, rules, med)
        block_idx = list(range(i, j + 1))
        cand_words = [
            Cell(w.text, w.x0, w.x1) for k in block_idx if candidate[k] for w in lines[k].words
        ]
        ranges = _ranges_from_rules(rules, lines, block_idx) or _column_ranges(
            cand_words, n_rows=len(block_idx), min_gutter=med * 0.45
        )
        rows, spans, edges = _build_rows([lines[k].words for k in block_idx], ranges)
        if _is_table(rows, len(ranges), text_only_ok=ruled) and (
            ruled or _aligned_columns(rows, edges, tolerance=med * 0.6) >= 2
        ):
            if normalize_numbers:
                normalize_numeric_columns(rows)
            _fill_merged_groups(rows, spans, ranges, rules)
            blocks.append(TableBlock(i, j, rows, spans))
        i = j + 1
    return blocks


def layout_page(
    words: List[Word], carry: Optional[_Carry] = None, rules=None, normalize_numbers: bool = False
) -> PageLayout:
    """Susun teks halaman berurutan: baris prosa apa adanya, blok tabel menjadi catatan per baris."""
    lines = group_lines(words)
    if not lines:
        return PageLayout(text="")
    carry = carry if carry is not None else _Carry()
    if rules is not None:
        lattice = lattice_layout(words, rules, carry, normalize_numbers)
        if lattice is not None:
            return lattice
    blocks = detect_table_blocks(lines, rules, normalize_numbers)
    by_start = {b.first_line: b for b in blocks}

    out: List[str] = []
    row_count = 0
    table_count = 0
    table_bboxes: List[List[float]] = []
    heading = ""
    k = 0
    while k < len(lines):
        block = by_start.get(k)
        if block is None:
            out.append(lines[k].text)
            k += 1
            continue
        records = rows_to_records([list(r) for r in block.rows], carry)
        if not records:
            out.extend(ln.text for ln in lines[block.first_line:block.last_line + 1])
            k = block.last_line + 1
            continue
        if table_count == 0:
            heading = heading_of(list(out))
        row_count += len(records)
        table_count += 1
        block_words = [w for ln in lines[block.first_line:block.last_line + 1] for w in ln.words]
        if block_words:
            table_bboxes.append([
                round(min(w.x0 for w in block_words), 2),
                round(min(w.top for w in block_words), 2),
                round(max(w.x1 for w in block_words), 2),
                round(max(w.bottom for w in block_words), 2),
            ])
        out.extend(records)
        k = block.last_line + 1

    confs = [w.conf for w in words if w.conf is not None]
    return PageLayout(
        text="\n".join(out).strip(),
        table_count=table_count,
        row_count=row_count,
        mean_confidence=round(sum(confs) / len(confs), 4) if confs else None,
        bboxes=table_bboxes,
        heading=heading,
    )
