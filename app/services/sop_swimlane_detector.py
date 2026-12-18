"""Detektor Simbol Spasial Swimlane & Flowchart pada Sel Tabel Dokumen SOP.

Modul ini mendeteksi keberadaan simbol grafis alur kerja (kotak proses, belah ketupat keputusan,
atau panah alir) pada sel tabel yang tidak memiliki karakter teks OCR, lalu mengonversinya
menjadi representasi semantik peran/pelaksana yang dapat diindeks oleh sistem RAG.
"""

from typing import Optional
import numpy as np


# Piksel tergelap di dalam sel harus lebih gelap dari ini agar dianggap ada goresan simbol.
MAX_STROKE_LEVEL = 110


def detect_cell_symbol(cell_crop: np.ndarray) -> Optional[str]:
    """Mendeteksi apakah potongan gambar sel memuat simbol flowchart (kotak proses atau belah ketupat keputusan).

    Args:
        cell_crop: ndarray gambar potongan sel (BGR atau Grayscale).

    Returns:
        "[Persetujuan/Keputusan]" jika belah ketupat,
        "[Aktif]" jika kotak persegi panjang atau simbol alur lainnya,
        None jika sel kosong murni.
    """
    if cell_crop is None or cell_crop.size == 0:
        return None

    import cv2

    h, w = cell_crop.shape[:2]
    if h < 12 or w < 12:
        return None

    # Konversi ke Grayscale jika berwarna
    if len(cell_crop.shape) == 3:
        gray = cv2.cvtColor(cell_crop, cv2.COLOR_BGR2GRAY)
    else:
        gray = cell_crop

    # Potong margin 3 piksel untuk menghindari garis border/grid tabel
    margin_y = min(3, h // 5)
    margin_x = min(3, w // 5)
    inner = gray[margin_y: h - margin_y, margin_x: w - margin_x]
    ih, iw = inner.shape
    if ih < 8 or iw < 8:
        return None

    # Simbol alur digambar dengan goresan gelap. Tanpa ini Otsu memisah dua tingkat abu-abu mana pun
    # (noise pindai, pita header) menjadi "bentuk" dan sel tabel pindai dipenuhi simbol palsu.
    if int(inner.min()) > MAX_STROKE_LEVEL:
        return None

    # Binarization
    _, bw = cv2.threshold(inner, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)

    # Bersihkan noise kecil
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2))
    bw = cv2.morphologyEx(bw, cv2.MORPH_OPEN, kernel)

    contours, _ = cv2.findContours(bw, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None

    min_area = max(50.0, (ih * iw) * 0.03)  # Minimal 3% dari luas sel
    max_area = (ih * iw) * 0.90             # Maksimal 90% (bukan blok hitam penuh)

    for cnt in contours:
        area = cv2.contourArea(cnt)
        if area < min_area or area > max_area:
            continue

        x, y, cw, ch = cv2.boundingRect(cnt)
        if cw < 8 or ch < 8:
            continue

        # Simbol berada di dalam sel dengan ruang kosong di sekelilingnya; bentuk yang menempel di
        # tepi adalah garis batas atau sisa sel tetangga.
        if x <= 1 or y <= 1 or x + cw >= iw - 1 or y + ch >= ih - 1:
            continue

        # Aproksimasi poligon
        perimeter = cv2.arcLength(cnt, True)
        approx = cv2.approxPolyDP(cnt, 0.04 * perimeter, True)

        # Klasifikasi bentuk belah ketupat (diamond decision) vs kotak (process box)
        if len(approx) == 4:
            # Hitung rasio aspek dan titik-titik ekstrim
            pts = approx.reshape(4, 2)
            # Cek apakah titik berada di dekat sumbu tengah (ciri khas diamond)
            mid_x = x + cw / 2.0
            mid_y = y + ch / 2.0

            has_top_mid = any(abs(pt[0] - mid_x) < cw * 0.25 and pt[1] <= y + ch * 0.25 for pt in pts)
            has_bottom_mid = any(abs(pt[0] - mid_x) < cw * 0.25 and pt[1] >= y + ch * 0.75 for pt in pts)

            if has_top_mid and has_bottom_mid:
                return "[Persetujuan/Keputusan]"

            return "[Aktif]"

        elif len(approx) > 4:
            # Lingkaran terminal atau bentuk kompleks lain
            return "[Aktif]"

        else:
            # Segitiga/panah
            return "[Aktif]"

    return None
