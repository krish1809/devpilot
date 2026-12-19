"""Provider-neutral LLM interface with a Groq implementation.

Business logic depends only on `LLMProvider.complete(...)`; the concrete
provider and model are configuration. Groq exposes an OpenAI-compatible REST
API, so this is a thin client over `POST {base_url}/chat/completions`.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.core.config import get_settings

_MAX_ATTEMPTS = 3  # network errors / 5xx
_BACKOFF_SECONDS = 1.5
_MAX_RATE_LIMIT_RETRIES = 6  # 429s (free tiers have tight tokens-per-minute limits)
_MAX_RATE_LIMIT_WAIT = 30.0
_TRY_AGAIN_RE = re.compile(r"try again in ([0-9.]+)\s*(ms|s)", re.IGNORECASE)


def _is_daily_quota(response: httpx.Response) -> bool:
    text = response.text.lower()
    # Groq: "tokens per day (TPD)"; Gemini: quota ids like "...PerDayPerProject...".
    return "per day" in text or "(tpd)" in text or "(rpd)" in text or "perday" in text


def _rate_limit_wait(response: httpx.Response, retry: int) -> float:
    """Seconds to wait before retrying a 429: Retry-After, else the provider's
    "try again in Xs" hint, else exponential backoff — always capped."""
    wait = None
    header = response.headers.get("retry-after")
    if header:
        try:
            wait = float(header)
        except ValueError:
            wait = None
    if wait is None:
        m = _TRY_AGAIN_RE.search(response.text)
        if m:
            wait = float(m.group(1)) / (1000 if m.group(2).lower() == "ms" else 1)
    if wait is None:
        wait = _BACKOFF_SECONDS * (2**retry)
    return min(max(wait, 0.5) + 0.5, _MAX_RATE_LIMIT_WAIT)


@dataclass
class Message:
    role: str  # "system" | "user" | "assistant"
    content: str


class LLMError(Exception):
    """Raised when a completion request fails. ``status`` is the HTTP status
    when there was one; ``daily_quota`` marks a per-day limit."""

    def __init__(self, message: str, *, status: int | None = None, daily_quota: bool = False):
        super().__init__(message)
        self.status = status
        self.daily_quota = daily_quota


class LLMProvider(Protocol):
    """``complete`` returns the reply text. Providers may also expose
    ``last_usage`` ({"prompt_tokens", "completion_tokens"}) for cost tracking."""

    def complete(self, messages: list[Message], *, temperature: float = 0.0) -> str: ...


class OpenAICompatibleProvider:
    """Calls an OpenAI-compatible ``/chat/completions`` endpoint (Groq, Gemini…)."""

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str,
        timeout_seconds: int,
        *,
        name: str = "groq",
        max_rate_limit_retries: int = _MAX_RATE_LIMIT_RETRIES,
    ) -> None:
        if not api_key:
            raise LLMError(
                f"No API key for {name}. Add it to apps/api/.env before running the agent."
            )
        self._api_key = api_key
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._max_rate_limit_retries = max_rate_limit_retries
        self.name = name
        self.model = model
        self.last_usage: dict | None = None
        self.last_model: str | None = None

    def complete(self, messages: list[Message], *, temperature: float = 0.0) -> str:
        payload = {
            "model": self._model,
            "temperature": temperature,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
        }
        headers = {"Authorization": f"Bearer {self._api_key}"}

        # Bounded retries: transient network/5xx errors, and 429 rate limits
        # (waiting as long as the provider asks, capped). Other 4xx (bad
        # key/model/request) are never retried since they will not recover.
        last_exc: Exception | None = None
        response: httpx.Response | None = None
        attempt = 0
        rate_limited = 0
        while True:
            attempt += 1
            try:
                response = httpx.post(
                    f"{self._base_url}/chat/completions",
                    json=payload,
                    headers=headers,
                    timeout=self._timeout,
                )
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt < _MAX_ATTEMPTS:
                    time.sleep(_BACKOFF_SECONDS * attempt)
                    continue
                raise LLMError(
                    f"{self.name} request failed after {attempt} attempts: {type(exc).__name__}"
                ) from exc

            if response.status_code == 429 and _is_daily_quota(response):
                break  # a per-day quota won't recover by waiting seconds
            if response.status_code == 429 and rate_limited < self._max_rate_limit_retries:
                time.sleep(_rate_limit_wait(response, rate_limited))
                rate_limited += 1
                attempt -= 1  # rate limits don't consume transient-error attempts
                continue
            if response.status_code >= 500 and attempt < _MAX_ATTEMPTS:
                time.sleep(_BACKOFF_SECONDS * attempt)
                continue
            break

        if response is None:  # pragma: no cover - defensive
            raise LLMError(f"LLM request failed: {last_exc}")

        if response.status_code != 200:
            # Body may contain an error message but never the API key.
            raise LLMError(
                f"{self.name} returned {response.status_code}: {response.text[:300]}",
                status=response.status_code,
                daily_quota=response.status_code == 429 and _is_daily_quota(response),
            )

        try:
            data = response.json()
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, ValueError) as exc:
            raise LLMError("Unexpected LLM response shape") from exc
        usage = data.get("usage") or {}
        self.last_model = self.model
        self.last_usage = {
            "prompt_tokens": int(usage.get("prompt_tokens") or 0),
            "completion_tokens": int(usage.get("completion_tokens") or 0),
        }
        return content


# Backwards-compatible name: Groq was the first provider.
GroqProvider = OpenAICompatibleProvider


class FallbackProvider:
    """Tries providers in order; on failure moves to the next one.

    A provider that fails is skipped for a cooldown, so later calls don't keep
    hitting it: an hour after a daily quota, a minute after a rate limit, and
    30 s after an outage or timeout. ``last_model`` names the model that
    actually answered, for the trace.
    """

    DAILY_COOLDOWN = 3600.0
    RATE_LIMIT_COOLDOWN = 60.0
    ERROR_COOLDOWN = 30.0

    def __init__(self, providers: list[OpenAICompatibleProvider]) -> None:
        if not providers:
            raise LLMError("No LLM providers are configured.")
        self.providers = providers
        self._cooldown_until = [0.0] * len(providers)
        self.last_usage: dict | None = None
        self.last_model: str | None = None

    def _cooldown(self, exc: LLMError) -> float:
        if exc.daily_quota:
            return self.DAILY_COOLDOWN
        if exc.status == 429:
            return self.RATE_LIMIT_COOLDOWN
        return self.ERROR_COOLDOWN

    def complete(self, messages: list[Message], *, temperature: float = 0.0) -> str:
        now = time.monotonic()
        order = [i for i in range(len(self.providers)) if self._cooldown_until[i] <= now]
        # If everything is cooling down, still try them all rather than fail outright.
        order = order or list(range(len(self.providers)))
        errors: list[str] = []
        for i in order:
            provider = self.providers[i]
            try:
                reply = provider.complete(messages, temperature=temperature)
            except LLMError as exc:
                self._cooldown_until[i] = time.monotonic() + self._cooldown(exc)
                errors.append(f"{provider.name}/{provider.model}: {str(exc)[:160]}")
                continue
            self.last_usage = provider.last_usage
            self.last_model = provider.model
            return reply
        quota = "per day" in " ".join(errors).lower() or "perday" in " ".join(errors).lower()
        raise LLMError(
            "All LLM providers failed: " + " | ".join(errors),
            daily_quota=quota and len(errors) == len(self.providers),
        )


def _gemini_keys(settings) -> list[str]:  # noqa: ANN001
    return [k.strip() for k in settings.gemini_api_keys.split(",") if k.strip()]


_GROQ_RATE_LIMIT_RETRIES = 2  # Groq's per-minute limit clears in seconds: worth a short wait


def _build_chain(settings) -> list[OpenAICompatibleProvider]:  # noqa: ANN001
    """Providers in LLM_CHAIN_ORDER (default "groq,gemini"): Groq (LLM_MODEL), and
    Gemini as GEMINI_MODEL on each key, then GEMINI_BACKUP_MODEL on each key.

    A daily quota always fails over at once. On a per-minute limit, Groq waits
    briefly (its window clears in seconds, faster than a Gemini call), Gemini
    fails over at once, and the last provider waits as long as the API asks.
    """
    groups: dict[str, list[tuple[str, str, str, str, int]]] = {"groq": [], "gemini": []}
    if settings.groq_api_key:
        groups["groq"].append(("groq", settings.groq_api_key, settings.llm_model,
                               settings.groq_base_url, settings.llm_timeout_seconds))  # fmt: skip
    keys = _gemini_keys(settings)
    for model in [settings.gemini_model, settings.gemini_backup_model]:
        for n, key in enumerate(keys, start=1):
            if model:
                groups["gemini"].append((f"gemini#{n}", key, model, settings.gemini_base_url,
                                         settings.gemini_timeout_seconds))  # fmt: skip
    order = [g.strip().lower() for g in settings.llm_chain_order.split(",") if g.strip()]
    unknown = [g for g in order if g not in groups]
    if unknown:
        raise LLMError(f"Unknown provider(s) in LLM_CHAIN_ORDER: {unknown}")
    specs = [spec for g in dict.fromkeys(order) for spec in groups[g]]

    def retries(i: int, name: str) -> int:
        if i == len(specs) - 1:
            return _MAX_RATE_LIMIT_RETRIES
        return _GROQ_RATE_LIMIT_RETRIES if name == "groq" else 0

    return [
        OpenAICompatibleProvider(
            key, model, url, timeout, name=name, max_rate_limit_retries=retries(i, name)
        )
        for i, (name, key, model, url, timeout) in enumerate(specs)
    ]


def describe_llm(settings=None) -> str:  # noqa: ANN001
    """A short label for the configured model(s), stored on runs and evals."""
    settings = settings or get_settings()
    if settings.llm_provider.lower() == "fallback":
        models: list[str] = []
        for p in _build_chain(settings):
            if p.model not in models:
                models.append(p.model)
        return " → ".join(models)[:100]
    return settings.llm_model


def get_llm_provider() -> LLMProvider:
    """Build the configured provider: ``groq``, or ``fallback`` (the chain)."""
    settings = get_settings()
    provider = settings.llm_provider.lower()
    if provider == "fallback":
        return FallbackProvider(_build_chain(settings))
    if provider == "groq":
        return OpenAICompatibleProvider(
            api_key=settings.groq_api_key,
            model=settings.llm_model,
            base_url=settings.groq_base_url,
            timeout_seconds=settings.llm_timeout_seconds,
        )
    raise LLMError(f"Unsupported LLM provider: {settings.llm_provider!r}")
