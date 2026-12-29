"""Streams one test generation as newline-delimited JSON.

This is a plain async Django view because REST framework views are synchronous, and a synchronous
stream would be held in memory until the model finishes.
"""

import json
import time

from asgiref.sync import sync_to_async
from django.conf import settings
from django.http import JsonResponse, StreamingHttpResponse
from django.views.decorators.http import require_POST
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ai.ollama import OllamaClient, OllamaError
from ai.parameters import InferenceParameters

from .models import InferenceRecord, LLMModel
from .registry import current_version, live_models


class GenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: str = Field(min_length=1, max_length=100_000)
    # Administrators can try settings before saving them.
    system_prompt: str | None = Field(None, max_length=50_000)
    parameters: InferenceParameters | None = None


@sync_to_async
def _prepare(user, model_id, body):
    """Returns (model, system prompt, options), or an error answer."""
    if user.must_change_password or not user.can("models.use"):
        return JsonResponse({"detail": "You can't run prompts."}, status=403)
    is_manager = user.can("models.manage")
    models = live_models().filter(pk=model_id, kind=LLMModel.Kind.RUNTIME, is_present=True)
    model = (models if is_manager else models.filter(is_active=True)).first()
    if model is None:
        return JsonResponse({"detail": "This model is not available."}, status=404)
    if not is_manager and (body.parameters or body.system_prompt is not None):
        return JsonResponse({"detail": "Only model administrators can override settings."}, status=403)
    version = current_version(model)
    system = version.system_prompt if version else ""
    options = version.parameters if version else {}
    if body.system_prompt is not None:
        system = body.system_prompt
    if body.parameters:
        options = body.parameters.as_options()
    # Without a limit, Ollama can generate forever and hold the queue for everyone else.
    return model, system, {"num_predict": settings.DEFAULT_MAX_OUTPUT_TOKENS} | options


def _line(kind, **data) -> bytes:
    return json.dumps({"type": kind, **data}, ensure_ascii=False).encode() + b"\n"


def _rate(event) -> float | None:
    duration = event.get("eval_duration") or 0
    return round(event.get("eval_count", 0) / (duration / 1e9), 2) if duration else None


async def _generate(client, model, user, messages, options):
    started, first_token = time.monotonic(), None
    result = InferenceRecord(model=model, user=user, succeeded=False)
    try:
        async for event in client.chat_stream(model.name, messages, options):
            message = event.get("message") or {}
            if message.get("thinking") or message.get("content"):
                if first_token is None:
                    first_token = int((time.monotonic() - started) * 1000)
                if message.get("thinking"):
                    yield _line("thinking", text=message["thinking"])
                if message.get("content"):
                    yield _line("token", text=message["content"])
            if event.get("done"):
                result.succeeded = True
                result.prompt_tokens = event.get("prompt_eval_count") or 0
                result.output_tokens = event.get("eval_count") or 0
                result.tokens_per_second = _rate(event)
    except OllamaError as exc:
        yield _line("error", detail=str(exc))
    result.first_token_ms = first_token
    result.total_ms = int((time.monotonic() - started) * 1000)
    await result.asave()
    if result.succeeded:
        yield _line(
            "done",
            prompt_tokens=result.prompt_tokens,
            output_tokens=result.output_tokens,
            tokens_per_second=result.tokens_per_second,
            first_token_ms=result.first_token_ms,
            total_ms=result.total_ms,
        )


@require_POST
async def generate(request, pk):
    user = await request.auser()
    if not user.is_authenticated:
        return JsonResponse({"detail": "Sign in first."}, status=401)
    try:
        body = GenerateRequest.model_validate_json(request.body)
    except ValidationError as exc:
        problems = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()]
        return JsonResponse({"detail": "; ".join(problems)}, status=400)
    prepared = await _prepare(user, pk, body)
    if isinstance(prepared, JsonResponse):
        return prepared
    model, system, options = prepared
    messages = [{"role": "system", "content": system}] if system else []
    messages.append({"role": "user", "content": body.prompt})
    client = OllamaClient(settings.OLLAMA_BASE_URL, timeout=settings.OLLAMA_TIMEOUT_SECONDS)
    return StreamingHttpResponse(
        _generate(client, model, user, messages, options),
        content_type="application/x-ndjson",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"},
    )
