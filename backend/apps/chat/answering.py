"""Answers a question in a conversation, as a stream of events.

The order of work: plan the question, find passages, choose sources, let the model write, check every
citation, and only then store the answer. The check can change the text, so the browser replaces what it
has streamed with the final message.
"""

import asyncio
import json
import logging
import re
from typing import Literal

from asgiref.sync import sync_to_async
from django.db import transaction
from django.http import JsonResponse
from django.views.decorators.http import require_POST
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from ai.ollama import OllamaError
from ai.retrieval import planner, prompts
from ai.retrieval.citations import Issue, check_answer, has_words
from ai.retrieval.client import ServiceError
from apps.model_registry.models import LLMModel
from apps.model_registry.registry import client as ollama_client
from apps.model_registry.registry import current_version, live_models
from apps.model_registry.streaming import as_line, model_client, problems, run_model, stream
from apps.retrieval.search import Scope, retrieve

from .context import Space, as_prompt, sources_for_summary, sources_from
from .models import Conversation, Message
from .serializers import MessageSerializer

logger = logging.getLogger(__name__)
Status = Message.Status
HISTORY_SHARE = 0.25  # of the space, for earlier questions and answers
TEMPERATURE = 0.1  # answers from sources should not be creative
UNAVAILABLE = "Search is not available at the moment, so the question can't be answered from documents."
Ids = Field(default_factory=list, max_length=100)


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(min_length=1, max_length=20_000)
    # "documents" answers only from sources. "model" uses what the model itself knows, without sources.
    mode: Literal["documents", "model"] = "documents"
    # Also search with other wordings and along connections. Slower.
    thorough: bool = False
    model: int | None = None
    knowledge_bases: list[int] = Ids
    documents: list[int] = Ids

    @field_validator("content")
    @classmethod
    def _not_blank(cls, value):
        value = value.replace("\0", "").strip()
        if not value:
            raise ValueError("Write a question.")
        return value


class Question:
    """Everything that is known before the work starts."""

    def __init__(self, user, body: AskRequest, model, conversation, earlier, answer):
        self.user, self.body, self.model = user, body, model
        self.conversation, self.answer = conversation, answer
        self.earlier = earlier
        version = current_version(model)
        self.system = version.system_prompt if version else ""
        self.parameters = version.parameters if version else {}
        self.space = Space.of(model, self.parameters)
        self.scope = Scope(knowledge_bases=body.knowledge_bases, documents=body.documents)

    @property
    def options(self) -> dict:
        size = {"num_ctx": self.space.context, "num_predict": self.space.output}
        return {"temperature": TEMPERATURE} | self.parameters | size

    def make_plan(self) -> planner.Plan:
        previous = next((item["content"] for item in reversed(self.earlier) if item["role"] == "user"), None)
        question = planner.standalone(self.body.content, previous)
        return planner.make_plan(question, scoped_documents=len(self.body.documents))


def _choose_model(user, model_id):
    models = live_models().filter(kind=LLMModel.Kind.RUNTIME, is_present=True)
    if not user.can("models.manage"):
        models = models.filter(is_active=True)
    return models.filter(pk=model_id).first() if model_id else models.filter(is_default=True).first()


@sync_to_async
def _prepare(user, conversation_id, body: AskRequest):
    if user.must_change_password or not (user.can("models.use") and user.can("documents.view")):
        return JsonResponse({"detail": "You can't ask questions."}, status=403)
    conversation = Conversation.objects.filter(pk=conversation_id, user=user).first()
    if conversation is None:
        return JsonResponse({"detail": "This conversation does not exist."}, status=404)
    model = _choose_model(user, body.model)
    if model is None:
        detail = (
            "This model is not available."
            if body.model
            else "An administrator has to choose a default model first."
        )
        return JsonResponse({"detail": detail}, status=409)
    earlier = _history(conversation)
    with transaction.atomic():
        if not conversation.messages.exists():
            conversation.title = " ".join(body.content.split())[:120]
        conversation.options = body.model_dump(exclude={"content"})
        conversation.save()
        Message.objects.create(conversation=conversation, role=Message.Role.USER, content=body.content)
        version = current_version(model)
        answer = Message.objects.create(
            conversation=conversation,
            role=Message.Role.ASSISTANT,
            status=Status.RUNNING,
            model=model,
            model_version=version.number if version else None,
        )
    return Question(user, body, model, conversation, earlier, answer)


def _history(conversation) -> list[dict]:
    """Finished exchanges, oldest first. Source numbers are dropped: each question has its own."""
    result, question = [], None
    for message in list(conversation.messages.order_by("-id")[:41])[::-1]:
        if message.role == Message.Role.USER:
            question = message
        elif question and message.status == Status.DONE and message.content:
            text = re.sub(r"\s*\[\d+\]", "", message.content)
            result += [{"role": "user", "content": question.content}, {"role": "assistant", "content": text}]
            question = None
    return result


# ---------------------------------------------------------------- the steps


def _find(question: Question, plan: planner.Plan) -> tuple[list[dict], list[str]]:
    """The sources for the answer, and remarks for the reader."""
    budget = question.space.for_input(question.system, prompts.GROUNDED, question.body.content)
    budget -= int(budget * HISTORY_SHARE) if question.earlier else 0
    if plan.intent == planner.SUMMARIZE:
        sources, notice = sources_for_summary(question.user, question.scope, budget)
        return sources, [notice] if notice else []
    result = retrieve(question.user, plan, question.scope, limit=40, with_connections=question.body.thorough)
    if not result.is_judged:
        # Without a relevance check, nothing tells a source from a passage that merely looks alike.
        raise ServiceError("The reranking model is not available.")
    sources = sources_from(result, budget)  # may add a notice
    return sources, result.notices


