import httpx
import pytest

from app.integrations.llm import GroqProvider, LLMError, Message


def _provider() -> GroqProvider:
    return GroqProvider(
        api_key="test-key",
        model="test-model",
        base_url="https://example.test/v1",
        timeout_seconds=5,
    )


def test_requires_api_key() -> None:
    with pytest.raises(LLMError):
        GroqProvider(api_key="", model="m", base_url="u", timeout_seconds=5)


def test_complete_parses_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_post(url, **kwargs):  # noqa: ANN001, ANN003
        return httpx.Response(200, json={"choices": [{"message": {"content": "hello"}}]})

    monkeypatch.setattr(httpx, "post", fake_post)
    assert _provider().complete([Message("user", "hi")]) == "hello"


def test_complete_does_not_retry_4xx(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}

    def fake_post(url, **kwargs):  # noqa: ANN001, ANN003
        calls["n"] += 1
        return httpx.Response(400, json={"error": {"message": "bad"}})

    monkeypatch.setattr(httpx, "post", fake_post)
    with pytest.raises(LLMError):
        _provider().complete([Message("user", "hi")])
    assert calls["n"] == 1  # 4xx is not retried


def test_complete_retries_transient_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}

    def fake_post(url, **kwargs):  # noqa: ANN001, ANN003
        calls["n"] += 1
        if calls["n"] < 2:
            raise httpx.ConnectError("reset")
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr("app.integrations.llm.time.sleep", lambda _s: None)
    assert _provider().complete([Message("user", "hi")]) == "ok"
    assert calls["n"] == 2


def test_rate_limit_waits_as_asked_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}
    waits: list[float] = []

    def fake_post(url, **kwargs):  # noqa: ANN001, ANN003
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"retry-after": "7"}, json={"error": {}})
        if calls["n"] == 2:
            return httpx.Response(
                429, json={"error": {"message": "Rate limit reached. Please try again in 1.5s."}}
            )
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr("app.integrations.llm.time.sleep", waits.append)
    assert _provider().complete([Message("user", "hi")]) == "ok"
    assert waits == [7.5, 2.0]  # provider hint + 0.5s margin


def test_rate_limit_retries_are_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}

    def fake_post(url, **kwargs):  # noqa: ANN001, ANN003
        calls["n"] += 1
        return httpx.Response(429, headers={"retry-after": "999"}, json={"error": {}})

    waits: list[float] = []
    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr("app.integrations.llm.time.sleep", waits.append)
    with pytest.raises(LLMError):
        _provider().complete([Message("user", "hi")])
    assert calls["n"] == 7  # 1 + 6 retries
    assert max(waits) == 30.0  # capped


# --------------------------------------------------------------------------- #
# Fallback chain (Gemini keys → backup model → Groq)
# --------------------------------------------------------------------------- #
from app.core.config import Settings  # noqa: E402
from app.integrations.llm import (  # noqa: E402
    FallbackProvider,
    OpenAICompatibleProvider,
    _build_chain,
    describe_llm,
)


def _ok(content: str = "ok") -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 1},
        },
    )


def _chain_settings(**kw) -> Settings:  # noqa: ANN003
    return Settings(
        llm_provider="fallback", gemini_api_keys="k1, k2", groq_api_key="g",
        gemini_model="gem-main", gemini_backup_model="gem-lite", llm_model="groq-model",
        **{"llm_chain_order": "gemini,groq", **kw},
    )  # fmt: skip


def test_chain_order_and_label() -> None:
    chain = _build_chain(_chain_settings())
    assert [(p.name, p.model) for p in chain] == [
        ("gemini#1", "gem-main"), ("gemini#2", "gem-main"),
        ("gemini#1", "gem-lite"), ("gemini#2", "gem-lite"), ("groq", "groq-model"),
    ]  # fmt: skip
    assert describe_llm(_chain_settings()) == "gem-main → gem-lite → groq-model"
    assert [p._max_rate_limit_retries for p in chain][:-1] == [0, 0, 0, 0]


def test_fallback_moves_on_and_cools_down_a_quota_hit_key(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def fake_post(url, *, json, headers, **kwargs):  # noqa: ANN001, ANN003, A002
        key = headers["Authorization"].split()[-1]
        calls.append(f"{key}:{json['model']}")
        if key == "k1":
            return httpx.Response(429, json={"error": {"message": "quota PerDay exceeded"}})
        return _ok(f"from {key}")

    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr("app.integrations.llm.time.sleep", lambda _s: None)
    llm = FallbackProvider(_build_chain(_chain_settings()))

    assert llm.complete([Message("user", "hi")]) == "from k2"
    assert llm.last_model == "gem-main" and llm.last_usage["prompt_tokens"] == 3
    assert calls == ["k1:gem-main", "k2:gem-main"]

    calls.clear()
    llm.complete([Message("user", "again")])
    assert calls == ["k2:gem-main"]  # k1 is cooling down after its daily quota


def test_fallback_reaches_groq_and_reports_all_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_post(url, *, json, headers, **kwargs):  # noqa: ANN001, ANN003, A002
        if "groq" in json["model"]:
            return _ok("groq answer")
        return httpx.Response(503, json={"error": {"message": "high demand"}})

    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr("app.integrations.llm.time.sleep", lambda _s: None)
    llm = FallbackProvider(_build_chain(_chain_settings()))
    assert llm.complete([Message("user", "hi")]) == "groq answer"
    assert llm.last_model == "groq-model"

    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(400, json={}))
    fresh = FallbackProvider(_build_chain(_chain_settings()))
    with pytest.raises(LLMError, match="All LLM providers failed"):
        fresh.complete([Message("user", "hi")])


def test_api_keys_never_appear_in_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(401, json={}))
    p = OpenAICompatibleProvider("secret-key-123", "m", "https://x", 5, name="gemini#1")
    with pytest.raises(LLMError) as info:
        p.complete([Message("user", "hi")])
    assert "secret-key-123" not in str(info.value) and info.value.status == 401


def test_default_order_is_groq_first_then_gemini() -> None:
    chain = _build_chain(_chain_settings(llm_chain_order="groq,gemini"))
    assert [(p.name, p.model) for p in chain] == [
        ("groq", "groq-model"),
        ("gemini#1", "gem-main"), ("gemini#2", "gem-main"),
        ("gemini#1", "gem-lite"), ("gemini#2", "gem-lite"),
    ]  # fmt: skip
    # Groq waits briefly on a per-minute limit; Gemini fails over; the last waits fully.
    assert [p._max_rate_limit_retries for p in chain] == [2, 0, 0, 0, 6]
    assert describe_llm(_chain_settings(llm_chain_order="groq,gemini")) == (
        "groq-model → gem-main → gem-lite"
    )


def test_groq_daily_quota_fails_over_to_gemini_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    waits: list[float] = []

    def fake_post(url, *, json, headers, **kwargs):  # noqa: ANN001, ANN003, A002
        if json["model"] == "groq-model":
            return httpx.Response(429, json={"error": {"message": "tokens per day (TPD)"}})
        return _ok("gemini answer")

    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr("app.integrations.llm.time.sleep", waits.append)
    llm = FallbackProvider(_build_chain(_chain_settings(llm_chain_order="groq,gemini")))
    assert llm.complete([Message("user", "hi")]) == "gemini answer"
    assert llm.last_model == "gem-main" and waits == []  # no waiting on a daily quota


def test_unknown_chain_entry_is_rejected() -> None:
    with pytest.raises(LLMError, match="LLM_CHAIN_ORDER"):
        _build_chain(_chain_settings(llm_chain_order="groq,openai"))
