"""Kalibrasi gerbang kepercayaan dari set evaluasi per deployment (dokumen perusahaan + pertanyaan berlabel).

Skor reranker tidak punya skala universal (tiap model dan korpus berbeda), jadi ambang tidak boleh dianggap portabel.
Modul ini mengumpulkan hasil retrieval SEKALI per pertanyaan lalu mencari pasangan ambang (atas, bawah) terbaik
secara offline. Tidak memanggil LLM.

Format pertanyaan (sama dengan tests/golden/*.json): {"q": str, "any": [bukti...]} atau {"q": str, "ood": true}.
"""

import re
from dataclasses import dataclass
from itertools import product
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.services.rag.confidence_gate import assess_retrieval
from app.services.rag.crag_evaluator import CRAGEvaluator, CRAGAction


@dataclass
class Record:
    question: str
    ood: bool
    evidence: Tuple[str, ...]
    ranked: List[Dict[str, Any]]  # hasil fusi untuk pertanyaan ini (sudah terurut)
    kind: str = ""  # answerable | near_miss | far_ood (opsional; ood=True sudah cukup untuk perhitungan)


_DASHES = re.compile(r"[\u2010-\u2015\u2212]")


def _norm(text: str) -> str:
    """Spasi dipadatkan, huruf kecil, dan semua jenis tanda hubung/dash disamakan (PDF sering memakai en dash)."""
    return re.sub(r"\s+", " ", _DASHES.sub("-", text)).lower()


def decide(record: Record, upper: float, lower: float) -> Tuple[bool, List[Dict[str, Any]]]:
    """Meniru assess_retrieval dengan ambang yang diberikan; mengembalikan (yakin, ranked_yang_dipakai)."""
    crag = CRAGEvaluator(upper_threshold=upper, lower_threshold=lower)
    action, _ = crag.evaluate_retrieval(record.ranked, query=record.question)
    if action == CRAGAction.CORRECT:
        return True, record.ranked
    if action == CRAGAction.AMBIGUOUS:
        refined, ok = crag.refine_knowledge_strips(record.ranked, record.question)
        if ok:
            return True, list(refined)
    return False, record.ranked


def outcome(record: Record, upper: float, lower: float, top_k: int) -> bool:
    """True bila keputusan benar: OOD ditolak, atau pertanyaan terjawab lolos dan bukti ada di top_k."""
    confident, ranked = decide(record, upper, lower)
    if record.ood:
        return not confident
    text = _norm(" ".join(r["text"] for r in ranked[:top_k]))
    return confident and any(_norm(e) in text for e in record.evidence)


def confident_and_wrong(record: Record, upper: float, lower: float, top_k: int) -> Tuple[bool, bool]:
    """(diyakini, salah). Salah = diyakini padahal pertanyaan tanpa jawaban, atau buktinya tidak ada di top_k.
    Ini kesalahan yang paling dihindari: gerbang melepas jawaban yang tidak berdasar."""
    confident, ranked = decide(record, upper, lower)
    if not confident:
        return False, False
    if record.ood:
        return True, True
    text = _norm(" ".join(r["text"] for r in ranked[:top_k]))
    return True, not any(_norm(e) in text for e in record.evidence)


def grid_search(
    records: Sequence[Record], top_k: int,
    uppers: Sequence[float] = tuple(x / 100 for x in range(25, 76, 5)),
    lowers: Sequence[float] = tuple(x / 100 for x in range(10, 56, 5)),
) -> List[Dict[str, float]]:
    """Semua kombinasi (atas >= bawah), diurutkan menurun menurut akurasi seimbang lalu tingkat jawab."""
    answerable = [r for r in records if not r.ood]
    ood = [r for r in records if r.ood]
    rows = []
    for upper, lower in product(uppers, lowers):
        if lower > upper:
            continue
        hit = sum(outcome(r, upper, lower, top_k) for r in answerable) / max(1, len(answerable))
        abstain = sum(outcome(r, upper, lower, top_k) for r in ood) / max(1, len(ood))
        flags = [confident_and_wrong(r, upper, lower, top_k) for r in records]
        answered = sum(c for c, _ in flags)
        wrong = sum(w for _, w in flags)
        rows.append({"upper": upper, "lower": lower, "hit": hit, "abstain": abstain, "balanced": (hit + abstain) / 2,
                     "answered": answered, "wrong": (wrong / answered) if answered else 0.0})
    # urutan: akurasi seimbang, lalu utamakan tidak salah-menolak (hit), lalu ambang yang lebih rendah (kurang agresif)
    rows.sort(key=lambda x: (-x["balanced"], -x["hit"], x["upper"], x["lower"]))
    return rows


def recommend(rows: List[Dict[str, float]], current: Tuple[float, float], max_wrong: Optional[float] = None) -> Dict[str, Any]:
    """Rekomendasi = pusat dataran (plateau) konfigurasi yang setara terbaik, bukan satu titik di tepinya.

    Titik di tepi dataran paling rentan overfit pada set evaluasi kecil; pusat dataran paling tahan terhadap
    pergeseran distribusi skor. Baris untuk ambang saat ini disertakan sebagai pembanding.
    """
    now = next((r for r in rows if (round(r["upper"], 2), round(r["lower"], 2)) == (round(current[0], 2), round(current[1], 2))), None)
    feasible = rows
    if max_wrong is not None:
        # Batas salah-jawab ditetapkan lebih dulu; baru di dalamnya dicari konfigurasi yang paling banyak menjawab benar.
        feasible = sorted((r for r in rows if r["wrong"] <= max_wrong), key=lambda r: (-r["hit"], -r["balanced"], r["upper"], r["lower"]))
        if not feasible:
            return {"best": None, "current": now, "top5": rows[:5], "plateau_size": 0, "feasible": 0}
    rows_ = feasible
    top_balanced = rows_[0]["balanced"]
    plateau = [r for r in rows_ if r["balanced"] >= top_balanced - 0.01 and r["hit"] >= rows_[0]["hit"] - 0.01]
    mid_upper = sorted(r["upper"] for r in plateau)[len(plateau) // 2]
    mid_lower = sorted(r["lower"] for r in plateau)[len(plateau) // 2]
    best = min(plateau, key=lambda r: (abs(r["upper"] - mid_upper) + abs(r["lower"] - mid_lower), -r["hit"]))
    return {"best": best, "current": now, "top5": rows[:5], "plateau_size": len(plateau), "feasible": len(feasible)}
