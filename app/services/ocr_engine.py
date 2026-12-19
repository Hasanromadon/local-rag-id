"""OCR lokal (RapidOCR/ONNX) untuk halaman PDF scan dan gambar. Menghasilkan Word berposisi
yang diproses oleh pipeline tata letak yang sama dengan PDF digital."""
import io
import logging
import re
import threading
import unicodedata
from typing import List, Optional

from app.core.config import settings
from app.services.layout_tables import Word

logger = logging.getLogger(__name__)

MAX_IMAGE_SIDE = 4000

_engine = None
_engine_lock = threading.Lock()

_SPACE_FIXES = (
    (re.compile(r"(?<=[a-z])(?=[A-Z])"), " "),
    (re.compile(r"(?<=\))(?=[A-Za-z])"), " "),
    (re.compile(r"(?<=[A-Za-z]{3})(?=\d)"), " "),
    (re.compile(r"(?<=\d)(?=[A-Za-z]{3})"), " "),
)

# Kosakata dokumen resmi/perusahaan untuk memecah token huruf kapital yang kehilangan spasi.
_CAPS_LEXICON = frozenset("""
KEPUTUSAN GUBERNUR BUPATI WALIKOTA SURAT NOMOR TAHUN PERATURAN PEMERINTAH MENTERI UNDANG DAERAH ISTIMEWA
PROVINSI KABUPATEN KOTA REPUBLIK INDONESIA JAWA BARAT TIMUR TENGAH UTARA SELATAN SUMATERA KALIMANTAN SULAWESI
NUSA TENGGARA PAPUA MALUKU BALI BANTEN RIAU KEPULAUAN BANGKA BELITUNG BENGKULU JAMBI LAMPUNG ACEH YOGYAKARTA
JAKARTA GORONTALO DAN YANG UNTUK DENGAN PADA DARI ATAU TENTANG UPAH MINIMUM PENETAPAN KETERANGAN DOKUMEN LAPORAN
PASAL BAB AYAT HALAMAN TANGGAL BULAN PERUSAHAAN KARYAWAN KEBIJAKAN PEDOMAN CUTI TUNJANGAN GAJI BIAYA PAJAK
PENGHASILAN NEGARA KEMENTERIAN KEUANGAN DINAS BADAN NASIONAL UMUM DIREKTUR JENDERAL KEPALA PERATURAN LAMPIRAN
DAFTAR DATA TABEL TOTAL JUMLAH NAMA ALAMAT KETENTUAN SYARAT PENGAJUAN PERSETUJUAN LAYANAN KESEHATAN KECAMATAN
DESA KELURAHAN KEPOLISIAN PENDIDIKAN KEBUDAYAAN SOSIAL TENAGA KERJA TRANSMIGRASI
UMK UMP UMR UMSK PPH PPN NPWP BPJS PMK THR SOP HRD
KEPEMUDAAN OLAHRAGA PARIWISATA NERACA KOMPARATIF ANGGARAN OPERASIONAL PENDAPATAN TRANSFER DEFISIT KEGIATAN NON
PERUBAHAN EKUITAS PERTANGGUNGJAWABAN PELAKSANAAN APBD REALISASI BELANJA OPERASI TIDAK TERDUGA ASLI RK PPKD ASET
LANCAR TETAP LAINNYA KEWAJIBAN PENDEK PANJANG BEBAN PERSEDIAAN PIUTANG KAS INVESTASI MODAL SURPLUS SALDO LEBIH ARUS
MASUK KELUAR PEMBIAYAAN PENERIMAAN PENGELUARAN BUNGA HIBAH BANTUAN BAGI HASIL RETRIBUSI PEGAWAI BARANG JASA SUBSIDI
LUAR BIASA POS DANA
""".split())
_CAPS_RUN_RE = re.compile(r"[A-Z]{6,}")

# Kata fungsi yang menempel di ujung kata sebelumnya ("Pinjamankepada"). Kata panjang cukup berawalan 4 huruf kecil;
# kata pendek ("yang", "atas") menuntut awalan 6 agar kata sah seperti "Terbayang" tidak terpotong.
_LONG_TAIL_RE = re.compile(r"(?<=[a-z]{4})(kepada|terhadap|dengan|untuk|sesuai)(?![a-z])")
# "hindari" memuat "dari" ("menghindari"): awalan sah itu dikecualikan agar kata dasar tidak terpotong.
_SHORT_TAIL_RE = re.compile(r"(?<=[a-z]{6})(?<!menghin)(?<!dihin)(?<!terhin)(?<!berhin)(dari|dalam|atas|pada|yang)(?![a-z])")


def _segment_caps(run: str) -> str:
    n = len(run)
    best: List[Optional[List[str]]] = [None] * (n + 1)
    best[0] = []
    for i in range(1, n + 1):
        for j in range(max(0, i - 15), i):
            word = run[j:i]
            if best[j] is not None and word in _CAPS_LEXICON:
                cand = best[j] + [word]
                if best[i] is None or len(cand) < len(best[i]):
                    best[i] = cand
    return " ".join(best[n]) if best[n] and len(best[n]) >= 2 else run


