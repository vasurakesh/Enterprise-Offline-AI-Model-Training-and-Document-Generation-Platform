"""Asks a real language model about the sample collection, with the real retrieval models.

Set AI_SERVICE_TEST_URL, OLLAMA_TEST_URL and OLLAMA_TEST_MODEL (an installed model).
"""

import json
import os

import pytest
from asgiref.sync import async_to_sync

from apps.model_registry import registry

from .test_real_retrieval import collection  # noqa: F401

MODEL = os.environ.get("OLLAMA_TEST_MODEL")
pytestmark = [
    pytest.mark.ollama,
    pytest.mark.skipif(
        not (MODEL and os.environ.get("OLLAMA_TEST_URL") and os.environ.get("AI_SERVICE_TEST_URL")),
        reason="OLLAMA_TEST_MODEL, OLLAMA_TEST_URL and AI_SERVICE_TEST_URL are not all set",
    ),
]

# Question, words the answer must contain (None: it must decline), and extra request fields.
CASES = [
    ("How long is a meter tested before we accept it?", "72", {}),
    ("By how much did losses fall during the study?", "24", {}),
    ("What is the daily allowance for official travel?", "1200", {}),
    ("Which document supersedes HR/POL/2023/4?", "HR/POL/2026/9", {}),
    ("Why is the pump work at Lakeside delayed?", "crack", {"thorough": True}),
    ("What is the boiling point of mercury?", None, {}),
    ("What is the salary of the Chief Engineer?", None, {}),
]


def test_answers_with_citations(collection, api, settings):  # noqa: F811
    settings.OLLAMA_BASE_URL = os.environ["OLLAMA_TEST_URL"]
    registry.sync_from_ollama()
    model = registry.live_models().get(name=registry.normalize_name(MODEL))
    registry.set_default(registry.set_active(model, True))
    client, right = api("ai_admin"), 0
    for question, expected, extra in CASES:
        pk = client.post("/api/v1/conversations/", {}).data["id"]
        response = client.post(f"/api/v1/conversations/{pk}/ask/", {"content": question, **extra})

        async def collect(response=response):
            return b"".join([part async for part in response.streaming_content])

        events = [json.loads(line) for line in async_to_sync(collect)().splitlines()]
        message = events[-1]["message"]
        print(f"\n{question}\n  {message['check_result'].get('status')}: {message['content']}")
        assert message["status"] == "done", message["error"]
        numbers = {source["number"] for source in message["sources"]}
        assert set(message["check_result"].get("cited", [])) <= numbers
        if expected:
            right += expected.lower() in message["content"].lower() and bool(message["check_result"]["cited"])
        else:
            right += message["check_result"]["status"] in ("refused", "unsupported")
    print(f"{right} of {len(CASES)} as expected")
    assert right >= len(CASES) - 1
