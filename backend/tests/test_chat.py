"""Conversations: who sees them, what the model is given, and what is stored."""

import json

import httpx
import pytest
from asgiref.sync import async_to_sync

from ai.ollama import OllamaClient
from ai.retrieval.prompts import REFUSAL
from apps.chat.models import Conversation, Message
from apps.documents.models import Document
from apps.model_registry.models import LLMModel, ModelVersion
from apps.retrieval import services

from .test_retrieval import staff, write  # noqa: F401

V1 = "/api/v1"


class FakeModel:
    """Streams `answer` word by word and keeps what it was asked."""

    def __init__(self):
        self.answer, self.requests, self.error = "", [], None

    async def __call__(self, request):
        body = json.loads(await request.aread())
        self.requests.append(body)
        if self.error:
            return httpx.Response(500, json={"error": self.error})
        words = [word + " " for word in self.answer.split(" ")]
        events = [{"message": {"content": word}} for word in words]
        events.append({"done": True, "eval_count": 3, "eval_duration": 10**9, "prompt_eval_count": 5})
        return httpx.Response(200, text="\n".join(json.dumps(event) for event in events))

    @property
    def prompt(self):
        return self.requests[-1]["messages"][-1]["content"]


@pytest.fixture
def model(monkeypatch, db):
    fake = FakeModel()
    client = OllamaClient("http://ollama", async_transport=httpx.MockTransport(fake))
    monkeypatch.setattr("apps.chat.answering.model_client", lambda: client)
    row = LLMModel.objects.create(
        name="m:1", kind="runtime", origin="discovered", is_active=True, is_default=True, context_length=4096
    )
    ModelVersion.objects.create(model=row, number=3, system_prompt="Be formal.", parameters={"top_k": 7})
    fake.row = row
    return fake


@pytest.fixture
def ask(api):
    def send(who, content, conversation=None, expect=200, **body):
        client = api(who)
        conversation = conversation or client.post(f"{V1}/conversations/", {}).data["id"]
        response = client.post(f"{V1}/conversations/{conversation}/ask/", {"content": content, **body})
        assert response.status_code == expect, getattr(response, "content", "")
        if expect != 200:
            return response.json()

        async def collect():
            return b"".join([part async for part in response.streaming_content])

        events = [json.loads(line) for line in async_to_sync(collect)().splitlines()]
        return {"events": events, "conversation": conversation, **events[-1]["message"]}

    return send


def test_an_answer_with_checked_sources(staff, write, model, ask, api):  # noqa: F811
    write(
        staff["root"],
        "Travel policy",
        "# Allowance\nThe allowance is 1200 rupees per day.",
        reference="HR/9/2026",
    )
    model.answer = "The allowance is 1200 rupees per day [1]. The Director praised everyone warmly [4]."
    result = ask("it", "What is the allowance per day?")
    kinds = [event["type"] for event in result["events"]]
    assert kinds[:4] == ["start", "step", "sources", "step"] and kinds[-2:] == ["done", "final"]
    assert result["status"] == "done" and result["intent"] == "lookup"
    assert result["content"] == (
        "The allowance is 1200 rupees per day [1]. The Director praised everyone warmly."
    )
    check = result["check_result"]
    assert (check["status"], check["removed"], check["issues"][0]["kind"]) == ("partly", 1, "uncited")
    (source,) = result["sources"]
    assert (source["title"], source["section"], source["pages"]) == ("Travel policy", "Allowance", "Page 1")
    assert "[1] Travel policy | HR/9/2026 | Allowance | Page 1" in model.prompt
    sent = model.requests[-1]
    assert sent["messages"][0]["content"].startswith("Be formal.\n\nYou answer questions from the numbered")
    assert sent["options"]["top_k"] == 7 and sent["options"]["num_ctx"] == 4096
    # The conversation can be opened again, and is named after the question.
    stored = api("it").get(f"{V1}/conversations/{result['conversation']}/").data
    assert stored["title"] == "What is the allowance per day?"
    assert [item["role"] for item in stored["messages"]] == ["user", "assistant"]
    assert (stored["messages"][1]["model_name"], stored["messages"][1]["model_version"]) == ("m:1", 3)


def test_numbers_alone_and_replaced_documents_are_noticed(staff, write, model, ask):  # noqa: F811
    write(staff["root"], "Policy 2023", "The travel allowance is 800 rupees.", reference="HR/POL/2023/4")
    write(
        staff["root"],
        "Policy 2026",
        "This supersedes HR/POL/2023/4.\nThe travel allowance is 1200 rupees.",
        reference="HR/POL/2026/9",
    )
    model.answer = "[1]"
    result = ask("it", "What is the travel allowance?")
    assert result["status"] == "failed" and "left out" in result["notices"][0]
    assert [source["title"] for source in result["sources"]] == ["Policy 2026"]
    model.answer = "The travel allowance is 800 rupees [2]."
    result = ask("it", "What was the travel allowance?")
    assert "(OUT OF DATE. Superseded by: Policy 2026 HR/POL/2026/9)" in model.prompt
    assert result["sources"][1]["title"] == "Policy 2023"
    check = result["check_result"]
    assert (check["status"], check["issues"]) == (
        "partly",
        [{"kind": "outdated", "sentence": "", "detail": "2"}],
    )
    model.answer = "The travel allowance is 1200 rupees [1]. It was 800 rupees [2]."
    assert ask("it", "What was the travel allowance?")["check_result"]["status"] == "supported"


def test_without_a_source_the_model_is_not_asked(staff, write, model, ask):  # noqa: F811
    write(staff["hr"], "Secret", "The salary of the chief is high.", visibility="private")
    write(staff["root"], "Canteen", "Tea is served at noon.")
    result = ask("it", "What is the salary of the chief?")
    assert result["content"] == REFUSAL and result["check_result"]["status"] == "refused"
    assert result["sources"] == [] and model.requests == []
    assert "salary" in ask("hr", "What is the salary of the chief?")["sources"][0]["passage"]