def restore_spaces(text: str) -> str:
    """OCR sering menghilangkan spasi ('KabupatenSerang', 'Pasal18', 'JAWABARAT'); pulihkan bila pasti."""
    text = unicodedata.normalize("NFKC", text)
    for pattern, repl in _SPACE_FIXES:
        text = pattern.sub(repl, text)
    for _ in range(4):  # "Lainnyasesuaidengan": tiap putaran melepas satu kata fungsi dari ujung
        split = _SHORT_TAIL_RE.sub(r" \1", _LONG_TAIL_RE.sub(r" \1", text))
        if split == text:
            break
        text = split
    return _CAPS_RUN_RE.sub(lambda m: _segment_caps(m.group()), text)


def _get_engine():
    global _engine
    with _engine_lock:
        if _engine is None:
            from rapidocr_onnxruntime import RapidOCR

            _engine = RapidOCR()
        return _engine


def estimate_skew(image) -> float:
    """Sudut kemiringan (derajat, positif = perlu diputar berlawanan arah jarum jam) lewat profil proyeksi baris."""
    import cv2
    import numpy as np

    gray = np.array(image.convert("L"))
    scale = 900.0 / max(gray.shape)
    if scale < 1:
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    _, bw = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    if bw.mean() / 255.0 < 0.005:
        return 0.0
    h, w = bw.shape

    def score(angle: float) -> float:
        matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
        rotated = cv2.warpAffine(bw, matrix, (w, h), flags=cv2.INTER_NEAREST)
        profile = rotated.sum(axis=1).astype(float)
        return float(np.var(np.diff(profile)))

    coarse = max(np.arange(-6.0, 6.01, 0.5), key=score)
    return float(max(np.arange(coarse - 0.5, coarse + 0.51, 0.1), key=score))


def deskew(image):
    angle = estimate_skew(image)
    if abs(angle) < settings.OCR_MIN_DESKEW_DEGREES:
        return image
    from PIL import Image

    logger.info(f"OCR: meluruskan gambar {angle:+.1f} derajat")
    return image.rotate(angle, resample=Image.BICUBIC, expand=True, fillcolor=(255, 255, 255))


def ocr_image(image):
    """OCR sebuah PIL.Image. Mengembalikan (kata, RuleMap); kata berkeyakinan rendah dibuang."""
    import numpy as np

    image = deskew(image.convert("RGB"))
    if max(image.size) > MAX_IMAGE_SIDE:
        ratio = MAX_IMAGE_SIDE / max(image.size)
        image = image.resize((int(image.width * ratio), int(image.height * ratio)))

    array = np.array(image)
    result, _ = _get_engine()(array)
    words: List[Word] = []
    for box, text, conf in result or []:
        conf = float(conf)
        if conf < settings.OCR_MIN_WORD_CONFIDENCE or not text.strip():
            continue
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        words.append(Word(restore_spaces(text.strip()), min(xs), max(xs), min(ys), max(ys), conf))
    try:
        from app.services.scan_rules import detect_rules

        rules = detect_rules(array)
    except Exception as e:
        logger.debug(f"Deteksi garis tabel gagal: {e}")
        rules = None
    return words, rules


def ocr_pdf_page(content: bytes, page_index: int):
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(content)
    try:
        image = doc[page_index].render(scale=settings.OCR_RENDER_SCALE).to_pil()
    finally:
        doc.close()
    return ocr_image(image)


def ocr_image_bytes(data: bytes):
    from PIL import Image

    return ocr_image(Image.open(io.BytesIO(data)))


def mean_confidence(words: List[Word]) -> Optional[float]:
    confs = [w.conf for w in words if w.conf is not None]
    return round(sum(confs) / len(confs), 4) if confs else None


def words_to_text(words: List[Word]) -> str:
    """Susun kata hasil OCR menjadi teks per baris (atas-bawah, lalu kiri-kanan).

    Baris dibentuk dengan mengelompokkan kata berdasarkan jarak titik tengah vertikal terhadap tinggi kata tipikal,
    sehingga kata sebaris dengan sedikit selisih tinggi tidak terpecah ke baris berbeda.
    """
    if not words:
        return ""
    heights = sorted(max(1.0, w.bottom - w.top) for w in words)
    tolerance = max(4.0, heights[len(heights) // 2] * 0.6)
    lines: List[List[Word]] = []
    centers: List[float] = []
    for w in sorted(words, key=lambda w: (w.top + w.bottom) / 2):
        mid = (w.top + w.bottom) / 2
        if lines and abs(mid - centers[-1]) <= tolerance:
            lines[-1].append(w)
            centers[-1] = sum((x.top + x.bottom) / 2 for x in lines[-1]) / len(lines[-1])
        else:
            lines.append([w])
            centers.append(mid)
    return "\n".join(" ".join(x.text for x in sorted(line, key=lambda x: x.x0)) for line in lines)


def page_image_coverage(content: bytes) -> List[float]:
    """Porsi luas halaman yang ditutup gambar terbesar, per halaman (1.0 = gambar memenuhi halaman, khas hasil scan)."""
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw

    doc = pdfium.PdfDocument(content)
    try:
        out: List[float] = []
        for index in range(len(doc)):
            page = doc[index]
            width, height = page.get_size()
            best = 0.0
            for obj in page.get_objects(filter=(raw.FPDF_PAGEOBJ_IMAGE,)):
                left, bottom, right, top = obj.get_bounds()
                best = max(best, (right - left) * (top - bottom) / max(width * height, 1.0))
            out.append(round(best, 3))
        return out
    finally:
        doc.close()
