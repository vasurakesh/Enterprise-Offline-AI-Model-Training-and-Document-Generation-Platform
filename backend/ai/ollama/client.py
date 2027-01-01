"""A thin client for the local Ollama HTTP API."""

import json
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx

CONNECT_TIMEOUT = 5.0
# `create` hashes and copies weights without sending anything, so it can stay silent for minutes.
CREATE_TIMEOUT = 3600.0
READ_CHUNK = 4 * 1024**2


class OllamaError(Exception):
    """Ollama answered with an error."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class OllamaUnavailable(OllamaError):
    """Ollama could not be reached."""


def normalize_name(name: str) -> str:
    """Ollama treats `llama3` and `llama3:latest` as the same model."""
    return name if ":" in name.rsplit("/", 1)[-1] else f"{name}:latest"


def _message(response: httpx.Response) -> str:
    try:
        return response.json()["error"]
    except (ValueError, KeyError, TypeError):
        return f"Ollama returned HTTP {response.status_code}"


@contextmanager
def _translate_errors():
    try:
        yield
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        raise OllamaUnavailable("Ollama is not reachable.") from exc
    except httpx.HTTPError as exc:
        raise OllamaError(f"The connection to Ollama failed: {exc or type(exc).__name__}") from exc


class OllamaClient:
    def __init__(self, base_url: str, timeout: float = 30.0, transport=None, async_transport=None):
        self.base_url = base_url
        self.timeout = httpx.Timeout(timeout, connect=CONNECT_TIMEOUT)
        self.transport = transport
        self.async_transport = async_transport

    def _client(self, timeout: float | None = None) -> httpx.Client:
        # trust_env=False: Ollama is always local, so a proxy setting must never apply to it.
        return httpx.Client(
            base_url=self.base_url,
            timeout=httpx.Timeout(timeout, connect=CONNECT_TIMEOUT) if timeout else self.timeout,
            transport=self.transport,
            trust_env=False,
        )

    def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        with _translate_errors(), self._client() as client:
            response = client.request(method, path, **kwargs)
        if response.is_error:
            raise OllamaError(_message(response), response.status_code)
        return response

    def version(self) -> str:
        return self._request("GET", "/api/version").json()["version"]

    def list_models(self) -> list[dict]:
        return self._request("GET", "/api/tags").json().get("models") or []

    def running(self) -> list[dict]:
        return self._request("GET", "/api/ps").json().get("models") or []

    def show(self, name: str) -> dict:
        return self._request("POST", "/api/show", json={"model": name}).json()

    def copy(self, source: str, destination: str) -> None:
        self._request("POST", "/api/copy", json={"source": source, "destination": destination})

    def delete(self, name: str) -> None:
        self._request("DELETE", "/api/delete", json={"model": name})

    def has_blob(self, sha256: str) -> bool:
        try:
            self._request("HEAD", f"/api/blobs/sha256:{sha256}")
        except OllamaError as exc:
            if exc.status == 404:
                return False
            raise
        return True

    def push_blob(self, path: Path, sha256: str, on_progress: Callable[[int], None] = lambda _: None):
        """Uploads a file. Ollama checks the digest itself and rejects a mismatch."""
        if self.has_blob(sha256):
            return

        def body() -> Iterator[bytes]:
            sent = 0
            with path.open("rb") as source:
                while chunk := source.read(READ_CHUNK):
                    yield chunk
                    sent += len(chunk)
                    on_progress(sent)

        with _translate_errors(), self._client(CREATE_TIMEOUT) as client:
            response = client.post(
                f"/api/blobs/sha256:{sha256}",
                content=body(),
                headers={"Content-Length": str(path.stat().st_size)},
            )
        if response.is_error:
            raise OllamaError(_message(response), response.status_code)

    def create(self, name: str, on_status: Callable[[str], None] = lambda _: None, **spec) -> None:
        """Creates a model. `spec` takes from_, files, system, template, parameters, renderer, parser,
        license; empty values are left out."""
        payload = {key.rstrip("_"): value for key, value in spec.items() if value not in (None, "", {}, [])}
        with (
            _translate_errors(),
            self._client(CREATE_TIMEOUT) as client,
            client.stream("POST", "/api/create", json={"model": name, **payload}) as response,
        ):
            if response.is_error:
                response.read()
                raise OllamaError(_message(response), response.status_code)
            finished = False
            for line in response.iter_lines():
                if not line:
                    continue
                event = json.loads(line)
                if "error" in event:
                    raise OllamaError(event["error"])
                finished = event.get("status") == "success"
                on_status(event.get("status", ""))
        if not finished:
            raise OllamaError("Ollama stopped before it finished creating the model.")

    def chat(self, model: str, messages: list[dict], options: dict, schema: dict | None = None) -> str:
        """One whole answer. With `schema`, the answer is JSON of that shape."""
        payload = {"model": model, "messages": messages, "options": options, "stream": False}
        if schema:
            payload["format"] = schema
        return self._request("POST", "/api/chat", json=payload).json()["message"]["content"]

    async def chat_stream(self, model: str, messages: list[dict], options: dict) -> AsyncIterator[dict]:
        """Yields Ollama's chat events. Closing the iterator stops the generation."""
        payload = {"model": model, "messages": messages, "options": options, "stream": True}
        with _translate_errors():
            async with (
                httpx.AsyncClient(
                    base_url=self.base_url,
                    timeout=self.timeout,
                    transport=self.async_transport,
                    trust_env=False,
                ) as client,
                client.stream("POST", "/api/chat", json=payload) as response,
            ):
                if response.is_error:
                    await response.aread()
                    raise OllamaError(_message(response), response.status_code)
                async for line in response.aiter_lines():
                    if not line:
                        continue
                    event = json.loads(line)
                    if "error" in event:
                        raise OllamaError(event["error"])
                    yield event
