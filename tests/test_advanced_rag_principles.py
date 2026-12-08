"""Dedicated Test Suite for Advanced RAG Principles:
1. Lost-in-the-Middle Context Reordering (Stanford / Liu et al.)
2. Sub-Question Decomposition for Comparative Queries
3. Small-to-Big Parent-Child Document Hierarchy and Expansion
4. HyDE (Hypothetical Document Embeddings) Candidate Expansion
"""

import pytest
from unittest.mock import AsyncMock, MagicMock
from langchain_core.documents import Document

from app.services.rag.prompt_builder import reorder_context, RAGPromptBuilder
from app.services.rag.pipeline_state import detect_sub_queries
from app.services.rag.retrieval_enhancer import enhance_candidate_pool
from app.schemas.rag import IngestRequest, DocumentItem
from app.services.rag.ingestion_engine import DocumentIngestionEngine


def test_lost_in_the_middle_reordering():
    """Memverifikasi bahwa dokumen teratas dialokasikan di awal dan akhir blok konteks."""
    docs = [
        {"text": "Rank 1 doc", "score": 0.95, "meta": {"source": "doc1"}},
        {"text": "Rank 2 doc", "score": 0.88, "meta": {"source": "doc2"}},
        {"text": "Rank 3 doc", "score": 0.75, "meta": {"source": "doc3"}},
        {"text": "Rank 4 doc", "score": 0.62, "meta": {"source": "doc4"}},
        {"text": "Rank 5 doc", "score": 0.50, "meta": {"source": "doc5"}},
    ]

    reordered = reorder_context(docs)
    assert len(reordered) == 5

    # Pattern reordering U-shape: [r1, r3, r5, r4, r2]
    expected_order = ["Rank 1 doc", "Rank 3 doc", "Rank 5 doc", "Rank 4 doc", "Rank 2 doc"]
    actual_order = [d["text"] for d in reordered]
    assert actual_order == expected_order

    # Verifikasi penempatan dalam prompt string
    context_str = RAGPromptBuilder.build_context_string(docs)
    assert "Rank 1 doc" in context_str
    assert "Rank 2 doc" in context_str
    # Pastikan Rank 1 muncul sebelum Rank 5, dan Rank 2 muncul setelah Rank 4
    idx_r1 = context_str.index("Rank 1 doc")
    idx_r5 = context_str.index("Rank 5 doc")
    idx_r2 = context_str.index("Rank 2 doc")
    assert idx_r1 < idx_r5 < idx_r2


def test_sub_question_decomposition_comparative():
    """Memverifikasi dekomposisi kueri komparatif menjadi sub-kueri mandiri."""
    query = "Bandingkan jatah cuti tahunan dengan plafon klaim kacamata?"
    sub_queries = detect_sub_queries(query)

    assert len(sub_queries) == 2
    assert "jatah cuti tahunan" in sub_queries[0].lower()
    assert "plafon klaim kacamata" in sub_queries[1].lower()

    # Kueri tunggal non-komparatif tidak boleh dipecah sembarangan
    single_q = "Berapa jatah cuti tahunan karyawan baru?"
    assert detect_sub_queries(single_q) == [single_q]


@pytest.mark.asyncio
async def test_parent_child_metadata_and_context_expansion():
    """Memverifikasi pencatatan parent_doc_id dan ekspansi konteks Small-to-Big."""
    guardrail_mock = MagicMock()
    guardrail_mock.detect_prompt_injection.return_value = (False, "")
    taxonomy_mock = MagicMock()

    engine = DocumentIngestionEngine(
        guardrail_service=guardrail_mock,
        taxonomy_service=taxonomy_mock
    )

    parent_text = (
        "BAB I KETENTUAN UMUM\n"
        "Pasal 1: Perusahaan memberikan tunjangan kesehatan rawat inap dan rawat jalan.\n"
        "Pasal 2: Plafon kacamata ditetapkan maksimal Rp 1.500.000 per periode tahun kalender.\n"
        "Pasal 3: Klaim wajib menyertakan resep dokter spesialis mata dan kwitansi resmi apotek."
    )

    req = IngestRequest(
        documents=[
            DocumentItem(
                content=parent_text,
                metadata={"source": "Kebijakan_Kesehatan.pdf", "bab": "Ketentuan Umum"}
            )
        ]
    )

    chunks, rejected, warnings, sources = await engine.process_and_enrich_chunks_async(req)
    body_chunks = [c for c in chunks if not c.metadata.get("is_document_summary")]
    assert len(body_chunks) >= 1
    chunk = body_chunks[0]

    # Verifikasi metadata silsilah parent-child
    assert "parent_doc_id" in chunk.metadata
    assert chunk.metadata["total_splits"] == len(body_chunks)

    # Verifikasi Small-to-Big Context Expansion pada prompt builder
    ranked_chunks = [{
        "text": "Plafon kacamata Rp 1.500.000 per tahun.",
        "score": 0.9,
        "meta": {
            "source": "Kebijakan_Kesehatan.pdf",
            "parent_content": parent_text,
        }
    }]
    prompt_context = RAGPromptBuilder.build_context_string(ranked_chunks)
    # Teks kecil harus digantikan/diekspansi oleh parent_content lengkap
    assert "BAB I KETENTUAN UMUM" in prompt_context
    assert "Pasal 3: Klaim wajib menyertakan resep dokter" in prompt_context