def test_follow_up_questions(staff, write, model, ask):  # noqa: F811
    write(
        staff["root"],
        "Order",
        "The pump order was signed by Asha.\n# Dates\nDelivery of the pump order is in May.",
    )
    model.answer = "The pump order was signed by Asha [1]."
    first = ask("it", "Who signed the pump order?")
    model.answer = "Delivery of the pump order is in May [1]."
    second = ask("it", "And when is it delivered?", first["conversation"])
    assert second["status"] == "done" and second["sources"]
    history = model.requests[-1]["messages"][1:-1]
    assert history == [
        {"role": "user", "content": "Who signed the pump order?"},
        {"role": "assistant", "content": "The pump order was signed by Asha."},
    ]


def test_small_talk_and_model_mode_search_nothing(staff, model, ask):  # noqa: F811
    model.answer = "Good day."
    result = ask("it", "Hello!")
    assert (result["intent"], result["sources"], result["check_result"]) == ("chat", [], {})
    assert ask("it", "Write a poem about pumps", mode="model")["intent"] == "model"
    assert model.requests[-1]["messages"][0] == {"role": "system", "content": "Be formal."}


def test_comparison_and_summary_read_the_chosen_documents(staff, write, model, ask):  # noqa: F811
    root = staff["root"]
    first = write(root, "Policy A", "# Leave\nThirty days of leave.\n# Other\nNothing else.")
    second = write(root, "Policy B", "# Leave\nForty days of leave.")
    write(root, "Policy C", "Fifty days of leave.")
    chosen = [first.pk, second.pk]
    result = ask("it", "Compare these documents", documents=chosen)
    assert result["intent"] == "compare"
    assert [source["document"] for source in result["sources"]][:2] in (chosen, chosen[::-1])
    result = ask("it", "Summarize the document", documents=[first.pk])
    assert result["intent"] == "summarize" and not result["notices"]
    assert [source["section"] for source in result["sources"]] == ["Leave", "Other"]


def test_a_long_document_is_sampled_for_a_summary(staff, write, model, ask):  # noqa: F811
    text = "\n".join(f"# Part {n}\n" + f"Sentence about topic {n}. " * 30 for n in range(40))
    document = write(staff["root"], "Long", text)
    result = ask("it", "Summarize this", documents=[document.pk])
    assert "parts were used" in result["notices"][0]
    sections = [int(source["section"].split()[1]) for source in result["sources"]]
    assert sections[0] == 0 and sections[-1] > 25
    from ai.retrieval.passages import estimate_tokens

    asked = sum(estimate_tokens(item["content"]) for item in model.requests[-1]["messages"])
    assert asked + model.requests[-1]["options"]["num_predict"] < 4096


def test_thorough_search_uses_other_wordings(staff, write, model, ask, monkeypatch):  # noqa: F811
    write(staff["root"], "Order", "Remuneration rises in May.")
    monkeypatch.setattr("apps.chat.answering._variants", lambda question, text: ["remuneration rises"])
    assert ask("it", "When do salaries go up?")["sources"] == []
    result = ask("it", "When do salaries go up?", thorough=True)
    assert result["sources"][0]["title"] == "Order"
    assert result["events"][1]["text"] == "Looking for other wordings"


def test_failures_are_told_and_stored(staff, write, model, ask, search_services):  # noqa: F811
    write(staff["root"], "Order", "The pump is approved.")
    model.error = "out of memory"
    result = ask("it", "Is the pump approved?")
    assert (result["status"], result["error"]) == ("failed", "out of memory")
    services.model_info()
    search_services.down = {"rerank"}
    result = ask("it", "Is the pump really approved?")
    assert result["status"] == "failed" and "not available" in result["error"]


def test_conversations_are_private(staff, write, model, ask, api):  # noqa: F811
    model.answer = "Hi."
    pk = ask("it", "Hello")["conversation"]
    for who in ("hr", "ai_admin"):
        assert api(who).get(f"{V1}/conversations/{pk}/").status_code == 404
        assert api(who).get(f"{V1}/conversations/").data["count"] == 0
        ask(who, "Hello", pk, expect=404)
    client = api("it")
    assert client.patch(f"{V1}/conversations/{pk}/", {"title": "Greetings"}).data["title"] == "Greetings"
    assert client.delete(f"{V1}/conversations/{pk}/").status_code == 204
    assert not Conversation.objects.exists() and not Message.objects.exists()


def test_lost_access_hides_stored_sources(staff, write, model, ask, api):  # noqa: F811
    document = write(staff["hr"], "Order", "The pump is approved.")
    model.answer = "The pump is approved [1]."
    pk = ask("it", "Is the pump approved?")["conversation"]
    Document.objects.filter(pk=document.pk).update(visibility="private")
    message = api("it").get(f"{V1}/conversations/{pk}/").data["messages"][1]
    assert message["sources"] == [{"number": 1, "hidden": True}]


def test_requests_that_are_refused(staff, model, ask, api):  # noqa: F811
    assert "Write a question" in ask("it", "  ", expect=400)["detail"]
    ask("it", "Hi", expect=400, temperature=3)
    LLMModel.objects.update(is_active=False, is_default=False)
    assert "default model" in ask("it", "Hi", expect=409)["detail"]
    assert "not available" in ask("it", "Hi", expect=409, model=model.row.pk)["detail"]
    from rest_framework.test import APIClient

    assert APIClient().post(f"{V1}/conversations/1/ask/", {"content": "x"}).status_code == 401
