"""Inti harness benchmark RAG yang murni (tanpa I/O): memuat golden, mencocokkan bukti, merangkum, dan membandingkan.

Dipakai oleh scripts/benchmark.py. Dirancang agar hasil bisa diulang dan dibandingkan lintas perubahan kode: golden
berisi pertanyaan + potongan bukti (bukan dokumennya), setiap pertanyaan bisa dijalankan beberapa kali, dan keluarannya
menyertakan ketidakstabilan jawaban (model kecil sering membalik jawaban antar-run walau retrieval sama).
"""
import json
import math
import random
import re
import statistics
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

_DASHES = re.compile(r"[‐-―−]")
_SPACE = re.compile(r"\s+")
_NUMBER = re.compile(r"\d[\d.,]*\d|\d")
_PURE_NUMBER_ITEM = re.compile(r"^(?:rp\.?\s*)?\d[\d.,]*\d%?$|^\d%?$", re.IGNORECASE)


def normalize(text: str) -> str:
    return _SPACE.sub(" ", _DASHES.sub("-", text or "")).lower().strip()


def _canonical_number(token: str) -> str:
    """Bentuk kanonik angka tanpa memedulikan gaya pemisah. Pemisah terakhir yang diikuti 1-2 digit dibaca sebagai desimal
    (nol di belakangnya dibuang); selain itu pemisah dianggap ribuan. '1.867,87' = '1,867.87' = '1867.87';
    '10.000,00' = '10.000' = '10000'; '14,00' = '14'; '0,50' = '0,5'; tetapi '1,4' (1.4) tidak sama dengan '14'."""
    m = re.match(r"^(.*\d)([.,])(\d{1,2})$", token)
    if m:
        integer = re.sub(r"\D", "", m.group(1))
        frac = m.group(3).rstrip("0")
        return integer + ("." + frac if frac else "")
    return re.sub(r"\D", "", token)


def _numeric_item(item: str) -> Optional[str]:
    """Bentuk kanonik bila `item` murni angka (boleh 'Rp' di depan atau '%' di belakang) dengan >= 2 digit; selain itu None."""
    t = normalize(item)
    if not _PURE_NUMBER_ITEM.match(t):
        return None
    m = _NUMBER.search(t)
    canon = _canonical_number(m.group(0)) if m else ""
    return canon if len(re.sub(r"\D", "", canon)) >= 2 else None


def match_evidence(text: str, items: List[str]) -> bool:
    """True bila salah satu bukti ada di `text`.

    Butir yang murni angka dicocokkan sebagai token angka tanpa memedulikan pemisah ('1,09' = '1.09', '19,38' = '19.38'),
    bukan sebagai substring, supaya '10.000' tidak cocok dengan '110.000'. Selain itu pencocokan substring ternormalisasi.
    """
    norm_text = normalize(text)
    text_keys = None
    for item in items:
        key = _numeric_item(item)
        if key is not None:
            if text_keys is None:
                text_keys = {_canonical_number(m.group(0)) for m in _NUMBER.finditer(norm_text)}
            if key in text_keys:
                return True
        elif normalize(item) in norm_text:
            return True
    return False


KINDS = ("answerable", "near_miss", "far_ood")


def wilson_interval(k: float, n: int, z: float = 1.96) -> tuple:
    """Selang kepercayaan Wilson (95% bawaan) untuk proporsi k/n. Tanpa data (n=0) mengembalikan (0, 1): tidak informatif."""
    if n <= 0:
        return (0.0, 1.0)
    p = k / n
    denom = 1 + z * z / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (max(0.0, (centre - margin) / denom), min(1.0, (centre + margin) / denom))


def _ci(k: float, n: int) -> List[float]:
    lo, hi = wilson_interval(k, n)
    return [round(lo, 3), round(hi, 3)]


