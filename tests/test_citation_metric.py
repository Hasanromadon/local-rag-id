"""Metrik sitasi sebagai antrean tinjauan (benchmark.citation_check / citation_summary).

Rujukan yang ditampilkan dibuat sistem dari potongan peringkat atas, jadi metrik ini mengukur apakah
rujukan itu memuat halaman bukti, bukan ketepatan kutipan model. Hasilnya batas bawah: antrean dibaca manusia."""

from app.services.rag.benchmark import Question, citation_check, citation_summary


def _q(**kw):
    base = dict(q="Berapa jumlah ekuitas?", any=["837.403.679.701,11"], doc="a.pdf", kind="answerable", page=8)
    base.update(kw)
    return Question(**base)


def _src(page, content="teks", source="a.pdf"):
    return {"source": source, "page": page, "content": content}


def test_gold_page_with_key_text_is_ok_and_rank_is_recorded():
    c = citation_check(_q(), [_src(3), _src(8, "JUMLAH EKUITAS 837.403.679.701,11")])
    assert c["page_ok"] and c["page_text_ok"] and c["text_ok"]
    assert c["page_rank"] == 1


def test_gold_page_missing_from_references_is_flagged_even_if_key_is_elsewhere():
    c = citation_check(_q(), [_src(3, "ekuitas 837.403.679.701,11"), _src(5)])
    assert not c["page_ok"] and c["text_ok"] and c["page_rank"] is None


def test_page_hit_but_chunk_text_lacks_key_is_distinguished():
    c = citation_check(_q(), [_src(8, "uraian lain")])
    assert c["page_ok"] and not c["page_text_ok"] and not c["text_ok"]


def test_other_document_with_same_page_number_does_not_count():
    c = citation_check(_q(), [_src(8, "837.403.679.701,11", source="b.pdf")])
    assert not c["page_ok"] and not c["text_ok"]


def test_unanswerable_or_pageless_questions_are_not_checked():
    assert citation_check(_q(kind="near_miss", any=[]), [_src(8)]) is None
    assert citation_check(_q(page=None), [_src(8)]) is None


def _run(correct, citation):
    return {"answer_ok": correct, "citation": citation, "answer": "jawaban"}


GOOD = {"cited": [["a.pdf", 8]], "page_rank": 0, "page_ok": True, "page_text_ok": True, "text_ok": True}
MISS = {"cited": [["a.pdf", 3]], "page_rank": None, "page_ok": False, "page_text_ok": False, "text_ok": False}
PARA = {"cited": [["a.pdf", 8]], "page_rank": 0, "page_ok": True, "page_text_ok": False, "text_ok": False}


def test_summary_counts_only_correct_answers_and_builds_the_queue():
    qs = [_q(), _q(q="dua"), _q(q="tiga")]
    runs = [[_run(True, GOOD), _run(True, MISS), _run(False, MISS)]]
    s = citation_summary(qs, runs)
    assert s["n"] == 2  # jawaban salah tidak ikut
    assert s["page_ok"] == 1 and s["flagged"] == 1
    assert [r["q"] for r in s["queue"]] == ["dua"]
    assert s["queue"][0]["reason"] == "halaman bukti tidak ada di rujukan"
    assert s["top1"] == 1
    assert "batas bawah" in s["note"]


def test_paraphrase_style_flag_is_a_separate_reason():
    s = citation_summary([_q()], [[_run(True, PARA)]])
    assert s["flagged"] == 1
    assert s["queue"][0]["reason"] == "halaman ada, teks potongan tidak memuat kunci"


def test_runs_without_citation_data_give_none():
    assert citation_summary([_q()], [[{"answer_ok": True}]]) is None


def test_queue_lists_a_question_once_across_runs():
    s = citation_summary([_q()], [[_run(True, MISS)], [_run(True, MISS)]])
    assert s["n"] == 2 and s["flagged"] == 2 and len(s["queue"]) == 1
