"""Kalibrasi ambang gerbang kepercayaan untuk satu deployment (satu perusahaan).

  .venv/bin/python scripts/calibrate_gate.py <folder_dokumen> <pertanyaan.json> [--top-k 3]

- <folder_dokumen>: PDF/DOCX/MD/TXT milik perusahaan (di-ingest ke koleksi SEMENTARA yang dihapus setelahnya;
  koleksi live tidak disentuh).
- <pertanyaan.json>: daftar {"q": ..., "any": ["bukti"]} untuk pertanyaan terjawab dan {"q": ..., "ood": true}
  untuk pertanyaan di luar dokumen. Minimal ±20 jawab dan ±6 luar-domain; lebih banyak lebih andal.
Hasil: pasangan MIN_RAG_CONFIDENCE_THRESHOLD / CRAG_LOWER_THRESHOLD yang direkomendasikan untuk .env.
"""
import argparse
import asyncio
import json
import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from langchain_core.documents import Document  # noqa: E402
from qdrant_client import AsyncQdrantClient  # noqa: E402
from qdrant_client.models import Distance, Modifier, SparseVectorParams, VectorParams  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.schemas.rag import IngestRequest  # noqa: E402
from app.services.document_parser import DocumentParserService  # noqa: E402
from app.services.rag import collection_manager  # noqa: E402
from app.services.rag.confidence_gate import is_broad_query  # noqa: E402
from app.services.rag.gate_calibration import Record, grid_search, recommend  # noqa: E402
from app.services.rag.orchestrator import RAGService  # noqa: E402
from app.services.rag.retrieval_enhancer import enhance_candidate_pool  # noqa: E402

SUFFIXES = {".pdf", ".docx", ".md", ".txt", ".pptx", ".xlsx", ".csv"}


async def collect(rag: RAGService, q: str, top_k: int):
    vec = rag.embeddings.embed_query(q)
    broad = is_broad_query(q)
    cands, dense = await rag.retriever.retrieve_candidates(query_vector=vec, effective_query=q, is_broad=broad, candidate_k=20)
    cands, dense, _ = await enhance_candidate_pool(
        service=rag, candidate_docs=cands, dense_points=dense, effective_query=q, candidate_k=20, use_hyde=False
    )
    return await rag.score_fusion.rerank_and_fuse(
        candidate_docs=cands, dense_points=dense, effective_query=q, is_broad=broad, top_k=max(top_k, 8)
    )


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("docs")
    ap.add_argument("questions")
    ap.add_argument("--top-k", type=int, default=3)
    ap.add_argument("--max-wrong", type=float, default=None,
                    help="batas laju jawaban salah dari yang dilepas gerbang (mis. 0.05); rekomendasi dipilih di dalam batas ini")
    ap.add_argument("--show-failures", action="store_true", help="cetak pertanyaan yang gagal pada ambang sekarang")
    args = ap.parse_args()

    collection_manager.DEFAULT_CORPUS = [Document(page_content="Penampung kosong.", metadata={"source": "_placeholder"})]
    name = f"{settings.QDRANT_COLLECTION}_calib_{uuid.uuid4().hex[:8]}"
    client = AsyncQdrantClient(url=settings.QDRANT_URL)
    rag = None
    try:
        await client.create_collection(
            collection_name=name,
            vectors_config=VectorParams(size=settings.EMBEDDING_DIMENSION, distance=Distance.COSINE),
            sparse_vectors_config=(
                {settings.SPARSE_VECTOR_NAME: SparseVectorParams(modifier=Modifier.IDF)} if settings.HYBRID_SPARSE_ENABLED else None
            ),
        )
        rag = RAGService(collection_name=name)
        for f in sorted(p for p in Path(args.docs).iterdir() if p.suffix.lower() in SUFFIXES):
            items, _ = DocumentParserService.parse_bytes(f.read_bytes(), f.name)
            await rag.ingest_documents(IngestRequest(documents=items))
            print(f"ingest: {f.name}")

        cases = json.loads(Path(args.questions).read_text(encoding="utf-8"))
        records = []
        for c in cases:
            ranked = await collect(rag, c["q"], args.top_k)
            kind = c.get("kind") or ("far_ood" if c.get("ood") else "answerable")
            records.append(Record(c["q"], bool(c.get("ood")) or kind != "answerable", tuple(c.get("any", [])), ranked, kind=kind))
        rows = grid_search(records, args.top_k)
        rec = recommend(rows, (settings.MIN_RAG_CONFIDENCE_THRESHOLD, settings.resolved_crag_lower_threshold), max_wrong=args.max_wrong)
    finally:
        if rag is not None:
            for col in (name, rag.cache_service.collection_name):
                try:
                    await client.delete_collection(col)
                except Exception:
                    pass
        await client.close()

    n_ans = sum(1 for r in records if not r.ood)
    print(f"\nreranker={settings.RERANKER_BACKEND}  top_k={args.top_k}  pertanyaan: {n_ans} jawab, {len(records) - n_ans} luar-domain")
    cur = rec["current"]
    if cur:
        print(f"ambang sekarang  (atas={cur['upper']:.2f}, bawah={cur['lower']:.2f}): hit={cur['hit']:.2f} abstain={cur['abstain']:.2f} "
              f"salah-dari-dilepas={cur['wrong']:.2f} ({cur['answered']} dilepas)")
    if args.show_failures:
        from app.services.rag.gate_calibration import decide, outcome
        up, low = settings.MIN_RAG_CONFIDENCE_THRESHOLD, settings.resolved_crag_lower_threshold
        for r in records:
            if not outcome(r, up, low, args.top_k):
                top = [(x["meta"].get("source"), x["meta"].get("page")) for x in r.ranked[:3]]
                print(f"GAGAL [{'ood' if r.ood else 'jawab'}] {r.question} -> yakin={decide(r, up, low)[0]} top={top}")
    print("\n5 terbaik:")
    for r in rec["top5"]:
        print(f"  atas={r['upper']:.2f} bawah={r['lower']:.2f}  hit={r['hit']:.2f} abstain={r['abstain']:.2f} seimbang={r['balanced']:.2f} salah={r['wrong']:.2f}")
    b = rec["best"]
    if b is None:
        print(f"\nTidak ada konfigurasi dengan jawaban salah <= {args.max_wrong}. Jangan memaksa ambang: perbaiki retrieval atau perbesar set.")
        return 1
    print(f"\n{rec['plateau_size']} konfigurasi setara terbaik; rekomendasi = pusat dataran itu.")
    print(f"Rekomendasi untuk .env:\n  MIN_RAG_CONFIDENCE_THRESHOLD={b['upper']:.2f}\n  CRAG_LOWER_THRESHOLD={b['lower']:.2f}")
    if len(records) < 25:
        print("\nPERINGATAN: set evaluasi kecil (<25); ambang rentan overfit. Tambah pertanyaan sebelum dipakai.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