@dataclass
class Question:
    q: str
    any: List[str] = field(default_factory=list)
    doc: str = ""
    ood: bool = False
    category: str = ""
    kind: str = ""  # answerable | near_miss | far_ood; kosong = turunan dari `ood`
    page: Optional[int] = None

    @property
    def effective_kind(self) -> str:
        return self.kind or ("far_ood" if self.ood else "answerable")


@dataclass
class Golden:
    name: str
    docs: List[str]
    questions: List[Question]


def load_golden(path: Path) -> Golden:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "questions" not in data:
        raise ValueError("golden harus objek dengan kunci 'name', 'docs', 'questions'")
    questions = []
    for i, raw in enumerate(data["questions"]):
        kind = raw.get("kind") or ""
        if kind and kind not in KINDS:
            raise ValueError(f"pertanyaan #{i}: kind '{kind}' tidak dikenal (harus salah satu dari {', '.join(KINDS)})")
        if kind == "answerable" and raw.get("ood"):
            raise ValueError(f"pertanyaan #{i}: kind 'answerable' bertentangan dengan ood: true")
        ood = bool(raw.get("ood")) or kind in ("near_miss", "far_ood")
        page = raw.get("page")
        q = Question(q=raw.get("q", ""), any=list(raw.get("any") or []), doc=raw.get("doc", ""),
                     ood=ood, category=raw.get("category", ""), kind=kind or ("far_ood" if ood else "answerable"),
                     page=page if isinstance(page, int) else None)
        if not q.q.strip():
            raise ValueError(f"pertanyaan #{i} kosong")
        if not q.ood and not q.any:
            raise ValueError(f"pertanyaan #{i} ('{q.q[:40]}') bukan OOD tetapi tidak punya 'any' (bukti)")
        questions.append(q)
    return Golden(name=data.get("name", Path(path).stem), docs=list(data.get("docs") or []), questions=questions)


def score_question(q: Question, answer: str, source_texts: List[str], refused: bool) -> Dict[str, Any]:
    """Penilaian satu run. `refused` = jawaban adalah pesan not-found baku."""
    if q.ood:
        ok = refused or not source_texts
        return {"retrieval_ok": not source_texts, "answer_ok": ok}
    return {
        "retrieval_ok": bool(source_texts) and match_evidence(" ".join(source_texts), q.any),
        "answer_ok": (not refused) and match_evidence(answer, q.any),
    }


