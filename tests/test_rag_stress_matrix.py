import pytest
from httpx import AsyncClient, ASGITransport
from app.main import app
from app.services.rag_service import RAGService
from app.services.document_parser import DocumentParserService
from app.schemas.rag import DocumentItem, IngestRequest

# DIMENSI 1: DOCUMENT INGESTION CHAOS TESTING

def test_sparse_pages_and_number_only_dividers_filtered_safely():
    """Memastikan halaman divider yang hanya berisi nomor halaman (misal '185') 
    dilewati secara aman tanpa memicu crash ValidationError Pydantic min_length=5."""
    # Simulasi multi-halaman: halaman 1 valid, halaman 2 hanya nomor '185', halaman 3 spasi, halaman 4 valid
    raw_markdown = (
        "Bab I: Ketentuan Umum Perpajakan di Indonesia.\n"
        "---\n"
        "185\n"
        "---\n"
        "   \n"
        "---\n"
        "Bab II: Tarif Pajak Penghasilan dan Tata Cara Pembayaran."
    )
    docs, safe_name = DocumentParserService.parse_bytes(raw_markdown.encode("utf-8"), "aturan_chaos.md")
    assert len(docs) >= 1
    # Seluruh dokumen yang lolos harus memiliki panjang >= 5 karakter
    for doc in docs:
        assert len(doc.content.strip()) >= 5

# DIMENSI 2: INDONESIAN MORPHOLOGY & INTENT CLASSIFIER MATRIX

@pytest.mark.parametrize("query,expected_broad", [
    # Variasi morfologi kata 'rangkum' (aglutinasi bahasa Indonesia)
    ("rangkum isi peraturan ini", True),
    ("berikan rangkuman lengkap terkait SDSN", True),
    ("tolong rangkumkan pedoman kantor", True),
    ("merangkum seluruh isi undang-undang", True),
    # Variasi kata 'ringkas'
    ("ringkasan isi kebijakan kerja", True),
    ("ringkas aturan berikut secara singkat", True),
    # Variasi frasa makro / eksplorasi
    ("apa itu SDSN?", True),
    ("apakah itu dokumen perpajakan?", True),
    ("dokumen ini membahas apa sebenarnya?", True),
    ("terkait apa naskah ini dibuat?", True),
    ("aturan apa saja yang tersedia di kantor?", True),
    ("isi dari pedoman operasional", True),
    ("penjelasan lengkap mengenai SOP perusahaan", True),
    # Kueri mikro / spesifik (Harus False agar tidak over-trigger broad router)
    ("Berapa hari jatah cuti tahunan karyawan tetap?", False),
    ("Berapa batas maksimal plafon klaim kacamata per tahun?", False),
    ("Apakah kuitansi harus asli atau boleh fotokopi?", False),
    ("Berapa jam kerja kantor dalam seminggu?", False),
])
def test_indonesian_broad_intent_morphological_classifier(query: str, expected_broad: bool):
    """Memastikan classifier broad-query memahami variasi afiksasi/imbuhan 
    bahasa Indonesia tanpa tertipu oleh word boundary eksak."""
    is_broad = RAGService._is_broad_query(query)
    assert is_broad == expected_broad, f"Kueri '{query}' diharapkan is_broad={expected_broad}, tetapi didapat {is_broad}"

# DIMENSI 3: NEGATIVE OUT-OF-DOMAIN TRAPS (ZERO-LLM COST ENFORCEMENT)

