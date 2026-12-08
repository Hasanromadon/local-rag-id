"""Header, footer, dan nomor halaman berulang ("furnitur halaman") dibuang dari teks PDF.

Baris seperti "KEMENTERIAN KEUANGAN REPUBLIK INDONESIA" atau "Halaman 12" muncul di tepi hampir setiap halaman. Dibiarkan, ia
mencemari potongan teks (setiap chunk membawa baris yang sama) dan mengencerkan skor kata. Aturan sengaja konservatif:
- hanya baris di 3 baris pertama dan 3 baris terakhir halaman;
- hanya bila berulang pada sedikitnya 60% halaman (dan minimal 4 halaman dokumen);
- baris yang angkanya berubah hanya dianggap nomor halaman bila angkanya mengikuti urutan halaman (mis. "Pasal 12" tidak);
- baris bertipe data (catatan tabel berpemisah ";", kolom berspasi lebar, "|") tidak pernah dibuang.
Modul murni (teks masuk, teks keluar)."""
import math
import re
from collections import Counter, defaultdict
from typing import Dict, List, Optional, Sequence, Tuple

MIN_PAGES = 4
MIN_RATIO = 0.6
EDGE_LINES = 3
MAX_LINE_CHARS = 150
PAGE_NUMBER_AGREEMENT = 0.7  # porsi kemunculan yang harus punya selisih (halaman - angka) yang sama
_DIGITS = re.compile(r"\d+")
_WIDE_GAP = re.compile(r"\S\s{3,}\S|\S\s{2,}\S\s{2,}\S")


def _norm(line: str) -> str:
    return re.sub(r"\s+", " ", line.strip().lower())


def _is_data_like(line: str) -> bool:
    """Baris data tabel (catatan "Kolom: nilai; ...", kolom berspasi lebar, pemisah "|"), bukan furnitur."""
    if "|" in line or (";" in line and ":" in line):
        return True
    return bool(_WIDE_GAP.search(line.strip()))


def _is_record(line: str) -> bool:
    return "|" in line or (";" in line and ":" in line)


def _edge_indexes(lines: Sequence[str]) -> List[int]:
    """Indeks baris di tepi halaman. Halaman bertabel tersusun "prosa, lalu catatan tabel": footer ada di ujung prosa, jadi
    baris-baris terakhir sebelum deretan catatan di akhir teks juga dihitung sebagai tepi."""
    filled = [i for i, ln in enumerate(lines) if ln.strip()]
    edges = set(filled[:EDGE_LINES]) | set(filled[-EDGE_LINES:])
    start = len(lines)
    while start > 0 and (not lines[start - 1].strip() or _is_record(lines[start - 1])):
        start -= 1
    if start < len(lines) and any(_is_record(ln) for ln in lines[start:]):
        edges |= set([i for i in filled if i < start][-EDGE_LINES:])
    return sorted(edges)


def _candidate(line: str) -> bool:
    if len(line.strip()) > MAX_LINE_CHARS or _is_data_like(line):
        return False
    letters = sum(c.isalpha() for c in line)
    return letters >= 3 or bool(re.fullmatch(r"\W*\d{1,4}\W*", line.strip()))


def _page_number_like(occurrences: List[Tuple[int, List[int]]]) -> bool:
    """True bila salah satu kelompok angka pada baris itu mengikuti nomor halaman (selisih konstan)."""
    width = min(len(nums) for _, nums in occurrences)
    for j in range(width):
        diffs = Counter(page - nums[j] for page, nums in occurrences)
        if diffs and diffs.most_common(1)[0][1] / len(occurrences) >= PAGE_NUMBER_AGREEMENT:
            return True
    return False


def strip_page_furniture(texts: Sequence[str], pages: Optional[Sequence[int]] = None) -> Tuple[List[str], int]:
    """(teks bersih, jumlah baris dibuang). `pages` = nomor halaman PDF tiap teks (default: urutan 1..n)."""
    n = len(texts)
    if n < MIN_PAGES:
        return list(texts), 0
    pages = list(pages) if pages is not None else list(range(1, n + 1))
    split = [t.split("\n") for t in texts]

    exact: Dict[str, set] = defaultdict(set)                      # kunci literal -> indeks halaman
    templated: Dict[str, List[Tuple[int, List[int]]]] = defaultdict(list)  # kunci berangka -> (halaman, angka-angkanya)
    for pi, lines in enumerate(split):
        for li in _edge_indexes(lines):
            line = lines[li]
            if not _candidate(line):
                continue
            key = _norm(line)
            exact[key].add(pi)
            if _DIGITS.search(key):
                templated[_DIGITS.sub("#", key)].append((pages[pi], [int(x) for x in _DIGITS.findall(key)]))

    needed = max(MIN_PAGES, math.ceil(MIN_RATIO * n))
    boiler_exact = {k for k, v in exact.items() if len(v) >= needed}
    boiler_templated = {
        k for k, occ in templated.items()
        if len({p for p, _ in occ}) >= needed and _page_number_like(occ)
    }
    if not boiler_exact and not boiler_templated:
        return list(texts), 0

    cleaned, removed = [], 0
    for text, lines in zip(texts, split):
        drop = set()
        for li in _edge_indexes(lines):
            line = lines[li]
            if not _candidate(line):
                continue
            key = _norm(line)
            if key in boiler_exact or (_DIGITS.search(key) and _DIGITS.sub("#", key) in boiler_templated):
                drop.add(li)
        kept = "\n".join(ln for i, ln in enumerate(lines) if i not in drop).strip("\n")
        if len(kept.strip()) < 5:  # halaman yang hanya berisi furnitur: pertahankan teks aslinya
            cleaned.append(text)
        else:
            cleaned.append(kept)
            removed += len(drop)
    return cleaned, removed
