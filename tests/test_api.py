"""Sessions, rate limiting, input checks and model settings."""
import pytest
import harness as h
import api_routes
import core
import session_store
from langchain_core.embeddings import DeterministicFakeEmbedding
from langchain_core.language_models import FakeListChatModel

CO = "harbor-app"


# ── sessions ──
def test_visitors_do_not_share_a_session(client):
    h.say(client, CO, "I want to purchase Pro", session="a")
    assert h.say(client, CO, "hello there", session="b").get_json()["response"] == h.AI_REPLY


def test_missing_session_ids_do_not_share_a_session(client):
    for text in ("I want to purchase Pro", "hello there"):
        r = client.post("/api/chat", json={"company": CO, "query": text}).get_json()
    assert r["response"] == h.AI_REPLY


def test_same_session_id_on_two_clients_is_separate(client):
    h.say(client, CO, "I want to purchase Pro")
    assert h.say(client, "sunrise-media", "hello there").get_json()["response"] == h.AI_REPLY


def test_reset_forgets_everything(client):
    h.say(client, CO, "I want to purchase Pro")
    client.post("/api/reset", json={"company": CO, "session_id": "s1"})
    assert session_store.sessions_collection.count_documents({}) == 0
    assert h.say(client, CO, "hello there").get_json()["response"] == h.AI_REPLY


def test_session_survives_database_outage_in_one_process(client, monkeypatch):
    class Down:
        def __getattr__(self, _):
            def fail(*a, **k):
                raise RuntimeError("down")
            return fail
    monkeypatch.setattr(session_store, "sessions_collection", Down())
    h.say(client, CO, "I want to purchase Pro")
    assert "full name" in h.say(client, CO, "Dentist").get_json()["response"]


def test_sessions_expire(client):
    session_store._index_ready = False
    h.say(client, CO, "hello")
    ttl = [i.get("expireAfterSeconds") for i in session_store.sessions_collection.index_information().values()]
    assert 86400 in ttl


def _with_training(monkeypatch, answers):
    monkeypatch.setattr(api_routes, "answer_query", h._real_answer_query)
    monkeypatch.setattr(api_routes, "OpenAIEmbeddings", lambda: DeterministicFakeEmbedding(size=16))
    core.db["custom_training"].delete_many({})
    core.db["custom_training"].insert_many([{"client_slug": CO, "question": "q", "answer": a} for a in answers])


def test_ai_memory_survives_restart_and_is_capped(client, monkeypatch):
    _with_training(monkeypatch, ["We open at 9."])
    monkeypatch.setattr(api_routes, "llm", FakeListChatModel(responses=["fine"]))
    for i in range(session_store.MAX_HISTORY + 3):
        assert h.say(client, CO, f"hello number {i}").get_json()["response"] == "fine"
        h.restart()
    history = session_store.load(CO, "s1")["history"]
    assert len(history) == session_store.MAX_HISTORY
    assert history[-1] == {"user": f"hello number {session_store.MAX_HISTORY + 2}", "bot": "fine"}


def test_training_edits_reach_the_bot_without_a_restart(client, monkeypatch):
    monkeypatch.setattr(api_routes, "llm", FakeListChatModel(responses=["fine"]))
    _with_training(monkeypatch, ["old answer"])
    h.say(client, CO, "hello there")
    _with_training(monkeypatch, ["new answer"])
    h.say(client, CO, "hello again")
    _, store = core._vectorstore_cache[f"{CO}_priority_vs"]
    assert [d.page_content for d in store.docstore._dict.values()] == ["new answer"]


def test_lead_flow_works_while_embeddings_are_down(client, monkeypatch):
    core.db["custom_training"].insert_one({"client_slug": CO, "question": "q", "answer": "a"})
    assert "Pro" in h.say(client, CO, "I want to purchase Pro").get_json()["response"]


# ── rate limit ──
def test_chat_rate_limit_is_per_visitor(client):
    codes = [h.say(client, CO, "hello", ip="198.51.100.1").status_code for _ in range(22)]
    assert codes == [200] * 20 + [429] * 2
    blocked = h.say(client, CO, "hello", ip="198.51.100.1")
    assert "wait a minute" in blocked.get_json()["response"]
    assert h.say(client, CO, "hello", ip="198.51.100.2").status_code == 200


def test_rate_limited_reply_is_readable_by_the_widget(client):
    for _ in range(21):
        r = client.post("/api/chat", json={"company": CO, "query": "hi"},
                        headers={"X-Real-IP": "198.51.100.3", "Origin": "https://www.leadspilotai.com"})
    assert r.status_code == 429
    assert r.headers["Access-Control-Allow-Origin"] == "https://www.leadspilotai.com"


# ── input checks ──
@pytest.mark.parametrize("body", [
    {}, [], "text", {"company": CO}, {"company": CO, "query": 5}, {"company": "../secrets", "query": "hi"},
    {"company": {"$ne": None}, "query": "hi"}, {"company": CO, "query": "x" * 2001}])
def test_bad_chat_requests(client, body):
    assert client.post("/api/chat", json=body).status_code == 400


def test_session_id_cannot_be_a_database_query(client):
    h.say(client, CO, "private message", session="victim")
    client.post("/api/chat", json={"company": CO, "query": "hi", "session_id": {"$ne": None}})
    doc = core.conversations_collection.find_one({"session_id": "victim"})
    assert [m["user"] for m in doc["messages"]] == ["private message"]


# ── model settings ──
@pytest.mark.parametrize("model,sent,not_sent", [
    ("gpt-6-luna", {"reasoning_effort": "none", "temperature": 0.3}, []),
    ("gpt-4o-mini", {"temperature": 0.3}, ["reasoning_effort"])])
def test_model_settings(model, sent, not_sent):
    llm = core.ChatOpenAI(model=model, **core.chat_model_options(model))
    payload = llm._get_request_payload("hi")
    assert payload["model"] == model
    assert {k: payload.get(k) for k in sent} == sent
    assert not [k for k in not_sent if k in payload]


def test_default_model_is_not_one_being_switched_off():
    assert core.CHAT_MODEL == "gpt-6-luna"
