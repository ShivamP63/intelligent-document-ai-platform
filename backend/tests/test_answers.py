"""Question answering with citations.

Retrieval, embeddings and the database are real (PostgreSQL with pgvector, the local BGE model). The
answer model is a scripted test double, because tests must not call Groq: it reads the passages the
app actually sent and answers from them, so citation checking and fallbacks are exercised end to end.
The real model is scored separately on real documents in backend/evaluation/answers.
"""
import json
import re
import httpx
import pytest
from sqlalchemy import text
from app.answers.groq import URL, GroqAnswerModel
from app.answers.prompt import Passage, cited_numbers, is_not_found, normalise, remove_invalid_citations
from app.answers.extractive import sentences
from app.answers.provider import Generation, GenerationFailed, RateLimited
from app.answers.service import cooldown
from app.api.questions import get_answer_model, get_daily_limit
from app.main import app
from test_search import AIR, FISH, upload


class ScriptedModel:
    """Test double for the answer model: answers with a function of the prompt it receives."""
    provider, model = "scripted", "scripted-test-double"

    def __init__(self, reply):
        self.reply = reply
        self.prompts: list[str] = []

    def generate(self, system: str, user: str) -> Generation:
        self.prompts.append(user)
        reply = self.reply(user)
        if isinstance(reply, Exception):
            raise reply
        return Generation(reply, self.model, 120, 30)


def passage_number(prompt: str, phrase: str) -> int:
    """The number the app gave the passage containing phrase."""
    for block in prompt.split("\n\n"):
        match = re.match(r"\[(\d+)\] ", block)
        if match and phrase in block:
            return int(match.group(1))
    raise AssertionError(f"no passage containing {phrase!r} was sent")


@pytest.fixture(autouse=True)
def reset_cooldown():
    cooldown.reset()
    yield
    cooldown.reset()


def use(model, daily_limit=20):
    app.dependency_overrides[get_answer_model] = lambda: model
    app.dependency_overrides[get_daily_limit] = lambda: daily_limit


def ask(client, headers, question, **extra):
    return client.post("/api/questions", headers=headers, json={"question": question, **extra})


@pytest.fixture
def library(pg_client, pg_register):
    _, alice = pg_register()
    air = upload(pg_client, alice, "air.pdf", AIR)
    fish = upload(pg_client, alice, "fish.pdf", FISH)
    return alice, air, fish


# ---- with a model ------------------------------------------------------------------------------

def test_an_answer_cites_the_page_it_came_from(pg_client, library):
    alice, air, _ = library
    model = ScriptedModel(lambda p: f"Comments are due by March 3 [{passage_number(p, 'March 3')}].")
    use(model)
    body = ask(pg_client, alice, "When is the deadline for public feedback?").json()
    assert body["status"] == "answered"
    assert body["provider"] == "scripted" and body["fallback_reason"] is None
    assert body["answer"].startswith("Comments are due by March 3 [")
    [citation] = body["citations"]
    assert (citation["document_id"], citation["filename"], citation["page_number"]) == (air, "air.pdf", 2)
    assert "Comments are due by March 3" in citation["text"]
    assert f"[{citation['number']}]" in body["answer"]
    # What the model saw: numbered passages with file and page, then the question.
    assert "air.pdf, page 2:" in model.prompts[0] and model.prompts[0].endswith("Question: When is the deadline for public feedback?")


def test_citations_to_passages_that_were_not_sent_are_removed(pg_client, library):
    alice, _, _ = library
    use(ScriptedModel(lambda p: f"Comments are due by March 3 [{passage_number(p, 'March 3')}][9]."))
    body = ask(pg_client, alice, "When are comments due?").json()
    assert body["status"] == "answered"
    assert "[9]" not in body["answer"]
    assert len(body["citations"]) == 1


def test_an_uncited_answer_is_not_shown(pg_client, library):
    alice, _, _ = library
    use(ScriptedModel(lambda p: "Comments are due by March 3, I believe."))
    body = ask(pg_client, alice, "When are comments due?").json()
    assert body["status"] == "quoted" and body["fallback_reason"] == "uncited"
    assert "I believe" not in body["answer"]
    assert body["citations"]


def test_the_model_can_say_the_documents_do_not_answer(pg_client, library):
    alice, _, _ = library
    model = ScriptedModel(lambda p: "NOT_FOUND")
    use(model)
    body = ask(pg_client, alice, "When does red snapper fishing reopen?").json()  # close to a page, but not answered there
    assert model.prompts  # the model was asked and declined
    assert body["status"] == "not_found"
    assert body["answer"] is None and body["citations"] == []