def _variants(question: Question, text: str) -> list[str]:
    """Other wordings, written by the model. The search also works without them."""
    messages = [{"role": "system", "content": prompts.VARIANTS}, {"role": "user", "content": text}]
    options = {"temperature": 0, "num_predict": 200, "num_ctx": question.space.context}
    try:
        answer = ollama_client(timeout=120).chat(
            question.model.name, messages, options, schema=prompts.VARIANTS_SCHEMA
        )
        queries = json.loads(answer)["queries"]
        return [item.strip()[:300] for item in queries if isinstance(item, str) and item.strip()][:3]
    except (OllamaError, ValueError, KeyError, TypeError):
        logger.warning("The model gave no other wordings", exc_info=True)
        return []


def _messages(question: Question, plan, sources) -> list[dict]:
    if sources:
        system = "\n\n".join(item for item in (question.system, prompts.GROUNDED) if item)
        asked = prompts.question_message(
            question.body.content, [as_prompt(item) for item in sources], plan.intent
        )
    else:
        system, asked = question.system, question.body.content
    space = question.space.for_input(system, asked)
    history = prompts.recent_history(question.earlier, space)
    first = [{"role": "system", "content": system}] if system else []
    return [*first, *history, {"role": "user", "content": asked}]


def _checkable(source: dict) -> str:
    names = ("title", "reference", "section", "pages", "date", "text")
    newer = source["superseded_by"] or {}
    return "\n".join([*(source[name] for name in names), newer.get("title", ""), newer.get("reference", "")])


def _outdated(cited: list[int], sources: list[dict]) -> list[Issue]:
    """Small models quote a replaced document although its successor was there to read."""
    used = {item["document"] for item in sources if item["number"] in cited}
    return [
        Issue("outdated", "", str(item["number"]))
        for item in sources
        if item["number"] in cited and item["superseded_by"] and item["superseded_by"]["id"] not in used
    ]


def _save(answer: Message, **values):
    for name, value in values.items():
        setattr(answer, name, value)
    # An update, so that an answer to a conversation deleted in the meantime does nothing.
    Message.objects.filter(pk=answer.pk).update(**values)


async def _answer(question: Question):
    answer, body = question.answer, question.body
    save = sync_to_async(_save)
    text, sources, notices, intent = "", [], [], "model"

    def checked() -> dict:
        """The text with its citations checked, ready to store."""
        values = {"content": text.strip(), "sources": sources, "notices": notices, "intent": intent}
        if sources:
            check = check_answer(text, {item["number"]: _checkable(item) for item in sources})
            if intent != planner.COMPARE:
                check.issues += _outdated(check.cited, sources)
            values |= {"content": check.text, "check_result": check.as_dict()}
        return values

    async def finish(**values):
        await save(answer, **checked(), **values)
        data = await sync_to_async(lambda: MessageSerializer(answer, context={"user": question.user}).data)()
        return {"type": "final", "message": data}

    try:
        yield {"type": "start", "message": answer.pk}
        plan = question.make_plan()
        if body.mode == "documents":
            intent = plan.intent
        if body.mode == "documents" and plan.intent != planner.CHAT:
            if body.thorough and plan.intent != planner.SUMMARIZE:
                yield {"type": "step", "text": "Looking for other wordings"}
                variants = await sync_to_async(_variants, thread_sensitive=False)(question, plan.queries[0])
                plan.queries = list(dict.fromkeys([*plan.queries, *variants]))[:6]
            yield {"type": "step", "text": "Searching the documents"}
            try:
                sources, notices = await sync_to_async(_find)(question, plan)
            except ServiceError as exc:
                logger.warning("Question not answered: %s", exc)
                yield await finish(status=Status.FAILED, error=UNAVAILABLE)
                return
            if not sources:
                # No model is asked, because it could only make something up.
                text = prompts.REFUSAL
                yield await finish(status=Status.DONE, check_result={"status": "refused", "issues": []})
                return
            yield {"type": "sources", "sources": sources}
            yield {"type": "step", "text": f"Reading {len(sources)} sources"}
        error = ""
        messages = _messages(question, plan, sources)
        async for event in run_model(
            model_client(), question.model, question.user, messages, question.options
        ):
            if event["type"] == "token":
                text += event["text"]
            elif event["type"] == "error":
                error = event["detail"]
                continue
            yield event
        if not error and not has_words(text):
            error = "The model returned no usable answer. Ask again, or choose a larger model."
        yield await finish(status=Status.FAILED if error else Status.DONE, error=error)
    except (asyncio.CancelledError, GeneratorExit):
        # The reader pressed Stop or left. Keep what was written.
        await asyncio.shield(save(answer, **checked(), status=Status.STOPPED))
        raise
    except Exception:
        logger.exception("Answering message %s failed", answer.pk)
        yield await finish(
            status=Status.FAILED, error="The answer could not be finished. The log has the details."
        )


async def _lines(question: Question):
    async for event in _answer(question):
        yield as_line(event)


@require_POST
async def ask(request, pk):
    user = await request.auser()
    if not user.is_authenticated:
        return JsonResponse({"detail": "Sign in first."}, status=401)
    try:
        body = AskRequest.model_validate_json(request.body)
    except ValidationError as exc:
        return problems(exc)
    question = await _prepare(user, pk, body)
    if isinstance(question, JsonResponse):
        return question
    return stream(_lines(question))
