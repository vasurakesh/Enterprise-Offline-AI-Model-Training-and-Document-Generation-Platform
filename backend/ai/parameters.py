"""Inference parameters an administrator may set, with their limits."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

StopText = Annotated[str, StringConstraints(min_length=1, max_length=100)]


class InferenceParameters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Basic
    temperature: float | None = Field(None, ge=0, le=2)
    top_p: float | None = Field(None, ge=0, le=1)
    top_k: int | None = Field(None, ge=0, le=1000)
    num_ctx: int | None = Field(None, ge=256, le=10_000_000)
    # Ollama also takes -1 for "no limit". That is refused: one runaway answer would hold the
    # inference queue for everyone.
    num_predict: int | None = Field(None, ge=1, le=1_000_000)
    repeat_penalty: float | None = Field(None, ge=0, le=2)
    stop: list[StopText] | None = Field(None, max_length=16)
    # Advanced
    min_p: float | None = Field(None, ge=0, le=1)
    typical_p: float | None = Field(None, ge=0, le=1)
    repeat_last_n: int | None = Field(None, ge=-1, le=1_000_000)
    presence_penalty: float | None = Field(None, ge=-2, le=2)
    frequency_penalty: float | None = Field(None, ge=-2, le=2)
    seed: int | None = Field(None, ge=0, le=2**31 - 1)
    num_keep: int | None = Field(None, ge=-1, le=1_000_000)
    num_batch: int | None = Field(None, ge=32, le=65536)  # very small batches crash the runner
    num_gpu: int | None = Field(None, ge=-1, le=1000)
    num_thread: int | None = Field(None, ge=1, le=1024)

    @model_validator(mode="after")
    def _no_empty_stop(self):
        if self.stop == []:
            self.stop = None
        return self

    def as_options(self) -> dict:
        return self.model_dump(exclude_none=True)


def known_parameters(raw: dict) -> dict:
    """Keeps the parameters we understand from a model someone else built."""
    kept = {}
    for key, value in raw.items():
        try:
            kept.update(InferenceParameters(**{key: value}).as_options())
        except ValueError:
            continue
    return kept
