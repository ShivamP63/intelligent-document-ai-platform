"""Groq's free plan, through its OpenAI-compatible chat completions API.

The default model, openai/gpt-oss-120b, is an open-weight model (Apache 2.0) that Groq hosts. Groq's
documentation says it does not keep prompts or responses by default. The free plan's limits are per
organisation (about 8,000 tokens a minute and 200,000 a day for this model at the time of writing),
so prompts are kept short and reasoning effort is low. When the limit is reached Groq answers 429.
"""
import httpx
from app.answers.provider import Generation, GenerationFailed, RateLimited

URL = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_MODEL = "openai/gpt-oss-120b"
TIMEOUT_SECONDS = 30
# Reasoning tokens are part of the completion, so this leaves room for low-effort reasoning plus a
# short answer. Groq recommends a temperature of 0.5 to 0.7 for its reasoning models.
MAX_COMPLETION_TOKENS = 1024
TEMPERATURE = 0.5


class GroqAnswerModel:
    provider = "groq"

    def __init__(self, api_key: str, model: str = DEFAULT_MODEL, transport: httpx.BaseTransport | None = None):
        if not api_key:
            raise ValueError("a Groq API key is required")
        self.model = model
        self._client = httpx.Client(timeout=TIMEOUT_SECONDS, transport=transport,
                                    headers={"Authorization": f"Bearer {api_key}"})

    def generate(self, system: str, user: str) -> Generation:
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": TEMPERATURE,
            "max_completion_tokens": MAX_COMPLETION_TOKENS,
            "reasoning_effort": "low",
            "include_reasoning": False,
        }
        try:
            response = self._client.post(URL, json=body)
        except httpx.HTTPError as error:
            raise GenerationFailed(f"Groq request failed: {type(error).__name__}") from error
        if response.status_code == 429:
            raise RateLimited("Groq rate limit reached", _retry_after(response))
        if response.status_code != 200:
            # The body can echo the request; keep only the status for logs.
            raise GenerationFailed(f"Groq returned HTTP {response.status_code}")
        try:
            data = response.json()
            choice = data["choices"][0]
            text = choice["message"]["content"] or ""
            usage = data.get("usage") or {}
        except (ValueError, KeyError, IndexError, TypeError) as error:
            raise GenerationFailed("Groq returned an unexpected response") from error
        if choice.get("finish_reason") == "length" or not text.strip():
            raise GenerationFailed("Groq returned no complete answer")
        return Generation(text=text.strip(), model=data.get("model", self.model),
                          prompt_tokens=usage.get("prompt_tokens"), completion_tokens=usage.get("completion_tokens"))


def _retry_after(response: httpx.Response) -> float | None:
    try:
        return float(response.headers["retry-after"])
    except (KeyError, ValueError):
        return None
