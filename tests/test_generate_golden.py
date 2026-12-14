"""Validasi mesin untuk draf golden: bukti harus kutipan persis, pertanyaan tidak boleh bocor atau merujuk teks."""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location("generate_golden", Path(__file__).resolve().parent.parent / "scripts" / "generate_golden.py")
gg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gg)

PAGE = "Tarif PPN yang berlaku sejak 1 April 2022 adalah 11 persen dari dasar pengenaan pajak untuk barang kena pajak."


def test_valid_question_passes_and_whitespace_case_are_ignored():
    assert gg.validate("Berapa tarif PPN sejak April 2022?", "adalah 11 persen dari dasar", PAGE) is None
    assert gg.validate("Berapa tarif PPN sejak April 2022?", "ADALAH  11\npersen dari dasar", PAGE) is None


def test_evidence_must_be_verbatim_and_right_length():
    assert "persis" in gg.validate("Berapa tarif PPN sejak April 2022?", "adalah sebelas persen dari dasar", PAGE)
    assert "3-12" in gg.validate("Berapa tarif PPN sejak April 2022?", "11 persen", PAGE)


def test_question_must_not_leak_evidence_or_point_at_the_page():
    assert "membocorkan" in gg.validate("Apakah tarifnya adalah 11 persen dari dasar pengenaan?", "adalah 11 persen dari dasar", PAGE)
    assert "merujuk" in gg.validate("Berapa tarif yang disebut pada halaman ini?", "adalah 11 persen dari dasar", PAGE)
    assert "pendek" in gg.validate("Berapa tarif?", "adalah 11 persen dari dasar", PAGE)


def test_parse_reply_extracts_json_from_chatter():
    assert gg.parse_reply('Tentu! {"question": "a", "evidence": "b"} semoga membantu') == {"question": "a", "evidence": "b"}
    assert gg.parse_reply('{"skip": true}') == {"skip": True}
    assert gg.parse_reply("bukan json") is None
    assert gg.parse_reply("{rusak") is None


def test_evidence_must_be_unique_in_the_document():
    doc = PAGE + " Halaman lain. " + PAGE
    assert "unik" in gg.validate("Berapa tarif PPN sejak April 2022?", "adalah 11 persen dari dasar", PAGE, doc)
    assert gg.validate("Berapa tarif PPN sejak April 2022?", "adalah 11 persen dari dasar", PAGE, PAGE) is None


# ---- kunci jawaban pendek --------------------------------------------------------------------------------------------

Q = "Berapa tarif PPN sejak April 2022?"
EV = "adalah 11 persen dari dasar"


def test_short_answer_key_must_appear_in_the_evidence():
    assert gg.validate(Q, EV, PAGE, answer="11 persen") is None
    assert gg.validate(Q, EV, PAGE, answer="11") is None  # angka dicocokkan sebagai angka, bukan substring teks
    assert "kunci" in gg.validate(Q, EV, PAGE, answer="12 persen")


def test_answer_key_must_be_short_and_not_trivially_weak():
    assert "pendek" in gg.validate(Q, EV, PAGE, answer="adalah 11 persen dari dasar pengenaan pajak untuk barang kena pajak")
    assert "lemah" in gg.validate("Berapa tahun masa jabatannya menurut pasal ini?", "dipilih untuk 5 (lima) tahun masa jabatan", "dipilih untuk 5 (lima) tahun masa jabatan", answer="5")
    assert "kunci" in gg.validate(Q, EV, PAGE, answer="")


def test_question_must_not_contain_its_own_answer():
    assert "membocorkan" in gg.validate("Apakah tarif PPN sejak April 2022 sebesar 11 persen?", EV, PAGE, answer="11 persen")


def test_headings_truncated_lists_and_question_echoes_are_rejected():
    page = "PEJABAT YANG MENETAPKAN DOKUMEN SOP. Beberapa hal umum yang dapat dilakukan dalam penilaian kebutuhan SOP:"
    assert "judul" in gg.validate("Siapa yang berwenang menetapkan dokumen SOP?", "PEJABAT YANG MENETAPKAN DOKUMEN SOP", page, answer="PEJABAT")
    assert "terpotong" in gg.validate("Apa hal umum dalam penilaian kebutuhan?", "dapat dilakukan dalam penilaian kebutuhan SOP:", page, answer="penilaian")
    assert "mirip" in gg.validate("Penilaian kebutuhan SOP: hal umum apa yang dapat dilakukan?", "hal umum yang dapat dilakukan dalam penilaian", "hal umum yang dapat dilakukan dalam penilaian kebutuhan SOP", answer="umum")


class _Fake:
    def __init__(self, replies):
        self.replies = list(replies)

    async def ainvoke(self, _prompt):
        class R:
            pass
        r = R()
        r.content = self.replies.pop(0)
        return r


def test_generate_emits_short_key_and_keeps_the_quote_separately():
    import asyncio
    import random

    reply = '{"question": "Berapa tarif PPN sejak April 2022?", "answer": "11 persen", "evidence": "adalah 11 persen dari dasar"}'
    got = asyncio.run(gg.generate([(3, PAGE)], _Fake([reply]), 1, random.Random(1), PAGE))
    assert len(got) == 1
    item = got[0]
    assert item["any"] == ["11 persen"]
    assert item["evidence_quote"] == EV
    assert item["kind"] == "answerable" and item["page"] == 3 and item["needs_review"] is True


def test_generate_skips_replies_without_an_answer_key():
    import asyncio
    import random

    reply = '{"question": "Berapa tarif PPN sejak April 2022?", "evidence": "adalah 11 persen dari dasar"}'
    got = asyncio.run(gg.generate([(3, PAGE)], _Fake([reply] * 8), 1, random.Random(1), PAGE))
    assert got == []