@pytest.mark.asyncio
async def test_retrieval_enhancer_subquery_and_hyde():
    """Memverifikasi wiring riil enhance_candidate_pool untuk sub-query dan HyDE."""
    service = MagicMock()
    service.embeddings = MagicMock()
    service.embeddings.embed_query = MagicMock(return_value=[0.1, 0.2, 0.3])
    service.embeddings.embed_documents = MagicMock(side_effect=lambda texts: [[0.1, 0.2, 0.3] for _ in texts])

    # Mock retriever
    mock_retriever = AsyncMock()
    mock_retriever.retrieve_candidates.side_effect = [
        ([Document(page_content="Ketentuan cuti 12 hari", metadata={})], []),
        ([Document(page_content="Plafon kacamata 1.5 juta", metadata={})], []),
    ]
    service.retriever = mock_retriever

    # Mock query_rewriter for HyDE
    mock_rewriter = AsyncMock()
    mock_rewriter.generate_hypothetical_document.return_value = (
        "Berdasarkan pedoman resmi perusahaan, fasilitas kacamata diberikan maksimal 1.5 juta rupiah."
    )
    service.query_rewriter = mock_rewriter

    initial_docs = [Document(page_content="Initial document context", metadata={})]
    initial_points = []

    # Uji 1: Sub-Query Expansion
    docs_out, _, _ = await enhance_candidate_pool(
        service=service,
        candidate_docs=initial_docs,
        dense_points=initial_points,
        effective_query="Bandingkan jatah cuti tahunan dengan plafon kacamata?",
        candidate_k=5,
        use_hyde=False,
    )
    doc_texts = [d.page_content for d in docs_out]
    assert "Initial document context" in doc_texts
    assert "Ketentuan cuti 12 hari" in doc_texts
    assert "Plafon kacamata 1.5 juta" in doc_texts

    # Uji 2: HyDE Expansion
    mock_retriever.retrieve_candidates.side_effect = [
        ([Document(page_content="HyDE retrieved chunk: Klaim optik", metadata={})], []),
    ]
    docs_hyde, _, hypo = await enhance_candidate_pool(
        service=service,
        candidate_docs=[Document(page_content="Base doc", metadata={})],
        dense_points=[],
        effective_query="Bagaimana klaim kacamata?",
        candidate_k=5,
        use_hyde=True,
    )
    hyde_texts = [d.page_content for d in docs_hyde]
    assert "Base doc" in hyde_texts
    assert "HyDE retrieved chunk: Klaim optik" in hyde_texts
    assert hypo is not None
    mock_rewriter.generate_hypothetical_document.assert_awaited()


@pytest.mark.asyncio
async def test_live_hyde_generation_real_model():
    """Memverifikasi eksekusi riil HyDE pemanggilan model LLM menghasilkan draf naskah hipotetis."""
    from app.services.query_rewriter import ContextualQueryRewriter
    rewriter = ContextualQueryRewriter()

    # Model sungguhan kadang gagal pada panggilan pertama (memuat model, atau jawaban kosong): beri sampai 3 kesempatan.
    hypo_passage = None
    for _ in range(3):
        hypo_passage = await rewriter.generate_hypothetical_document("Berapa batas klaim kacamata perusahaan?")
        if hypo_passage and len(hypo_passage) > 20:
            break
    assert hypo_passage is not None
    assert len(hypo_passage) > 20
    assert any(w in hypo_passage.lower() for w in ["kacamata", "klaim", "biaya", "karyawan", "perusahaan", "maksimal"])

