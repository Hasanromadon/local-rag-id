"""Agen multi-turn: konteks giliran 1 harus sampai ke model pada giliran 2, dan loop alat harus mencatat panggilan alat.

Memakai model palsu sehingga hasilnya deterministik. Tes yang memanggil model sungguhan (test_agent_multi_turn_coreference)
hanya memeriksa kelangsungan sesi, karena apakah model 4B memilih memanggil alat atau menjawab langsung berbeda dari satu
eksekusi ke eksekusi lain."""
import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.schemas.ai import AgentRequest
from app.services import agent_service
from app.services.agent_service import AgentService
from app.services.memory_service import InMemorySessionStore, SessionMemoryService


class FakeLLM:
    """Pengganti model chat: menjawab sesuai skrip dan mencatat pesan yang diterimanya pada tiap panggilan."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.seen = []

    def bind_tools(self, tools):
        return self

    async def ainvoke(self, messages):
        self.seen.append(list(messages))
        return self.replies.pop(0)


@pytest.fixture
def agent(monkeypatch):
    holder = {}

    def factory(replies):
        fake = FakeLLM(replies)
        monkeypatch.setattr(agent_service, "get_chat_model", lambda **kw: fake)
        holder["fake"] = fake
        return AgentService(memory_service=SessionMemoryService(store=InMemorySessionStore())), fake

    return factory


@pytest.mark.asyncio
async def test_turn_two_receives_the_question_and_answer_of_turn_one(agent):
    svc, fake = agent([
        AIMessage(content="Stok LAPTOP-M5 tersisa 14 unit."),
        AIMessage(content="Total biaya satu unit laptop itu sudah termasuk PPN 11%."),
    ])
    first, _ = await svc.run_agent(AgentRequest(question="Berapa sisa stok LAPTOP-M5 di gudang?"))
    second, _ = await svc.run_agent(AgentRequest(
        question="Jika saya beli 1 unit laptop itu dengan PPN 11%, berapa total biayanya?", session_id=first.session_id,
    ))

    assert second.session_id == first.session_id
    turn_two = fake.seen[1]
    assert isinstance(turn_two[0], SystemMessage)
    texts = [m.content for m in turn_two]
    assert "Berapa sisa stok LAPTOP-M5 di gudang?" in texts            # pertanyaan giliran 1 ada di riwayat
    assert "Stok LAPTOP-M5 tersisa 14 unit." in texts                  # jawaban giliran 1 ada di riwayat
    assert isinstance(turn_two[-1], HumanMessage) and "laptop itu" in turn_two[-1].content  # pertanyaan baru terakhir
    assert texts.index("Stok LAPTOP-M5 tersisa 14 unit.") < len(texts) - 1


@pytest.mark.asyncio
async def test_a_new_session_does_not_see_another_sessions_history(agent):
    svc, fake = agent([AIMessage(content="Jawaban A."), AIMessage(content="Jawaban B.")])
    await svc.run_agent(AgentRequest(question="Pertanyaan rahasia sesi pertama"))
    await svc.run_agent(AgentRequest(question="Pertanyaan sesi kedua yang berbeda"))
    assert "Pertanyaan rahasia sesi pertama" not in [m.content for m in fake.seen[1]]


@pytest.mark.asyncio
async def test_tool_call_is_executed_logged_and_fed_back_to_the_model(agent):
    call = AIMessage(content="", tool_calls=[{"name": "check_inventory_stock", "args": {"product_sku": "LAPTOP-M5"}, "id": "t1"}])
    svc, fake = agent([call, AIMessage(content="Stok LAPTOP-M5 tersisa 14 unit.")])
    data, _ = await svc.run_agent(AgentRequest(question="Berapa sisa stok LAPTOP-M5 di gudang?"))

    assert [t.tool_name for t in data.tools_used] == ["check_inventory_stock"]
    assert "14" in data.tools_used[0].output
    assert data.iterations == 2 and "14 unit" in data.final_reply
    assert any(type(m).__name__ == "ToolMessage" for m in fake.seen[1])  # hasil alat diteruskan ke panggilan kedua
