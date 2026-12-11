"""Answer-writing models. The rest of the app depends only on AnswerModel, so the provider can be
replaced by adding a class here; every answer records the provider and model that wrote it.

Only free providers are configured. A paid model must never be added as an automatic fallback: when
the configured model is unavailable, the app falls back to quoting the documents (app/answers/extractive.py).
"""
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Generation:
    text: str
    model: str
    prompt_tokens: int | None
    completion_tokens: int | None


class AnswerModel(Protocol):
    provider: str  # e.g. "groq"
    model: str     # e.g. "openai/gpt-oss-120b"

    def generate(self, system: str, user: str) -> Generation:
        """One chat completion. Raises RateLimited or GenerationFailed."""


class GenerationFailed(RuntimeError):
    """The provider could not be reached or returned an unusable response."""


class RateLimited(GenerationFailed):
    """The provider's free quota is used up for now; retry_after is in seconds when it says so."""

    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after
