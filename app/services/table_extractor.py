"""Ekstraksi halaman PDF berbasis tata letak. Setiap baris tabel menjadi catatan mandiri
("Kolom: nilai; ...") sehingga angka tidak terlepas dari namanya saat dipotong menjadi chunk.

Urutan per halaman: (1) tabel bergaris via pdfplumber, (2) tabel tanpa garis dari posisi kata,
(3) OCR untuk halaman tanpa lapisan teks. Halaman yang tidak berisi tabel dan punya teks dikembalikan
ke pemanggil (jalur teks biasa)."""
import copy
import io
import logging
from dataclasses import dataclass
from typing import Dict, List, Optional

import pdfplumber

from app.core.config import settings
from app.services.column_layout import SPREAD_ASPECT, order_columns, spread_gutter
from app.services.layout_tables import Word, layout_page
from app.services.numeric_normalizer import _is_amount
from app.services.table_records import _Carry, rows_to_records  # noqa: F401 (re-export)

logger = logging.getLogger(__name__)

MIN_TEXT_CHARS = 15
# Jalur bergaris yang tabelnya tanpa satu pun angka tetapi meninggalkan >= sekian baris angka di teks biasa dianggap
# tidak lengkap: hanya pita header yang bergaris, badan tabel jatuh ke teks biasa.
MIN_ORPHAN_ROWS = 3


@dataclass
class PageTables:
    text: str
    table_count: int
    row_count: int = 0
    mode: str = "table_records"
    ocr: bool = False
    ocr_confidence: Optional[float] = None
    bboxes: Optional[List[List[float]]] = None
    orphan_rows: int = 0  # baris bernilai di luar tabel bergaris (teks biasa)
    table_amounts: int = 0  # sel bernilai (angka sungguhan) di dalam tabel bergaris
    heading: str = ""  # judul tabel (prosa tepat di atasnya) bila ada


def apply_continuation_title(result: "PageTables", number: int, carry: _Carry) -> None:
    """Halaman tabel tanpa judul yang langsung menyambung halaman bertabel berjudul membawa judul itu.

    Neraca atau lampiran lintas halaman hanya memuat judul di halaman pertama; tanpa ini potongan halaman lanjutan
    berisi baris angka tanpa konteks (jenis laporan, entitas, periode) sehingga tidak ditemukan oleh pertanyaan."""
    if result is None or result.table_count <= 0:
        return
    if result.heading:
        carry.title, carry.title_page = result.heading, number
    elif carry.title and carry.title_page == number - 1:
        result.text = f"{carry.title} (lanjutan)\n{result.text}"
        carry.title_page = number


def _is_upright(obj) -> bool:
    """Buang karakter berputar (header/footer vertikal di margin) yang diekstrak terbalik per huruf."""
    return obj.get("object_type") != "char" or obj.get("upright", True)


