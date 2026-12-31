"""Calls Groq, and Gemini if Groq is unavailable. Both get the same prompt and schema.

Order: Groq -> wait as long as Groq asks, once -> Groq again -> Gemini -> LLMUnavailable.
On LLMUnavailable the pipeline leaves the row PENDING for the next run.
"""

import json
import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from app.config import Settings, redact

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
MAX_WAIT_SECONDS = 65  # a per-minute limit clears within this; a daily limit does not


class LLMUnavailable(RuntimeError):
    pass


class _Problem(RuntimeError):
    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


@dataclass
class Reply:
    answer: dict
    provider: str
    model: str
    usage: dict
    attempts: list[str]


class LLM:
    def __init__(self, settings: Settings, log: Callable[[str], None] = print, sleep=time.sleep):
        self.settings, self.log, self.sleep = settings, log, sleep
        # Called with the seconds before a pause, and with 0 after it.
        self.on_wait: Callable[[float], None] = lambda seconds: None
        self.groq_free_at = 0.0  # when Groq may be used again, on this process's clock
        self.groq_tokens: tuple[float, int] | None = None  # (when seen, tokens left this minute)

    def ask(self, messages: list[dict], schema: dict, prompt_tokens: int, max_output: int) -> Reply:
        attempts: list[str] = []
        for number in (1, 2):
            if self.groq_free_at - time.monotonic() > MAX_WAIT_SECONDS:
                attempts.append("groq: skipped, its limit has not reset yet")
                break
            try:
                self._pace(prompt_tokens + max_output)
                return self._groq(messages, schema, max_output, attempts)
            except _Problem as exc:
                attempts.append(f"groq: {exc}")
                self.log(f"      Groq attempt {number} failed: {exc}")
                if exc.retry_after is None:
                    break
                self.groq_free_at = time.monotonic() + exc.retry_after
                if number == 1 and exc.retry_after <= MAX_WAIT_SECONDS:
                    self.log(f"      waiting {exc.retry_after:.0f}s, as Groq asked")
                    self.on_wait(exc.retry_after)
                    self.sleep(exc.retry_after)
                    self.on_wait(0)
        if self.settings.gemini_api_key:
            for model in self.settings.gemini_models:
                try:
                    self.log(f"      trying Gemini backup: {model}")
                    return self._gemini(model, messages, schema, attempts)
                except _Problem as exc:
                    attempts.append(f"{model}: {exc}")
                    self.log(f"      {model} failed: {exc}")
        raise LLMUnavailable("; ".join(attempts))

    def _pace(self, needed: int) -> None:
        """Groq refills 8,000 tokens a minute. Waiting for a refill avoids causing a 429."""
        if not self.groq_tokens:
            return
        seen_at, left = self.groq_tokens
        refill = 8_000 / 60
        available = left + (time.monotonic() - seen_at) * refill
        wait = min((needed - available) / refill, MAX_WAIT_SECONDS)
        if wait > 0:
            self.log(f"      pacing: waiting {wait:.0f}s for Groq's per-minute tokens")
            self.on_wait(wait)
            self.sleep(wait)
            self.on_wait(0)

    def _groq(self, messages, schema, max_output, attempts) -> Reply:
        response = _post(
            self.settings.groq_url, {"Authorization": f"Bearer {self.settings.groq_api_key}"},
            {
                "model": self.settings.groq_model,
                "messages": messages,
                "temperature": 0,
                "seed": 7,
                "reasoning_effort": "low",
                "include_reasoning": False,
                "max_completion_tokens": max_output,
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": "company_fit", "strict": True, "schema": schema},
                },
            },
            timeout=90,
        )
        left = response.headers.get("x-ratelimit-remaining-tokens", "")
        if left.isdigit():
            self.groq_tokens = (time.monotonic(), int(left))
        data = _json_or_problem(response)
        choice = data["choices"][0]
        if choice["finish_reason"] != "stop":
            raise _Problem(f"stopped early ({choice['finish_reason']})")
        usage = data["usage"]
        return Reply(
            _parse(choice["message"]["content"], schema), "groq", data["model"],
            {
                "prompt": usage["prompt_tokens"], "completion": usage["completion_tokens"],
                "reasoning": (usage.get("completion_tokens_details") or {}).get(
                    "reasoning_tokens", 0),
                "total": usage["total_tokens"],
                "requests_left_today": response.headers.get("x-ratelimit-remaining-requests"),
            },
            attempts,
        )

    def _gemini(self, model, messages, schema, attempts) -> Reply:
        response = _post(
            GEMINI_URL.format(model=model), {"x-goog-api-key": self.settings.gemini_api_key},
            {
                "systemInstruction": {"parts": [{"text": messages[0]["content"]}]},
                "contents": [{"role": "user", "parts": [{"text": messages[1]["content"]}]}],
                "generationConfig": {
                    "responseMimeType": "application/json",
                    "responseJsonSchema": schema,
                    "maxOutputTokens": 8_000,
                    "thinkingConfig": {"thinkingLevel": "low"},
                },
            },
            timeout=75,
        )
        data = _json_or_problem(response)
        candidate = (data.get("candidates") or [{}])[0]
        if candidate.get("finishReason") != "STOP":
            raise _Problem(f"stopped early ({candidate.get('finishReason', 'no answer')})")
        text = "".join(
            p.get("text", "") for p in candidate["content"]["parts"] if not p.get("thought")
        )
        usage = data.get("usageMetadata", {})
        return Reply(
            _parse(text, schema), "gemini", data.get("modelVersion", model),
            {
                "prompt": usage.get("promptTokenCount", 0),
                "completion": usage.get("candidatesTokenCount", 0),
                "reasoning": usage.get("thoughtsTokenCount", 0),
                "total": usage.get("totalTokenCount", 0),
            },
            attempts,
        )