def test_a_question_far_from_every_passage_is_declined_without_calling_the_model(pg_client, library):
    alice, _, _ = library
    model = ScriptedModel(lambda p: "should not be called")
    use(model)
    body = ask(pg_client, alice, "How many moons does Jupiter have?").json()
    assert body["status"] == "not_found"
    assert model.prompts == []


def test_only_the_users_own_documents_are_sent_to_the_model(pg_client, pg_register, library):
    alice, air, _ = library
    _, bob = pg_register()
    model = ScriptedModel(lambda p: "NOT_FOUND")
    use(model)
    body = ask(pg_client, bob, "When are comments due?").json()
    assert body["status"] == "not_found"
    assert model.prompts == []  # Bob has no passages, so nothing was sent
    assert ask(pg_client, bob, "When are comments due?", document_id=air).status_code == 404
    assert ask(pg_client, alice, "When are comments due?", document_id="00000000-0000-0000-0000-000000000000").status_code == 404


def test_a_question_can_be_limited_to_one_document(pg_client, library):
    alice, _, fish = library
    model = ScriptedModel(lambda p: "NOT_FOUND")
    use(model)
    ask(pg_client, alice, "When does red snapper fishing reopen?")
    assert "air.pdf" in model.prompts[0]  # unfiltered, every page of this small library is a passage
    ask(pg_client, alice, "When does red snapper fishing reopen?", document_id=fish)
    assert "air.pdf" not in model.prompts[1] and "fish.pdf" in model.prompts[1]


# ---- fallbacks ---------------------------------------------------------------------------------

def test_without_a_model_the_answer_quotes_the_document(pg_client, library):
    alice, air, _ = library
    use(None)
    body = ask(pg_client, alice, "How often must ozone stations report?").json()
    assert body["status"] == "quoted" and body["fallback_reason"] == "not_configured"
    assert body["provider"] is None
    assert "Ozone monitoring stations must report hourly readings." in body["answer"]
    pages = {(c["document_id"], c["page_number"]) for c in body["citations"]}
    assert (air, 2) in pages
    for sentence in re.split(r" \[\d+\] ?", body["answer"]):
        if sentence:
            assert any(sentence in c["text"] for c in body["citations"])  # quoted word for word


def test_when_the_free_quota_is_used_up_the_model_is_rested_and_quotes_are_given(pg_client, library):
    alice, _, _ = library
    model = ScriptedModel(lambda p: RateLimited("limit", retry_after=120))
    use(model)
    first = ask(pg_client, alice, "When are comments due?").json()
    assert first["status"] == "quoted" and first["fallback_reason"] == "rate_limited"
    second = ask(pg_client, alice, "How often must ozone stations report?").json()
    assert second["status"] == "quoted" and second["fallback_reason"] == "rate_limited"
    assert len(model.prompts) == 1  # not called again while the limit lasts


def test_a_failing_model_falls_back_to_quotes(pg_client, library):
    alice, _, _ = library
    use(ScriptedModel(lambda p: GenerationFailed("HTTP 500")))
    body = ask(pg_client, alice, "When are comments due?").json()
    assert body["status"] == "quoted" and body["fallback_reason"] == "model_error"


# ---- limits, validation and what is stored ------------------------------------------------------

def test_the_daily_limit_and_usage_records_hold_no_question_text(pg_client, library):
    alice, _, _ = library
    use(ScriptedModel(lambda p: f"Comments are due by March 3 [{passage_number(p, 'March 3')}]."), daily_limit=2)
    assert ask(pg_client, alice, "When are comments due?").json()["questions_left_today"] == 1
    assert ask(pg_client, alice, "When are comments due?").json()["questions_left_today"] == 0
    refused = ask(pg_client, alice, "When are comments due?")
    assert refused.status_code == 429 and "daily limit" in refused.json()["detail"]
    with pg_client.engine.connect() as db:
        rows = db.execute(text("SELECT * FROM question_usage")).mappings().all()
    assert len(rows) == 2
    assert {r["outcome"] for r in rows} == {"answered"}
    assert rows[0]["prompt_tokens"] == 120 and rows[0]["latency_ms"] >= 0
    assert "comments" not in json.dumps([dict(r) for r in rows], default=str).lower()


