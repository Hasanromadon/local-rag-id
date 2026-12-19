"""Ekstraksi tata letak kisi bergaris (lattice layout) dari gambar/OCR bergaris."""

import bisect
from typing import List, Optional, Tuple, Any

from app.services.table_records import _Carry, rows_to_records
from app.services.sop_swimlane_detector import detect_cell_symbol
from app.services.numeric_normalizer import normalize_numeric_columns


def _split_word_at(word: Any, boundaries: List[float]) -> List[Any]:
    """OCR kadang menggabungkan teks dua kolom dalam satu kotak; pecah per token pada batas kolom."""
    from app.services.layout_tables import Word

    width = word.x1 - word.x0
    tokens = word.text.split()
    crossing = [b for b in boundaries if word.x0 + 0.08 * width < b < word.x1 - 0.08 * width]
    if not crossing or len(tokens) < 2 or width <= 0:
        return [word]
    total = len(word.text)
    out: List[Word] = []
    pos = 0
    for tok in tokens:
        start = word.text.index(tok, pos)
        pos = start + len(tok)
        out.append(Word(
            tok, word.x0 + width * start / total, word.x0 + width * pos / total, word.top, word.bottom, word.conf
        ))
    return out


def _leading_title_rows(rows: List[List[str]]) -> List[str]:
    """Baris awal grid yang hanya berisi satu-dua sel sebelum baris header berkolom banyak: judul laporan yang
    digambar di dalam bingkai tabel (neraca, laporan realisasi). Baris berawalan nomor baris adalah data."""
    out: List[str] = []
    for r in rows[:6]:
        cells = [c for c in r if c]
        if not cells or len(cells) > 2:
            break
        first = cells[0].split()[0]
        if first.isdigit() and len(first) <= 3:
            break
        out.append(" ".join(cells))
    return out


def _table_grid(words: List[Any], rules) -> Optional[Tuple[List[float], List[float]]]:
    """Kisi tabel dari garis gambar: (batas_x, batas_y_baris) atau None bila tidak meyakinkan."""
    if not rules.verticals:
        return None
    longest = max(rules.verticals, key=lambda v: v[2] - v[1])
    span = max(longest[2] - longest[1], 1.0)
    group = [v for v in rules.verticals if min(v[2], longest[2]) - max(v[1], longest[1]) >= 0.7 * span]
    xs: List[float] = []
    for x in sorted(v[0] for v in group):
        if not xs or x - xs[-1] > 5:
            xs.append(x)
    if not 3 <= len(xs) <= 17:
        return None
    y_top = min(v[1] for v in group)
    y_bottom = max(v[2] for v in group)
    best: List[float] = []
    for i in range(len(xs) - 1):
        ys = [y for y in rules.horizontal_rule_ys(xs[i], xs[i + 1]) if y_top - 5 <= y <= y_bottom + 5]
        if len(ys) > len(best):
            best = ys
    if len(best) < 4:
        return None
    if best[0] - y_top > 8:
        best = [y_top] + best
    if y_bottom - best[-1] > 8:
        best = best + [y_bottom]
    return xs, best


def _has_vertical(rules, x: float, y0: float, y1: float, tol: float = 6.0, coverage: float = 0.5) -> bool:
    covered = sum(
        max(0.0, min(vb, y1) - max(va, y0)) for vx, va, vb in rules.verticals if abs(vx - x) <= tol
    )
    return covered >= coverage * max(y1 - y0, 1.0)


def lattice_layout(words: List[Any], rules, carry: _Carry, normalize_numbers: bool = False) -> Optional[Any]:
    """Tabel bergaris pada gambar: baris = pita antar garis horizontal, kolom = antar garis vertikal.
    Menangani sel bersisi banyak baris dan sel yang teksnya di tengah secara vertikal."""
    from app.services.layout_tables import PageLayout, Word, group_lines, MIN_TABLE_ROWS, heading_of
    from app.services.spatial_table_builder import _fill_merged_groups

    grid = _table_grid(words, rules)
    if grid is None:
        return None
    xs, ys = grid
    inner = xs[1:-1]
    split_words: List[Word] = []
    for w in words:
        split_words.extend(_split_word_at(w, inner))

    ncols, nrows = len(xs) - 1, len(ys) - 1
    cells: List[List[List[Word]]] = [[[] for _ in range(ncols)] for _ in range(nrows)]
    prose: List[Word] = []
    for w in split_words:
        cx, cy = (w.x0 + w.x1) / 2, w.center_y
        if not (xs[0] <= cx <= xs[-1] and ys[0] <= cy <= ys[-1]):
            prose.append(w)
            continue
        r = min(max(bisect.bisect_right(ys, cy) - 1, 0), nrows - 1)
        c = min(max(bisect.bisect_right(xs, cx) - 1, 0), ncols - 1)
        cells[r][c].append(w)
    in_table = sum(len(c) for row in cells for c in row)
    if in_table < 8 or in_table < 0.5 * len(split_words):
        return None

    rows: List[List[str]] = []
    spans: List[Tuple[float, float]] = []
    captions: List[Tuple[float, str]] = []
    for r in range(nrows):
        y0, y1 = ys[r], ys[r + 1]
        owner = list(range(ncols))
        for c in range(1, ncols):
            if not _has_vertical(rules, xs[c], y0, y1):
                owner[c] = owner[c - 1]
        merged_cells: List[List[Word]] = [[] for _ in range(ncols)]
        for c in range(ncols):
            merged_cells[owner[c]].extend(cells[r][c])
        row: List[str] = []
        for c in range(ncols):
            ws = merged_cells[c]
            if ws:
                row.append(" ".join(ln.text for ln in group_lines(ws)))
            elif rules and getattr(rules, "image_gray", None) is not None:
                c_x0, c_x1 = int(xs[c]), int(xs[c + 1])
                c_y0, c_y1 = int(y0), int(y1)
                crop = rules.image_gray[c_y0:c_y1, c_x0:c_x1]
                sym = detect_cell_symbol(crop)
                row.append(sym if sym else "")
            else:
                row.append("")
        if not any(row):
            continue
        if len(set(owner)) == 1 and ncols > 1:
            captions.append((y0, row[0]))  # judul/keterangan selebar tabel
            continue
        rows.append(row)
        spans.append((y0, y1))
    ranges = [(xs[i], xs[i + 1]) for i in range(ncols)]
    if len(rows) < MIN_TABLE_ROWS:
        return None
    if normalize_numbers:
        normalize_numeric_columns(rows)
    _fill_merged_groups(rows, spans, ranges, rules)
    records = rows_to_records([list(r) for r in rows], carry)
    if not records:
        return None

    above = [w for w in prose if w.center_y < ys[0]]
    below = [w for w in prose if w.center_y >= ys[0]]
    heading_lines = [ln.text for ln in group_lines(above)] + [t for _, t in sorted(captions)]
    out = heading_lines + records
    heading_lines = heading_lines + _leading_title_rows(rows)
    out += [ln.text for ln in group_lines(below)]
    confs = [w.conf for w in words if w.conf is not None]
    return PageLayout(
        text="\n".join(out).strip(),
        table_count=1,
        row_count=len(records),
        mean_confidence=round(sum(confs) / len(confs), 4) if confs else None,
        heading=heading_of(heading_lines),
    )