def _post(url: str, headers: dict, body: dict, timeout: float) -> httpx.Response:
    try:
        return httpx.post(url, headers=headers, json=body, timeout=timeout)
    except httpx.HTTPError as exc:
        raise _Problem(type(exc).__name__) from exc


def _json_or_problem(response: httpx.Response) -> dict:
    if response.status_code == 200:
        return response.json()
    retry_after = None
    if response.status_code == 429:
        try:
            retry_after = float(response.headers.get("retry-after", 30))
        except ValueError:
            retry_after = 30.0
    elif response.status_code >= 500:
        retry_after = 3.0
    raise _Problem(f"HTTP {response.status_code} {redact(response.text, 120)}", retry_after)


def _parse(text: str, schema: dict) -> dict:
    try:
        answer = json.loads(text.replace("\u2011", "-"))  # plain hyphens display properly
    except ValueError as exc:
        raise _Problem("answer was not valid JSON") from exc
    problem = _mismatch(answer, schema)
    if problem:
        raise _Problem(f"answer did not match the schema at {problem}")
    return answer


def _mismatch(value, schema: dict, path: str = "answer") -> str | None:
    """Checks the few schema features we use, so any provider's answer is safe to read."""
    kind = schema["type"]
    if kind == "object":
        if not isinstance(value, dict) or set(value) != set(schema["properties"]):
            return path
        checks = (_mismatch(value[k], s, f"{path}.{k}") for k, s in schema["properties"].items())
        return next((c for c in checks if c), None)
    if kind == "array":
        if not isinstance(value, list):
            return path
        checks = (_mismatch(v, schema["items"], f"{path}[{i}]") for i, v in enumerate(value))
        return next((c for c in checks if c), None)
    if kind == "integer":
        ok = isinstance(value, int) and not isinstance(value, bool)
        return None if ok and value in schema.get("enum", [value]) else path
    return None if isinstance(value, str) else path