class PdfTableExtractor:
    """Mengembalikan None bila gagal total agar pemanggil memakai jalur teks lama."""

    @classmethod
    def extract(cls, content: bytes) -> Optional[Dict[int, PageTables]]:
        try:
            pages: Dict[int, PageTables] = {}
            carry = _Carry()
            ocr_budget = settings.OCR_MAX_PAGES
            skipped_ocr = 0
            with pdfplumber.open(io.BytesIO(content)) as pdf:
                for number, page in enumerate(pdf.pages, 1):
                    spread_x = cls._spread_gutter(page)
                    if spread_x is not None:
                        # Lembar ganda (dua halaman berdampingan): tiap halaman diproses sendiri, kiri dulu baru kanan
                        result = cls._spread(page, spread_x, carry)
                    else:
                        result = cls._structured(page, carry)
                        if result is None and len(page.chars) < MIN_TEXT_CHARS and settings.OCR_ENABLED:
                            if ocr_budget > 0:
                                ocr_budget -= 1
                                result = cls._ocr(content, number - 1, carry)
                            else:
                                skipped_ocr += 1
                    if result is not None:
                        if spread_x is None:
                            apply_continuation_title(result, number, carry)
                        pages[number] = result
                    page.flush_cache()
            if skipped_ocr:
                logger.warning(f"OCR dilewati untuk {skipped_ocr} halaman (batas OCR_MAX_PAGES={settings.OCR_MAX_PAGES}).")
            return pages
        except Exception as e:
            logger.warning(f"Ekstraksi tata letak PDF gagal, memakai jalur teks biasa: {e}")
            return None

    @classmethod
    def _structured(cls, page, carry: _Carry) -> Optional[PageTables]:
        """Hasil tata letak satu halaman (utuh atau separuh lembar ganda), tanpa OCR: tabel bergaris, tabel tanpa garis, atau
        prosa dua kolom. None bila tak ada yang berlaku (jalur teks biasa) atau halaman tanpa lapisan teks."""
        carry_before = copy.deepcopy(carry)
        result = cls._ruled(page, carry)
        if (
            result is not None and result.orphan_rows >= MIN_ORPHAN_ROWS and result.table_amounts == 0
            and len(page.chars) >= MIN_TEXT_CHARS
        ):
            # Garis hanya mengenali sebagian tabel (mis. pita header): badan tabel jatuh ke teks biasa dan
            # terpisah dari header kolomnya. Pakai jalur tanpa garis bila ia menemukan lebih banyak baris.
            alt_carry = copy.deepcopy(carry_before)
            alt = cls._borderless(page, alt_carry)
            if alt is not None and alt.row_count > result.row_count:
                result = alt
                carry.header, carry.last_row = alt_carry.header, alt_carry.last_row
        if result is None and len(page.chars) >= MIN_TEXT_CHARS:
            # Dua kolom prosa dicek lebih dulu: jalur tanpa garis menganggap kolom sebagai tabel palsu
            result = cls._columns(page)
            if result is None:
                result = cls._borderless(page, carry)
                if result is None:
                    # Tanpa tabel: kolom yang barisnya tidak sejajar (persamaan, gambar) masih bisa dibaca per kolom
                    result = cls._columns(page, tolerant=True)
        return result

    @staticmethod
    def _spread_gutter(page) -> Optional[float]:
        """Titik lipat bila halaman PDF ini lembar ganda (dua halaman berdampingan), selain itu None. Pemeriksaan rasio
        dulu: halaman potret dan slide tidak perlu ekstraksi kata."""
        width, height = float(page.width), float(page.height)
        if height <= 0 or not (SPREAD_ASPECT[0] <= width / height <= SPREAD_ASPECT[1]) or len(page.chars) < MIN_TEXT_CHARS:
            return None
        words = [
            Word(w["text"], w["x0"], w["x1"], w["top"], w["bottom"])
            for w in page.filter(_is_upright).extract_words(x_tolerance=1.5, y_tolerance=2, keep_blank_chars=False)
        ]
        return spread_gutter(words, width, height)

    @classmethod
    def _spread(cls, page, gutter_x: float, carry: _Carry) -> Optional[PageTables]:
        """Kedua halaman lembar ganda diekstrak sendiri-sendiri (kiri lalu kanan) lalu digabung menjadi satu catatan. Nomor
        halaman PDF dan koordinat bbox tetap milik lembar, sehingga sitasi dan sorotan konsisten."""
        width, height = float(page.width), float(page.height)
        parts: List[str] = []
        results: List[PageTables] = []
        for half in (page.crop((0, 0, gutter_x, height)), page.crop((gutter_x, 0, width, height))):
            res = cls._structured(half, carry)
            if res is not None:
                results.append(res)
                parts.append(res.text)
                continue
            plain = (half.filter(_is_upright).extract_text(x_tolerance=1.5, y_tolerance=2) or "").strip()
            if plain:
                parts.append(plain)
        if not parts:
            return None
        with_tables = [r for r in results if r.table_count > 0]
        mode = (with_tables or results)[0].mode if results else "spread_text"
        bboxes = [b for r in results if r.bboxes for b in r.bboxes]
        return PageTables(
            text="\n\n".join(parts), table_count=sum(r.table_count for r in results),
            row_count=sum(r.row_count for r in results), mode=mode, bboxes=bboxes or None,
        )

    @staticmethod
    def _ruled(page, carry: _Carry) -> Optional[PageTables]:
        if not (page.lines or page.rects):
            return None
        tables = [t for t in page.find_tables() if len(t.rows) >= 2 and len(t.rows[0].cells) >= 2]
        if not tables:
            return None
        bboxes = [t.bbox for t in tables]

        def outside(obj, boxes=bboxes):
            if obj.get("object_type") != "char":
                return True
            if not obj.get("upright", True):  # teks margin berputar: keluar terbalik, tidak berguna
                return False
            cx, cy = (obj["x0"] + obj["x1"]) / 2, (obj["top"] + obj["bottom"]) / 2
            return not any(b[0] <= cx <= b[2] and b[1] <= cy <= b[3] for b in boxes)

        prose = (page.filter(outside).extract_text() or "").strip()
        records: List[str] = []
        table_amounts = 0
        for table in tables:
            raw_rows = table.extract()
            table_amounts += sum(1 for row in raw_rows for cell in row if cell and _is_amount(cell))
            records.extend(rows_to_records(raw_rows, carry))
        if not records:
            return None
        bboxes_list = [[round(float(c), 2) for c in b] for b in bboxes]
        orphan_rows = sum(1 for ln in prose.splitlines() if sum(1 for t in ln.split() if _is_amount(t)) >= 2)
        return PageTables(
            text=f"{prose}\n\n" + "\n".join(records) if prose else "\n".join(records),
            table_count=len(tables),
            row_count=len(records),
            mode="table_records",
            bboxes=bboxes_list,
            orphan_rows=orphan_rows,
            table_amounts=table_amounts,
        )

    @staticmethod
    def _columns(page, tolerant: bool = False) -> Optional[PageTables]:
        """Halaman prosa dua kolom: teks dengan urutan baca kolom kiri lalu kanan, tanpa tabel."""
        dx = float(page.bbox[0])  # separuh lembar ganda: koordinat kata absolut, geser ke 0 untuk deteksi kolom
        words = [
            Word(w["text"], w["x0"] - dx, w["x1"] - dx, w["top"], w["bottom"])
            for w in page.filter(_is_upright).extract_words(x_tolerance=1.5, y_tolerance=2, keep_blank_chars=False)
        ]
        text = order_columns(words, float(page.width), tolerant=tolerant)
        if not text:
            return None
        return PageTables(text=text, table_count=0, row_count=0, mode="two_column_text")

    @staticmethod
    def _borderless(page, carry: _Carry) -> Optional[PageTables]:
        words = [
            Word(w["text"], w["x0"], w["x1"], w["top"], w["bottom"])
            for w in page.filter(_is_upright).extract_words(x_tolerance=1.5, y_tolerance=2, keep_blank_chars=False)
        ]
        layout = layout_page(words, carry)
        if layout.table_count == 0 or layout.row_count == 0:
            return None
        bboxes_list = getattr(layout, "bboxes", None)
        return PageTables(
            text=layout.text, table_count=layout.table_count, row_count=layout.row_count,
            mode="borderless_table_records",
            bboxes=bboxes_list, heading=layout.heading,
        )

    @staticmethod
    def _ocr(content: bytes, page_index: int, carry: _Carry) -> Optional[PageTables]:
        from app.services.ocr_engine import ocr_pdf_page

        try:
            words, rules = ocr_pdf_page(content, page_index)
        except Exception as e:
            logger.warning(f"OCR halaman {page_index + 1} gagal: {e}")
            return None
        layout = layout_page(words, carry, rules, normalize_numbers=True)
        if not layout.text:
            return None
        if layout.mean_confidence is not None and layout.mean_confidence < settings.OCR_WARN_CONFIDENCE:
            logger.warning(
                f"OCR halaman {page_index + 1}: keyakinan rata-rata rendah ({layout.mean_confidence:.2f}); "
                "angka perlu diverifikasi ke dokumen asli."
            )
        bboxes_list = getattr(layout, "bboxes", None)
        return PageTables(
            text=layout.text, table_count=layout.table_count, row_count=layout.row_count,
            mode="ocr_table_records" if layout.table_count else "ocr_text",
            ocr=True, ocr_confidence=layout.mean_confidence,
            bboxes=bboxes_list, heading=layout.heading,
        )
