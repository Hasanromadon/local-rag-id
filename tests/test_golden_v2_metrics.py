"""Metrik set uji v2: selang Wilson, jenis butir (kind), laju jawaban-salah-yakin, dan kalibrasi dengan batas salah-jawab."""
import json

import pytest

from app.services.rag.benchmark import Question, load_golden, summarize, wilson_interval
from app.services.rag.gate_calibration import Record, grid_search, recommend


# ---- Wilson ---------------------------------------------------------------------------------------------------------

def test_wilson_matches_known_values():
    lo, hi = wilson_interval(4, 4)
    assert (round(lo, 2), round(hi, 2)) == (0.51, 1.0)
    lo, hi = wilson_interval(36, 40)
    assert (round(lo, 2), round(hi, 2)) == (0.77, 0.96)


def test_wilson_empty_sample_is_uninformative_not_an_error():
    assert wilson_interval(0, 0) == (0.0, 1.0)


def test_wilson_interval_narrows_with_more_data():
    narrow = wilson_interval(60, 60)
    wide = wilson_interval(4, 4)
    assert narrow[0] > wide[0]


# ---- kind -----------------------------------------------------------------------------------------------------------

def _golden(tmp_path, questions):
    p = tmp_path / "g.json"
    p.write_text(json.dumps({"name": "x", "docs": ["a.pdf"], "questions": questions}))
    return load_golden(p)


def test_legacy_ood_flag_is_read_as_far_ood(tmp_path):
    g = _golden(tmp_path, [{"q": "resep?", "ood": True}, {"q": "tarif?", "any": ["11%"]}])
    assert (g.questions[0].kind, g.questions[0].ood) == ("far_ood", True)
    assert (g.questions[1].kind, g.questions[1].ood) == ("answerable", False)


def test_near_miss_is_out_of_scope_and_needs_no_evidence(tmp_path):
    g = _golden(tmp_path, [{"q": "tarif 2019?", "kind": "near_miss", "doc": "a.pdf", "why_absent": "2019 tidak dimuat"}])
    q = g.questions[0]
    assert q.kind == "near_miss" and q.ood is True and q.any == []


def test_answerable_kind_still_requires_evidence(tmp_path):
    with pytest.raises(ValueError, match="bukti"):
        _golden(tmp_path, [{"q": "tarif?", "kind": "answerable"}])


def test_unknown_kind_and_contradictory_flags_are_rejected(tmp_path):
    with pytest.raises(ValueError, match="kind"):
        _golden(tmp_path, [{"q": "x?", "kind": "lainnya", "any": ["a"]}])
    with pytest.raises(ValueError, match="ood"):
        _golden(tmp_path, [{"q": "x?", "kind": "answerable", "ood": True, "any": ["a"]}])


def test_page_is_kept_when_given(tmp_path):
    g = _golden(tmp_path, [{"q": "tarif?", "any": ["11%"], "page": 12}])
    assert g.questions[0].page == 12


# ---- summarize: per jenis dan salah-jawab-yakin -----------------------------------------------------------------------

def _r(answer_ok, refused, retrieval_ok=True):
    return {"retrieval_ok": retrieval_ok, "answer_ok": answer_ok, "refused": refused, "ms": 100, "answer": "j", "n_src": 1}


def test_summary_reports_each_kind_separately_with_intervals():
    qs = [Question("a", ["1"]), Question("n1", kind="near_miss", ood=True), Question("n2", kind="near_miss", ood=True),
          Question("f", kind="far_ood", ood=True)]
    run = [_r(True, False), _r(False, False), _r(True, True), _r(True, True)]
    s = summarize(qs, [run])
    assert s["by_kind"]["near_miss"]["n"] == 2 and s["by_kind"]["near_miss"]["refused"] == 1
    assert s["by_kind"]["far_ood"]["refused"] == 1
    lo, hi = s["by_kind"]["near_miss"]["ci"]
    assert 0 < lo < 0.5 < hi < 1


def test_answered_wrong_counts_wrong_answers_and_any_answer_to_an_unanswerable_question():
    qs = [Question("a", ["1"]), Question("b", ["2"]), Question("c", ["3"]), Question("n", kind="near_miss", ood=True)]
    # a: benar; b: dijawab salah; c: ditolak (salah-tolak, bukan salah-jawab); n: dijawab padahal tidak ada jawabannya
    # (answer_ok=True muncul bila tak ada sumber walau jawabannya bukan penolakan: tetap salah-jawab)
    run = [_r(True, False), _r(False, False), _r(False, True), _r(True, False)]
    s = summarize(qs, [run])
    w = s["answered"]
    assert (w["n"], w["wrong"]) == (3, 2)
    assert w["wrong_rate"] == pytest.approx(2 / 3, abs=0.001)
    assert s["false_refusal"]["refused"] == 1 and s["false_refusal"]["n"] == 3


