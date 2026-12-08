"""Deteksi lembar ganda: satu lembar lanskap berisi dua halaman berdampingan (pracetak laporan, A3 = 2 x A4).

Hanya geometri kata: lembar ganda punya lorong tengah yang kosong sepanjang halaman. Kasus negatif sama pentingnya dengan yang
positif: slide, halaman lanskap dengan judul di tengah, dan halaman potret biasa tidak boleh dipecah."""
from app.services.column_layout import spread_gutter
from app.services.layout_tables import Word

A3 = (1191.0, 842.0)  # 2 x A4 berdampingan


def _paragraph(x0, x1, top, n_lines, per_line=9, tag="k"):
    words = []
    step = (x1 - x0) / per_line
    for i in range(n_lines):
        y = top + i * 14
        for j in range(per_line):
            words.append(Word(f"{tag}{i}x{j}", x0 + j * step, x0 + j * step + step - 4, y, y + 10))
    return words


def _spread(left_x=(50, 540), right_x=(650, 1140), n=24):
    return _paragraph(*left_x, 80, n, tag="L") + _paragraph(*right_x, 80, n, tag="R")


def test_two_pages_side_by_side_are_detected_with_the_gutter_in_the_middle():
    x = spread_gutter(_spread(), *A3)
    assert x is not None and 560 < x < 630


def test_tight_margins_still_detected():
    x = spread_gutter(_spread(left_x=(30, 580), right_x=(612, 1160)), *A3)
    assert x is not None and 575 < x < 615


def test_a_title_centred_across_the_middle_blocks_the_split():
    words = _spread() + [Word("JUDUL", 560, 600, 40, 55), Word("TENGAH", 604, 650, 40, 55)]
    assert spread_gutter(words, *A3) is None


def test_a_single_wide_text_block_is_not_a_spread():
    assert spread_gutter(_paragraph(50, 1140, 80, 24, per_line=20), *A3) is None


def test_portrait_pages_are_never_spreads():
    words = _paragraph(60, 280, 80, 24) + _paragraph(330, 550, 80, 24)  # dua kolom di halaman potret
    assert spread_gutter(words, 612.0, 792.0) is None


def test_widescreen_slides_are_not_spreads():
    assert spread_gutter(_spread(), 1280.0, 720.0) is None  # 16:9 (rasio 1,78)


def test_a_page_with_content_on_one_side_only_is_not_split():
    assert spread_gutter(_paragraph(50, 540, 80, 24), *A3) is None


def test_too_few_words_is_not_enough_evidence():
    assert spread_gutter(_paragraph(50, 540, 80, 3, per_line=4) + _paragraph(650, 1140, 80, 3, per_line=4), *A3) is None