@pytest.mark.parametrize("trap_query", [
    "Bagaimana resep dan takaran bumbu memasak opor ayam kampung gurih?",
    "Cara meracik bumbu rendang daging padang asli yang empuk dan hitam",
    "Rekomendasi build item hero Dota 2 Invoker untuk mid lane",
    "Siapa aktor pemeran utama film Spider-Man No Way Home?",
])
@pytest.mark.asyncio
async def test_negative_out_of_domain_traps_zero_token_cost(trap_query: str):
    """Memastikan pertanyaan di luar topik SOP/perpajakan ditolak tegas oleh Confidence Gate
    dengan zero LLM cost (llm_ms = 0) dan tidak tertipu oleh false positive cross-encoder."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.post(
            "/api/v1/rag/query",
            json={"question": trap_query}
        )
        assert res.status_code == 200
        data = res.json()
        assert data["success"] is True
        # Harus mengembalikan pesan penolakan resmi
        assert "Informasi tidak ditemukan dalam dokumen resmi perusahaan" in data["data"]["answer"]
        # LLM token tidak boleh terbuang (llm_ms == 0.0)
        assert data["latency"]["llm_ms"] == 0.0

# DIMENSI 4: MACRO IDENTITY RETRIEVAL & CONTEXT EXPANSION

async def _corpus_contains(term: str) -> bool:
    """True bila ada chunk di koleksi live yang memuat `term` (pembacaan saja, tidak mengubah data)."""
    from qdrant_client import AsyncQdrantClient
    from app.core.config import settings
    client = AsyncQdrantClient(url=settings.QDRANT_URL)
    try:
        offset = None
        while True:
            points, offset = await client.scroll(settings.QDRANT_COLLECTION, limit=256, offset=offset, with_payload=True)
            if any(term in (p.payload or {}).get("page_content", "") for p in points):
                return True
            if offset is None:
                return False
    finally:
        await client.close()


SDSN_PAGES = [
    "SDSN_2023.pdf. Susunan Dalam Satu Naskah (SDSN) Undang-Undang tentang Ketentuan Umum dan Tata Cara Perpajakan, "
    "Pajak Penghasilan, Pajak Pertambahan Nilai, dan Bea Meterai. Naskah ini menggabungkan seluruh perubahan menjadi satu teks.",
    "Pasal 1. Dalam Undang-Undang ini yang dimaksud dengan Wajib Pajak adalah orang pribadi atau badan yang menurut ketentuan "
    "peraturan perundang-undangan perpajakan ditentukan untuk melakukan kewajiban perpajakan.",
    "Pasal 3. Tarif Bea Meterai ditetapkan tunggal sebesar Rp10.000,00 untuk setiap dokumen yang terutang Bea Meterai, "
    "dan dikenakan satu kali atas dokumen yang sama.",
    "Pasal 7. Tarif Pajak Pertambahan Nilai yang berlaku sebesar 11 persen dari dasar pengenaan pajak, "
    "dan pengusaha kena pajak wajib memungut dan menyetorkannya.",
]


@pytest.mark.asyncio
async def test_macro_document_query_surfaces_the_document_identity(temp_rag_service):
    """Kueri makro "Apakah itu SDSN?" harus memunculkan identitas naskah (nama lengkapnya), bukan hanya satu pasal seperti
    bea meterai tunggal (chunk myopia). Hermetis: korpus kecil di koleksi sementara, dan yang diperiksa adalah sumber hasil
    retrieval, bukan kata-kata jawaban LLM yang berbeda dari satu eksekusi ke eksekusi lain."""
    from app.schemas.rag import RAGQueryRequest

    rag = temp_rag_service
    items = [
        DocumentItem(content=text, metadata={"source": "SDSN_2023.pdf", "page": i + 1, "total_pages": len(SDSN_PAGES)})
        for i, text in enumerate(SDSN_PAGES)
    ]
    await rag.ingest_documents(IngestRequest(documents=items))

    resp, _ = await rag.query_rag(RAGQueryRequest(question="Apakah itu SDSN?", top_k=3))

    assert resp.sources, "retrieval tidak boleh kosong untuk dokumen yang baru saja di-ingest"
    sources_text = " ".join(src.content for src in resp.sources)
    assert "Susunan Dalam Satu Naskah" in sources_text
    assert {src.metadata.get("source") for src in resp.sources} == {"SDSN_2023.pdf"}