def test_summary_without_refusal_data_omits_the_new_rates_instead_of_guessing():
    qs = [Question("a", ["1"])]
    old = [{"retrieval_ok": True, "answer_ok": True, "ms": 1}]
    s = summarize(qs, [[old[0]]])
    assert s["answered"] is None and s["false_refusal"] is None


# ---- kalibrasi ------------------------------------------------------------------------------------------------------

def _doc(text, score):
    return {"text": text, "score": score, "meta": {}}


def _calibration_records():
    good = [Record(f"q{i}", False, ("12 hari",), [_doc("Cuti tahunan 12 hari.", 0.8)]) for i in range(4)]
    # jawaban ada di dokumen tetapi potongan yang naik adalah yang keliru, dengan skor tinggi: yakin dan salah
    wrong = [Record("w", False, ("175.000",), [_doc("Cuti tahunan dua belas hari.", 0.7)])]
    # near miss: topik mirip, skor sedang
    near = [Record(f"n{i}", True, (), [_doc("Cuti tahunan karyawan.", 0.5)], kind="near_miss") for i in range(2)]
    return good + wrong + near


def test_grid_rows_report_the_share_of_confident_answers_that_are_wrong():
    rows = grid_search(_calibration_records(), top_k=3)
    loose = next(r for r in rows if r["upper"] == 0.25 and r["lower"] == 0.10)
    # semua 7 diyakini; salah = 1 jawab-tanpa-bukti + 2 near miss
    assert loose["answered"] == 7 and loose["wrong"] == pytest.approx(3 / 7, abs=0.001)
    mid = next(r for r in rows if r["upper"] == 0.60 and r["lower"] == 0.30)
    # potongan keliru (skor 0.7) lolos, near miss (0.5) tertolak: 1 dari 5 jawaban yang dilepas salah
    assert mid["answered"] == 5 and mid["wrong"] == pytest.approx(1 / 5, abs=0.001)
    strict = next(r for r in rows if r["upper"] == 0.75 and r["lower"] == 0.55)
    assert strict["answered"] == 4 and strict["wrong"] == 0.0  # jawaban keliru ikut tertolak, dengan harga satu salah-tolak
    assert strict["hit"] < 1.0


def test_recommend_honours_a_wrong_answer_ceiling():
    rows = grid_search(_calibration_records(), top_k=3)
    rec = recommend(rows, (0.40, 0.25), max_wrong=0.30)
    assert rec["best"] is not None and rec["best"]["wrong"] <= 0.30
    assert rec["feasible"] > 0


def test_recommend_says_so_when_no_setting_meets_the_ceiling():
    # satu near miss dengan skor di atas semua ambang yang dicoba: selalu dilepas, selalu salah
    always_wrong = [Record("n", True, (), [_doc("Cuti tahunan karyawan.", 0.95)], kind="near_miss"),
                    Record("g", False, ("12 hari",), [_doc("Cuti tahunan 12 hari.", 0.9)])]
    rows = grid_search(always_wrong, top_k=3)
    rec = recommend(rows, (0.40, 0.25), max_wrong=0.2)
    assert rec["best"] is None and rec["feasible"] == 0


def test_recommend_without_ceiling_is_unchanged():
    rows = grid_search(_calibration_records(), top_k=3)
    rec = recommend(rows, (0.40, 0.25))
    assert rec["best"] is not None and "plateau_size" in rec


# ---- AUROC dan pemisahan skor ---------------------------------------------------------------------------------------

from app.services.rag.benchmark import auroc, separation  # noqa: E402


def test_auroc_known_values():
    assert auroc([0.9, 0.8, 0.4], [0.7, 0.3]) == pytest.approx(5 / 6)
    assert auroc([0.9, 0.8], [0.2, 0.1]) == 1.0
    assert auroc([0.1, 0.2], [0.8, 0.9]) == 0.0


def test_auroc_counts_ties_as_half_and_empty_group_as_undefined():
    assert auroc([0.5, 0.5], [0.5, 0.5]) == 0.5
    assert auroc([0.6], [0.6, 0.2]) == pytest.approx(0.75)
    assert auroc([], [0.5]) is None and auroc([0.5], []) is None