def _pct(values: List[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return s[min(len(s) - 1, int(round(p * (len(s) - 1))))]


def gate_summary(questions: List[Question], runs: List[List[Dict[str, Any]]]) -> Dict[str, Any]:
    """Seberapa diskriminatif skor gerbang: skor rata-rata pertanyaan yang dijawab benar, salah, dan di luar cakupan.

    Gerbang yang baik memberi skor tinggi pada jawaban benar dan rendah pada yang salah/di luar cakupan. Selisih kecil
    antara `benar` dan `salah` berarti gerbang tidak menyaring jawaban dari potongan yang keliru."""
    groups: Dict[str, List[float]] = {"benar": [], "salah": [], "ood": []}
    for run in runs:
        for q, r in zip(questions, run):
            c = r.get("confidence")
            if c is None:
                continue
            groups["ood" if q.ood else ("benar" if r["answer_ok"] else "salah")].append(float(c))
    out: Dict[str, Any] = {}
    for name, vals in groups.items():
        if vals:
            out[f"{name}_n"] = len(vals)
            out[f"{name}_mean"] = round(statistics.mean(vals), 3)
            out[f"{name}_min"] = round(min(vals), 3)
            out[f"{name}_max"] = round(max(vals), 3)
    return out


def auroc(positives: List[float], negatives: List[float]) -> Optional[float]:
    """Peluang skor acak dari `positives` lebih tinggi daripada dari `negatives` (seri dihitung setengah). None bila salah satu kosong.
    0,5 = skor tidak memisahkan sama sekali; 1,0 = pemisahan sempurna."""
    if not positives or not negatives:
        return None
    wins = sum(1.0 if p > n else 0.5 if p == n else 0.0 for p in positives for n in negatives)
    return wins / (len(positives) * len(negatives))


def _bootstrap_ci(pos: List[float], neg: List[float], rounds: int = 500) -> List[float]:
    rng = random.Random(0)  # tetap: laporan yang sama untuk data yang sama
    vals = sorted(
        auroc([rng.choice(pos) for _ in pos], [rng.choice(neg) for _ in neg]) for _ in range(rounds)
    )
    return [round(vals[int(0.025 * (rounds - 1))], 3), round(vals[int(0.975 * (rounds - 1))], 3)]


def separation(questions: List[Question], runs: List[List[Dict[str, Any]]]) -> Optional[Dict[str, Any]]:
    """Seberapa baik skor kepercayaan memisahkan jawaban benar dari jawaban salah, di antara jawaban yang dilepas (tidak ditolak).

    Salah = pertanyaan berjawaban yang dijawab keliru, atau pertanyaan tanpa jawaban (near_miss/far_ood) yang tetap dijawab. Bila jawaban
    salah berskor tinggi berada di pita yang sama dengan jawaban benar, tidak ada ambang pada skor ini yang bisa menyaringnya dan
    yang dibutuhkan adalah sinyal kedua. None bila hasil tidak mencatat penolakan atau skor."""
    if not _refusal_data(runs):
        return None
    right: List[float] = []
    wrong: List[float] = []
    for run in runs:
        for q, r in zip(questions, run):
            c = r.get("confidence")
            if r["refused"] or c is None:
                continue
            (wrong if (q.ood or not r["answer_ok"]) else right).append(float(c))
    out: Dict[str, Any] = {"n_correct": len(right), "n_wrong": len(wrong)}
    score = auroc(right, wrong)
    if score is None:
        return {**out, "auroc": None, "ci": None, "ci_degenerate": False, "wrong_at_or_above_correct_median": None,
                "note": "salah satu kelompok kosong (tidak ada jawaban benar atau tidak ada jawaban salah yang dilepas): pemisahan tak terukur"}
    ci = _bootstrap_ci(right, wrong)
    degenerate = ci[0] == ci[1]
    med = statistics.median(right)
    out.update({
        "auroc": round(score, 3), "ci": ci, "ci_degenerate": degenerate,
        "wrong_at_or_above_correct_median": round(sum(w >= med for w in wrong) / len(wrong), 3),
        "note": (f"tanpa tumpang-tindih pada sampel (n={len(right)} benar, {len(wrong)} salah); selang bootstrap tidak informatif, baca n"
                 if degenerate else f"n={len(right)} benar, {len(wrong)} salah; 0,5 = skor tak memisahkan, 1,0 = sempurna"),
    })
    return out


def _by_kind(questions: List[Question], runs: List[List[Dict[str, Any]]]) -> Dict[str, Any]:
    """Per jenis butir: untuk pertanyaan tanpa jawaban, berapa yang ditolak (dengan selang); untuk yang terjawab, berapa benar."""
    out: Dict[str, Any] = {}
    for kind in KINDS:
        idx = [i for i, q in enumerate(questions) if q.effective_kind == kind]
        if not idx:
            continue
        k = sum(bool(run[i]["answer_ok"]) for run in runs for i in idx)
        n = len(idx) * len(runs)
        key = "answers" if kind == "answerable" else "refused"
        out[kind] = {"n": len(idx), key: round(k / len(runs), 3), "ci": _ci(k, n)}
    return out


def _refusal_data(runs: List[List[Dict[str, Any]]]) -> bool:
    return bool(runs) and all("refused" in r for run in runs for r in run)


def _answered_wrong(questions: List[Question], runs: List[List[Dict[str, Any]]]) -> Optional[Dict[str, Any]]:
    """Dari jawaban yang diberikan (tidak ditolak), berapa yang salah. Jawaban atas pertanyaan tanpa jawaban selalu salah.
    None bila hasil lama tidak mencatat penolakan: lebih baik tidak melapor daripada menebak."""
    if not _refusal_data(runs):
        return None
    n = wrong = 0
    for run in runs:
        for q, r in zip(questions, run):
            if r["refused"]:
                continue
            n += 1
            if q.ood or not r["answer_ok"]:
                wrong += 1
    return {"n": n, "wrong": wrong, "wrong_rate": round(wrong / n, 3) if n else 0.0, "ci": _ci(wrong, n)}


def _false_refusal(questions: List[Question], runs: List[List[Dict[str, Any]]]) -> Optional[Dict[str, Any]]:
    """Pertanyaan yang punya jawaban tetapi ditolak."""
    if not _refusal_data(runs):
        return None
    pairs = [(q, r) for run in runs for q, r in zip(questions, run) if not q.ood]
    k = sum(bool(r["refused"]) for _, r in pairs)
    return {"n": len(pairs) // len(runs), "refused": round(k / len(runs), 3), "ci": _ci(k, len(pairs))}


def citation_check(q: Question, sources: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Periksa rujukan yang ditampilkan untuk satu pertanyaan. `sources` = [{source, page, content}] berurutan.

    Rujukan dibuat sistem dari potongan peringkat atas, bukan dari klaim model: ini mengukur apakah
    pengguna diberi halaman yang memuat bukti. None bila pertanyaan tak berjawaban atau tanpa `page`."""
    if q.ood or q.effective_kind != "answerable" or q.page is None:
        return None
    same_doc = [s for s in sources if not q.doc or Path(str(s.get("source") or "")).name == Path(q.doc).name]
    at_page = [s for s in same_doc if s.get("page") == q.page]
    rank = next((i for i, s in enumerate(same_doc) if s.get("page") == q.page), None)
    return {
        "cited": [[s.get("source"), s.get("page")] for s in sources],
        "page_rank": rank,
        "page_ok": bool(at_page),
        "page_text_ok": any(match_evidence(s.get("content") or "", q.any) for s in at_page),
        "text_ok": any(match_evidence(s.get("content") or "", q.any) for s in same_doc),
    }


def _citation_reason(c: Dict[str, Any]) -> Optional[str]:
    if not c["page_ok"]:
        return "halaman bukti tidak ada di rujukan"
    if not c["page_text_ok"]:
        return "halaman ada, teks potongan tidak memuat kunci"
    return None


def citation_summary(questions: List[Question], runs: List[List[Dict[str, Any]]]) -> Optional[Dict[str, Any]]:
    """Antrean tinjauan sitasi atas jawaban yang benar. Bukan pernyataan salah/benar: tumpang-tindih leksikal adalah
    batas bawah dan menandai parafrase, jadi subset yang ditandai dibaca manusia."""
    n = page_ok = top1 = flagged = 0
    queue: Dict[int, Dict[str, Any]] = {}
    for run in runs:
        for i, q in enumerate(questions):
            r = run[i]
            c = r.get("citation")
            if not c or not r.get("answer_ok") or q.page is None:
                continue
            n += 1
            page_ok += bool(c["page_ok"])
            top1 += c.get("page_rank") == 0
            reason = _citation_reason(c)
            if reason:
                flagged += 1
                queue.setdefault(i, {"q": q.q, "doc": q.doc, "page": q.page, "cited": c["cited"][:6],
                                     "reason": reason, "answer": (r.get("answer") or "")[:200]})
    if not n:
        return None
    return {
        "n": n, "page_ok": page_ok, "page_ok_rate": round(page_ok / n, 3), "ci": _ci(page_ok, n),
        "top1": top1, "flagged": flagged, "queue": list(queue.values()),
        "note": "rujukan dibuat sistem dari potongan peringkat atas, bukan klaim model; tanda adalah batas bawah "
                "(parafrase dan tabel akan ikut tertandai), baca antreannya sebelum menyebutnya salah",
    }


def summarize(questions: List[Question], runs: List[List[Dict[str, Any]]]) -> Dict[str, Any]:
    """`runs[r][i]` = hasil run ke-r untuk pertanyaan ke-i (kunci retrieval_ok, answer_ok, ms, ...)."""
    n_runs = len(runs)
    per_question = []
    for i, q in enumerate(questions):
        rs = [run[i] for run in runs]
        ans = [bool(r["answer_ok"]) for r in rs]
        per_question.append({
            "q": q.q, "doc": q.doc, "ood": q.ood, "category": q.category, "kind": q.effective_kind,
            "retrieval_rate": sum(bool(r["retrieval_ok"]) for r in rs) / n_runs,
            "answer_rate": sum(ans) / n_runs,
            "unstable": 0 < sum(ans) < n_runs,
            "answers": [r.get("answer", "")[:300] for r in rs],
            "n_src": [r.get("n_src", 0) for r in rs],
        })

    def agg(items: List[Dict[str, Any]]) -> Dict[str, Any]:
        return {
            "n": len(items),
            "retrieval": round(sum(p["retrieval_rate"] for p in items), 3),
            "answers": round(sum(p["answer_rate"] for p in items), 3),
            "unstable": sum(p["unstable"] for p in items),
        }

    normal = [p for p in per_question if not p["ood"]]
    ood = [p for p in per_question if p["ood"]]
    by_doc: Dict[str, Any] = {}
    for d in sorted({p["doc"] for p in normal}):
        by_doc[d] = agg([p for p in normal if p["doc"] == d])
    ms = [r["ms"] for run in runs for r in run if "ms" in r]
    return {
        "by_kind": _by_kind(questions, runs),
        "answered": _answered_wrong(questions, runs),
        "separation": separation(questions, runs),
        "citations": citation_summary(questions, runs),
        "false_refusal": _false_refusal(questions, runs),
        "gate": gate_summary(questions, runs),
        "runs": n_runs,
        "overall": agg(normal),
        "ood": {"n": len(ood), "refused": round(sum(p["answer_rate"] for p in ood), 3)},
        "by_doc": by_doc,
        "latency_ms": {"median": round(statistics.median(ms)) if ms else 0, "p90": round(_pct(ms, 0.9)) if ms else 0},
        "per_question": per_question,
    }


def compare(baseline: Dict[str, Any], current: Dict[str, Any], answer_tolerance: float = 1.0) -> Dict[str, Any]:
    """Bandingkan dua hasil `summarize`. Regresi bila jawaban benar turun lebih dari `answer_tolerance` pertanyaan
    (selisih 1 masih noise untuk model kecil) atau pertanyaan di luar cakupan ada yang tak lagi ditolak."""
    base_q = {p["q"]: p for p in baseline["per_question"]}
    changes = []
    for p in current["per_question"]:
        b = base_q.get(p["q"])
        if b is None:
            continue
        d_ans = round(p["answer_rate"] - b["answer_rate"], 3)
        d_ret = round(p["retrieval_rate"] - b["retrieval_rate"], 3)
        if d_ans or d_ret:
            changes.append({"q": p["q"], "doc": p["doc"], "answer_delta": d_ans, "retrieval_delta": d_ret})
    d_answers = round(current["overall"]["answers"] - baseline["overall"]["answers"], 3)
    d_ood = round(current["ood"]["refused"] - baseline["ood"]["refused"], 3)
    regressions = []
    if d_answers < -answer_tolerance:
        regressions.append(f"jawaban benar turun {abs(d_answers)} (toleransi {answer_tolerance})")
    if d_ood < 0:
        regressions.append(f"penolakan di luar cakupan turun {abs(d_ood)}")
    return {
        "answers_delta": d_answers, "retrieval_delta": round(current["overall"]["retrieval"] - baseline["overall"]["retrieval"], 3),
        "ood_delta": d_ood,
        "median_ms": [baseline["latency_ms"]["median"], current["latency_ms"]["median"]],
        "changes": changes, "regressions": regressions,
    }
