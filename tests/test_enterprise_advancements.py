import pytest
from app.services.memory_service import SessionMemoryService
from app.schemas.rag import IngestRequest, DocumentItem
from app.services.rag_service import RAGService
from httpx import AsyncClient, ASGITransport
from app.main import app

def test_session_memory_sliding_window():
    memory = SessionMemoryService(max_history_turns=2)  # max 4 messages
    session_id = memory.get_or_create_session("test-session-123")
    assert session_id == "test-session-123"

    # Add 3 turns (6 messages)
    memory.add_interaction(session_id, "Halo 1", "Jawab 1")
    memory.add_interaction(session_id, "Halo 2", "Jawab 2")
    memory.add_interaction(session_id, "Halo 3", "Jawab 3")

    history = memory.get_history_messages(session_id)
    # Should only keep the last 4 messages (Halo 2, Jawab 2, Halo 3, Jawab 3)
    assert len(history) == 4
    assert history[0].content == "Halo 2"
    assert history[-1].content == "Jawab 3"

@pytest.mark.asyncio
async def test_agent_multi_turn_coreference():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Turn 1: Cek stok
        res1 = await client.post(
            "/api/v1/ai/agent",
            json={"question": "Berapa sisa stok LAPTOP-M5 di gudang?"}
        )
        assert res1.status_code == 200
        data1 = res1.json()["data"]
        session_id = data1["session_id"]
        assert session_id is not None
        assert "14 unit" in data1["final_reply"]

        # Turn 2: Follow-up question referring to "itu" (laptop tersebut)
        res2 = await client.post(
            "/api/v1/ai/agent",
            json={
                "question": "Jika saya beli 1 unit laptop itu dengan PPN 11%, berapa total biayanya?",
                "session_id": session_id
            }
        )
        assert res2.status_code == 200
        data2 = res2.json()["data"]
        assert data2["session_id"] == session_id
        # Smoke dengan model sungguhan: sesi berlanjut dan ada jawaban. Apakah model 4B memanggil alat atau menjawab langsung
        # berbeda dari satu eksekusi ke eksekusi lain, jadi jalur alat dan konteks riwayat diuji deterministik di
        # tests/test_agent_memory_context.py (model palsu).
        assert data2["final_reply"].strip()

@pytest.mark.asyncio
async def test_idempotent_ingestion_and_chunking(temp_rag_service):
    rag_service = temp_rag_service
    
    # Ingest teks panjang yang akan di-chunk oleh RecursiveCharacterTextSplitter
    long_content = (
        "Kebijakan Bonus Karyawan: Perusahaan memberikan bonus kinerja tahunan sebesar 2x gaji pokok. "
        * 15
    )
    req = IngestRequest(documents=[DocumentItem(content=long_content, metadata={"source": "bonus.pdf"})])
    
    # Ingestion 1
    res1 = await rag_service.ingest_documents(req)
    assert res1.total_ingested >= 2  # Terbukti dipecah menjadi beberapa chunk

    # Ingestion 2 dengan data yang persis sama (Idempotency test)
    res2 = await rag_service.ingest_documents(req)
    assert res2.total_ingested == res1.total_ingested