def _res(conf, answer_ok, refused=False):
    return {"retrieval_ok": True, "answer_ok": answer_ok, "refused": refused, "confidence": conf, "ms": 1, "answer": "j", "n_src": 1}


def test_separation_compares_right_answers_with_wrong_and_unanswerable_ones_that_were_answered():
    qs = [Question("a", ["1"]), Question("b", ["2"]), Question("c", ["3"]), Question("d", ["4"]),
          Question("n", kind="near_miss", ood=True), Question("r", ["5"])]
    run = [_res(0.9, True), _res(0.8, True),            # benar
           _res(0.95, False),                           # salah dengan skor lebih tinggi dari semua yang benar
           _res(0.3, False),                            # salah, skor rendah
           _res(0.7, True, refused=False),              # near miss dijawab (answer_ok True karena tanpa sumber): tetap salah
           _res(0.2, False, refused=True)]              # ditolak: tidak dihitung
    sep = separation(qs, [run])
    assert (sep["n_correct"], sep["n_wrong"]) == (2, 3)
    # benar {0.9, 0.8} lawan salah {0.95, 0.3, 0.7}: 0.9 menang atas 0.3 dan 0.7, 0.8 menang atas 0.3 dan 0.7 -> 4/6
    assert sep["auroc"] == pytest.approx(4 / 6, abs=1e-3)  # keluaran dibulatkan 3 desimal
    # median skor benar = 0.85; hanya satu dari tiga jawaban salah (0.95) berada di atasnya
    assert sep["wrong_at_or_above_correct_median"] == pytest.approx(1 / 3, abs=1e-3)


def test_separation_is_none_without_refusal_data_and_says_why_when_a_group_is_empty():
    qs = [Question("a", ["1"])]
    assert separation(qs, [[{"retrieval_ok": True, "answer_ok": True, "confidence": 0.9}]]) is None
    only_correct = separation(qs, [[_res(0.9, True)]])
    assert only_correct["auroc"] is None and "kosong" in only_correct["note"]


def test_separation_interval_is_deterministic_and_flags_degenerate_perfect_separation():
    qs = [Question(f"q{i}", ["1"]) for i in range(8)]
    run = [_res(0.9 - 0.05 * i, i < 4) for i in range(8)]  # empat benar (tinggi), empat salah (rendah): tanpa tumpang-tindih
    a, b = separation(qs, [run]), separation(qs, [run])
    assert a["auroc"] == 1.0 and a["ci"] == b["ci"]
    # bootstrap pada pemisahan sempurna selalu 1.0: selang (1,1) tidak boleh dibaca sebagai kepastian
    assert a["ci_degenerate"] is True and "n=" in a["note"]


def test_separation_interval_has_width_when_scores_overlap():
    qs = [Question(f"q{i}", ["1"]) for i in range(10)]
    conf = [0.9, 0.5, 0.8, 0.4, 0.7, 0.6, 0.55, 0.45, 0.65, 0.35]
    run = [_res(c, i % 2 == 0) for i, c in enumerate(conf)]
    sep = separation(qs, [run])
    assert 0 < sep["auroc"] < 1 and sep["ci"][0] < sep["auroc"] < sep["ci"][1] and sep["ci_degenerate"] is False


def test_summary_includes_separation_when_refusal_and_confidence_are_recorded():
    qs = [Question("a", ["1"]), Question("b", ["2"])]
    s = summarize(qs, [[_res(0.9, True), _res(0.2, False)]])
    assert s["separation"]["auroc"] == 1.0


def test_separation_same_data_gives_the_same_interval_every_time():
    qs = [Question(f"q{i}", ["1"]) for i in range(10)]
    conf = [0.9, 0.5, 0.8, 0.4, 0.7, 0.6, 0.55, 0.45, 0.65, 0.35]
    run = [_res(c, i % 2 == 0) for i, c in enumerate(conf)]
    assert separation(qs, [run])["ci"] == separation(qs, [run])["ci"]


def test_wrong_answer_exactly_at_the_correct_median_counts_as_not_separable():
    qs = [Question("a", ["1"]), Question("b", ["2"]), Question("c", ["3"])]
    run = [_res(0.75, True), _res(0.25, True), _res(0.5, False)]  # median benar = 0.5; skor salah tepat 0.5
    assert separation(qs, [run])["wrong_at_or_above_correct_median"] == 1.0
