"""Benchmark RAG yang bisa diulang: ingest dokumen ke koleksi SEMENTARA, jalankan golden, bandingkan dengan baseline.

  .venv/bin/python scripts/benchmark.py --golden benchmarks/golden/fresh_legal_tax.json --docs /folder/dokumen
  ... --repeats 3 --baseline benchmarks/results/sebelumnya.json --fail-on-regression

Koleksi sementara bernama unik dibuat lalu dihapus; koleksi live dan cache semantik tidak disentuh. Dokumen tidak ikut repo:
sediakan folder berisi berkas bernama sama dengan `docs` di golden (symlink boleh). Lihat benchmarks/README.md.
"""
import argparse
import asyncio
import json
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.services.rag.benchmark import citation_check, compare, load_golden, score_question, summarize  # noqa: E402


def _git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        return ""


def environment(args) -> dict:
    from app.core.config import settings
    return {
        "git_commit": _git("rev-parse", "--short", "HEAD"), "git_dirty": bool(_git("status", "--porcelain")),
        "model": settings.DEFAULT_MODEL, "llm_provider": getattr(settings, "LLM_PROVIDER", ""),
        "embedding_model": settings.EMBEDDING_MODEL, "reranker": settings.RERANKER_BACKEND,
        "pool": [settings.HYBRID_DENSE_CANDIDATES, settings.HYBRID_SPARSE_CANDIDATES], "top_k": args.top_k,
        "repeats": args.repeats, "when": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


async def run_benchmark(golden, docs_dir: Path, repeats: int, top_k: int, max_file_mb: int, concurrency: int = 1):
    from langchain_core.documents import Document
    from qdrant_client import AsyncQdrantClient
    from qdrant_client.models import Distance, Modifier, SparseVectorParams, VectorParams

    from app.core.config import settings
    from app.schemas.rag import IngestRequest, RAGQueryRequest
    from app.services.rag import collection_manager
    from app.services.rag.answer_policy import is_refusal, normalize_not_found
    from app.services.rag_service import RAGService
    from app.services.document_parser import DocumentParserService

    settings.MAX_UPLOAD_MB = max_file_mb  # hanya untuk proses benchmark ini
    collection_manager.DEFAULT_CORPUS = [Document(page_content="Penampung kosong.", metadata={"source": "_placeholder"})]
    name = f"{settings.QDRANT_COLLECTION}_bench_{uuid.uuid4().hex[:8]}"
    client = AsyncQdrantClient(url=settings.QDRANT_URL)
    rag = None
    try:
        await client.create_collection(
            collection_name=name,
            vectors_config=VectorParams(size=settings.EMBEDDING_DIMENSION, distance=Distance.COSINE),
            sparse_vectors_config=({settings.SPARSE_VECTOR_NAME: SparseVectorParams(modifier=Modifier.IDF)} if settings.HYBRID_SPARSE_ENABLED else None),
        )
        rag = RAGService(collection_name=name)
        rag.cache_service.enabled = False
        t0 = time.time()
        files = [docs_dir / d for d in golden.docs] if golden.docs else sorted(p for p in docs_dir.iterdir() if p.is_file())
        for f in files:
            items, _ = DocumentParserService.parse_bytes(f.read_bytes(), f.name)
            await rag.ingest_documents(IngestRequest(documents=items))
        ingest_s = round(time.time() - t0)
        runs, walls = [], []
        gate = asyncio.Semaphore(max(1, concurrency))

        async def ask(q):
            async with gate:
                t = time.time()
                resp, lat = await rag.query_rag(RAGQueryRequest(question=q.q, top_k=top_k))
                ms = round((time.time() - t) * 1000)
            src = [s.content for s in (resp.sources or [])]
            refs = [{"source": (s.metadata or {}).get("source"), "page": s.page, "content": s.content}
                    for s in (resp.sources or [])]
            refused = is_refusal(normalize_not_found(resp.answer))
            return {**score_question(q, resp.answer, src, refused), "ms": ms, "n_src": len(src), "answer": resp.answer,
                    "refused": refused, "confidence": getattr(lat, "confidence_score", None),
                    "citation": citation_check(q, refs)}

        for r in range(repeats):
            t_run = time.time()
            run = await asyncio.gather(*(ask(q) for q in golden.questions))  # urutan hasil mengikuti urutan pertanyaan
            walls.append(round(time.time() - t_run, 1))
            runs.append(list(run))
            qps = len(run) / walls[-1] if walls[-1] else 0
            print(f"  run {r + 1}/{repeats} selesai: {walls[-1]} dtk untuk {len(run)} pertanyaan "
                  f"(konkurensi {concurrency}, {qps:.2f} pertanyaan/dtk)", flush=True)
        run_benchmark.last_walls = walls
        return runs, ingest_s
    finally:
        if rag is not None:
            for col in (name, rag.cache_service.collection_name):
                try:
                    await client.delete_collection(col)
                except Exception:
                    pass
        await client.close()


def print_summary(golden, summary, show_failures: bool) -> None:
    o, oo, lat = summary["overall"], summary["ood"], summary["latency_ms"]
    print(f"\n== {golden.name} | {summary['runs']} run | model dan pool lihat berkas hasil")
    print(f"jawaban benar : {o['answers']} / {o['n']}   retrieval: {o['retrieval']} / {o['n']}   tidak stabil: {o['unstable']}")
    print(f"di luar cakupan ditolak: {oo['refused']} / {oo['n']}   latensi median {lat['median']} ms, p90 {lat['p90']} ms")
    for kind, v in (summary.get("by_kind") or {}).items():
        got = v.get("answers", v.get("refused"))
        print(f"  {kind:11} {got} / {v['n']}  selang 95% {v['ci'][0]:.2f}-{v['ci'][1]:.2f}")
    a, fr = summary.get("answered"), summary.get("false_refusal")
    if a:
        print(f"jawaban salah dari yang dijawab: {a['wrong']} / {a['n']} ({a['wrong_rate']:.2f}, selang {a['ci'][0]:.2f}-{a['ci'][1]:.2f})")
    sp = summary.get("separation")
    if sp and sp.get("auroc") is not None:
        print(f"pemisahan skor (AUROC) benar vs salah: {sp['auroc']:.2f} (selang {sp['ci'][0]:.2f}-{sp['ci'][1]:.2f}); "
              f"jawaban salah di atas median skor benar: {sp['wrong_at_or_above_correct_median']:.2f} | {sp['note']}")
    elif sp:
        print(f"pemisahan skor (AUROC): tak terukur | {sp['note']}")
    if fr:
        print(f"pertanyaan berjawaban yang ditolak: {fr['refused']} / {fr['n']} (selang {fr['ci'][0]:.2f}-{fr['ci'][1]:.2f})")
    ci = summary.get("citations")
    if ci:
        print(f"sitasi (rujukan memuat halaman bukti, dari jawaban benar): {ci['page_ok']} / {ci['n']} "
              f"(selang {ci['ci'][0]:.2f}-{ci['ci'][1]:.2f}); di peringkat 1: {ci['top1']}; ditandai untuk dibaca: {ci['flagged']}")
        for row in ci["queue"][:8]:
            print(f"  ? hal.{row['page']} {row['doc']} | {row['reason']} | {row['q'][:70]}")
        print(f"  ({ci['note']})")
    g = summary.get("gate") or {}
    if g:
        print("gerbang (skor kepercayaan): " + "  ".join(f"{k}={v}" for k, v in g.items()))
    for d, v in summary["by_doc"].items():
        print(f"  {d or '-':10} jawaban {v['answers']}/{v['n']}  retrieval {v['retrieval']}/{v['n']}  tidak stabil {v['unstable']}")
    if show_failures:
        print("\nPertanyaan yang tidak selalu benar:")
        for p in summary["per_question"]:
            if not p["ood"] and p["answer_rate"] < 1:
                print(f"  [{p['answer_rate']:.2f}{' ~' if p['unstable'] else ''}] {p['q'][:70]} | {p['answers'][0][:110]!r}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--golden", required=True, type=Path)
    ap.add_argument("--docs", required=True, type=Path, help="folder berisi dokumen sesuai daftar `docs` di golden")
    ap.add_argument("--repeats", type=int, default=1, help="ulang N kali untuk mengukur ketidakstabilan jawaban")
    ap.add_argument("--top-k", type=int, default=3)
    ap.add_argument("--out", type=Path, help="berkas hasil JSON (bawaan: benchmarks/results/<nama>-<waktu>.json)")
    ap.add_argument("--baseline", type=Path, help="hasil sebelumnya untuk dibandingkan")
    ap.add_argument("--fail-on-regression", action="store_true", help="kode keluar 1 bila ada regresi terhadap baseline")
    ap.add_argument("--answer-tolerance", type=float, default=1.0, help="penurunan jawaban benar yang masih dianggap noise")
    ap.add_argument("--max-file-mb", type=int, default=200)
    ap.add_argument("--concurrency", type=int, default=1,
                    help="jumlah pertanyaan yang diajukan bersamaan (uji kapasitas; hasil hanya berlaku untuk mesin ini)")
    ap.add_argument("--show-failures", action="store_true")
    args = ap.parse_args()

    golden = load_golden(args.golden)
    missing = [d for d in golden.docs if not (args.docs / d).is_file()]
    if missing:
        print(f"Dokumen tidak ada di {args.docs}: {missing}\nLihat benchmarks/README.md untuk nama berkas yang diharapkan.")
        return 2
    runs, ingest_s = asyncio.run(run_benchmark(golden, args.docs, args.repeats, args.top_k, args.max_file_mb, args.concurrency))
    summary = summarize(golden.questions, runs)
    print_summary(golden, summary, args.show_failures)
    env = environment(args)
    env["concurrency"] = args.concurrency
    env["wall_seconds"] = getattr(run_benchmark, "last_walls", [])
    result = {"golden": golden.name, "env": env, "ingest_seconds": ingest_s, "summary": summary}
    out = args.out or ROOT / "benchmarks" / "results" / f"{golden.name}-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nHasil disimpan: {out}")
    if args.baseline:
        base = json.loads(args.baseline.read_text(encoding="utf-8"))
        cmp = compare(base["summary"], summary, args.answer_tolerance)
        print(f"\nvs baseline ({base.get('env', {}).get('git_commit', '?')}): jawaban {cmp['answers_delta']:+}, retrieval {cmp['retrieval_delta']:+}, "
              f"di luar cakupan {cmp['ood_delta']:+}, median ms {cmp['median_ms'][0]} -> {cmp['median_ms'][1]}")
        for c in cmp["changes"]:
            print(f"  {c['answer_delta']:+.2f} jawaban {c['retrieval_delta']:+.2f} retrieval | {c['q'][:70]}")
        if cmp["regressions"]:
            print("REGRESI:", "; ".join(cmp["regressions"]))
            if args.fail_on_regression:
                return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