def test_questions_are_validated_and_need_sign_in(pg_client, library):
    alice, _, _ = library
    use(None)
    assert ask(pg_client, alice, "hi").status_code == 422
    assert ask(pg_client, alice, "   a   ").status_code == 422
    assert ask(pg_client, alice, "x" * 501).status_code == 422
    assert pg_client.post("/api/questions", json={"question": "When are comments due?"}).status_code == 401


# ---- units -------------------------------------------------------------------------------------

def passages(n):
    return [Passage(i, i, None, "a.pdf", i, f"text {i}", 0.5) for i in range(1, n + 1)]


def test_citations_are_read_in_order_and_checked():
    sent = passages(3)
    assert cited_numbers("A [2]. B [1][2]. C [7].", sent) == [2, 1]
    assert remove_invalid_citations("A [2]. C [7].", sent) == "A [2]. C ."
    assert is_not_found(" NOT_FOUND. ") and not is_not_found("NOT_FOUND because")


def test_the_models_own_citation_style_and_spaces_are_normalised():
    # Real gpt-oss output seen on Groq: "Comments are due by March\u202f3【1】".
    assert normalise("Comments are due by March\u202f3【1】") == "Comments are due by March 3[1]"
    assert normalise("Due soon【2†L4-L6】 and later【 3 】.") == "Due soon[2] and later[3]."
    assert cited_numbers(normalise("A【1】 B[2]"), passages(2)) == [1, 2]


def test_an_answer_in_the_models_own_citation_style_is_kept(pg_client, library):
    alice, air, _ = library
    use(ScriptedModel(lambda p: f"Comments are due by March\u202f3【{passage_number(p, 'March 3')}】"))
    body = ask(pg_client, alice, "When is the deadline for public feedback?").json()
    assert body["status"] == "answered"
    assert body["answer"].startswith("Comments are due by March 3[")
    assert body["citations"][0]["page_number"] == 2


def test_sentences_are_split_without_breaking_numbers():
    found = sentences("The rate is 0.10% by weight for vessels in the area. Comments are due by March 3 next year. Short.")
    assert found == ["The rate is 0.10% by weight for vessels in the area.", "Comments are due by March 3 next year."]


# ---- the Groq client, against a fake HTTP transport --------------------------------------------

def groq(handler):
    return GroqAnswerModel("test-key", transport=httpx.MockTransport(handler))


def test_groq_request_and_response():
    seen = {}

    def handler(request):
        seen["url"], seen["auth"], seen["body"] = str(request.url), request.headers["authorization"], json.loads(request.content)
        return httpx.Response(200, json={"model": "openai/gpt-oss-120b", "usage": {"prompt_tokens": 900, "completion_tokens": 80},
                                         "choices": [{"finish_reason": "stop", "message": {"content": " Due March 3 [1]. "}}]})

    result = groq(handler).generate("system text", "user text")
    assert result == Generation("Due March 3 [1].", "openai/gpt-oss-120b", 900, 80)
    assert seen["url"] == URL and seen["auth"] == "Bearer test-key"
    body = seen["body"]
    assert body["model"] == "openai/gpt-oss-120b"
    assert body["messages"] == [{"role": "system", "content": "system text"}, {"role": "user", "content": "user text"}]
    assert body["reasoning_effort"] == "low" and body["include_reasoning"] is False


def test_groq_errors_are_reported_without_their_body():
    limited = groq(lambda r: httpx.Response(429, headers={"retry-after": "17"}, json={"error": "secret prompt echo"}))
    with pytest.raises(RateLimited) as error:
        limited.generate("s", "u")
    assert error.value.retry_after == 17.0
    with pytest.raises(GenerationFailed, match="HTTP 500") as error:
        groq(lambda r: httpx.Response(500, json={"error": "secret prompt echo"})).generate("s", "u")
    assert "secret" not in str(error.value)
    truncated = {"choices": [{"finish_reason": "length", "message": {"content": "Due Ma"}}]}
    with pytest.raises(GenerationFailed, match="no complete answer"):
        groq(lambda r: httpx.Response(200, json=truncated)).generate("s", "u")
    with pytest.raises(GenerationFailed, match="unexpected"):
        groq(lambda r: httpx.Response(200, json={"choices": []})).generate("s", "u")

    def offline(request):
        raise httpx.ConnectError("no network")
    with pytest.raises(GenerationFailed, match="ConnectError"):
        groq(offline).generate("s", "u")


def test_groq_needs_a_key():
    with pytest.raises(ValueError):
        GroqAnswerModel("")
