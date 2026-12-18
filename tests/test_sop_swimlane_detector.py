"""Pengujian unit detektor simbol visual flowchart/swimlane (sop_swimlane_detector.py)."""

import pytest
import numpy as np
import cv2

from app.services.sop_swimlane_detector import detect_cell_symbol


def test_empty_cell_returns_none():
    """Memastikan sel putih polos tidak terdeteksi simbol apapun."""
    cell = np.ones((50, 100), dtype=np.uint8) * 255
    assert detect_cell_symbol(cell) is None


def test_process_box_detected_as_active():
    """Memastikan gambar kotak proses terdeteksi sebagai [Aktif]."""
    cell = np.ones((60, 120), dtype=np.uint8) * 255
    # Gambar kotak persegi panjang di tengah sel
    cv2.rectangle(cell, (30, 15), (90, 45), color=0, thickness=2)

    result = detect_cell_symbol(cell)
    assert result == "[Aktif]"


def test_decision_diamond_detected_as_decision():
    """Memastikan gambar belah ketupat keputusan terdeteksi sebagai [Persetujuan/Keputusan]."""
    cell = np.ones((80, 100), dtype=np.uint8) * 255
    # Gambar belah ketupat (diamond)
    pts = np.array([[50, 15], [85, 40], [50, 65], [15, 40]], np.int32)
    cv2.polylines(cell, [pts], isClosed=True, color=0, thickness=2)

    result = detect_cell_symbol(cell)
    assert result == "[Persetujuan/Keputusan]"


def test_tiny_cell_returns_none():
    """Memastikan potongan sel yang terlalu kecil diabaikan tanpa error."""
    tiny = np.ones((5, 5), dtype=np.uint8) * 255
    assert detect_cell_symbol(tiny) is None


def test_scan_noise_and_grey_band_are_not_symbols():
    """Sel tabel hasil pindai (latar abu-abu, pita header di tepi, noise) bukan simbol alur.

    Otsu selalu memisah dua tingkat abu-abu menjadi 'bentuk'; tanpa syarat goresan gelap dan
    bentuk tidak menempel di tepi, halaman pindai bertabel dipenuhi '[Aktif]' palsu."""
    rng = np.random.default_rng(0)
    band = np.full((30, 100), 250, dtype=np.uint8)
    band[22:, :] = 190  # pita header abu-abu menempel di tepi bawah
    assert detect_cell_symbol(band) is None

    noisy = np.clip(rng.normal(245, 6, (60, 120)), 0, 255).astype(np.uint8)
    assert detect_cell_symbol(noisy) is None

    grey_box = np.full((60, 120), 250, dtype=np.uint8)
    cv2.rectangle(grey_box, (30, 15), (90, 45), color=200, thickness=-1)  # bercak abu-abu terang
    assert detect_cell_symbol(grey_box) is None


def test_shape_touching_the_cell_edge_is_not_a_symbol():
    """Garis batas atau sisa sel tetangga yang menempel di tepi bukan simbol."""
    cell = np.full((60, 120), 255, dtype=np.uint8)
    cell[:, :40] = 0  # blok gelap dari tepi kiri
    assert detect_cell_symbol(cell) is None


def test_symbol_with_a_dark_stroke_on_a_grey_scan_background_is_still_found():
    cell = np.full((60, 120), 225, dtype=np.uint8)
    cv2.rectangle(cell, (30, 15), (90, 45), color=20, thickness=2)
    assert detect_cell_symbol(cell) == "[Aktif]"
