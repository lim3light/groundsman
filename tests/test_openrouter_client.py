import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from ai.openrouter_client import OpenRouterClient, _apply_extra_context, _parse_and_validate
from config import settings
from db.models import RejectionCategory, VerificationType


def _raw(**overrides) -> str:
    data = {
        "recommendation": "reject",
        "confidence": 0.9,
        "reasoning": "r",
        "suggested_role": None,
        "rejection_category": "racism",
        "red_flags": [],
    }
    data.update(overrides)
    return json.dumps(data)


def test_reject_keeps_valid_category():
    assert _parse_and_validate(_raw()).rejection_category == RejectionCategory.RACISM


def test_reject_with_unknown_or_missing_category_falls_back_to_other():
    assert _parse_and_validate(_raw(rejection_category="homophobia")).rejection_category == RejectionCategory.OTHER
    assert _parse_and_validate(_raw(rejection_category=None)).rejection_category == RejectionCategory.OTHER


def test_accept_never_carries_a_category():
    analysis = _parse_and_validate(_raw(recommendation="accept", rejection_category="violence"))
    assert analysis.rejection_category is None


def test_no_extra_context_returns_prompt_unchanged():
    prompt = "BASE PROMPT"
    assert _apply_extra_context(prompt, None) == prompt
    assert _apply_extra_context(prompt, "") == prompt


def test_extra_context_appended_after_base_prompt():
    prompt = "BASE PROMPT"
    result = _apply_extra_context(prompt, "Real Madrid signed Player X in 2026.")
    assert result.startswith(prompt)
    assert "Real Madrid signed Player X in 2026." in result
    assert "SERVER-PROVIDED CONTEXT" in result


def test_extra_context_does_not_claim_to_override_hard_rules():
    result = _apply_extra_context("BASE", "some fact")
    assert "does not override the hard rules" in result


def test_pick_key_survives_key_list_shrinking():
    """Regression: 5 keys cut to 3 while the counter pointed at the 5th raised IndexError."""
    client = OpenRouterClient.__new__(OpenRouterClient)
    client._counters = {}
    five = ["k1", "k2", "k3", "k4", "k5"]
    for _ in range(4):
        client._pick_key("g", five)

    picked = [client._pick_key("g", five[:3])[0] for _ in range(3)]

    assert sorted(picked) == ["k1", "k2", "k3"]


def _client_returning(monkeypatch, *responses):
    """Client with a faked HTTP layer; returns (client, list of models requested)."""
    monkeypatch.setattr("ai.openrouter_client.asyncio.sleep", AsyncMock())
    models, queue = [], list(responses)

    async def post(url, json, headers):
        models.append(json["model"])
        status, body = queue.pop(0)
        return httpx.Response(status, json=body, request=httpx.Request("POST", "https://x"))

    client = OpenRouterClient.__new__(OpenRouterClient)
    client._counters = {}
    client._http = type("Http", (), {"post": staticmethod(post)})()
    return client, models


OVERLOADED = (429, {"error": {"message": "Provider returned error",
                              "metadata": {"raw": "temporarily rate-limited upstream"}}})


@pytest.mark.parametrize("status", [404, 429, 502, 503])
def test_unavailable_model_switches_to_backup_for_that_call_only(monkeypatch, status):
    ok = (200, {"choices": [{"message": {"content": _raw()}}]})
    client, models = _client_returning(monkeypatch, (status, {"error": {"message": "down"}}), ok, ok)

    for _ in range(2):
        analysis = asyncio.run(client.analyze_verification(VerificationType.FAN, [], model="primary"))
        assert analysis.recommendation == "reject"

    assert models == ["primary", settings.OPENROUTER_BACKUP_MODEL, "primary"]


def test_dead_key_error_does_not_switch_model(monkeypatch):
    client, models = _client_returning(monkeypatch, (401, {"error": {"message": "User not found."}}))

    with pytest.raises(RuntimeError):
        asyncio.run(client.analyze_verification(VerificationType.FAN, [], model="primary"))

    assert models == ["primary"]


def test_guild_backup_model_overrides_default(monkeypatch):
    client, models = _client_returning(
        monkeypatch, OVERLOADED, (200, {"choices": [{"message": {"content": _raw()}}]}))

    asyncio.run(client.analyze_verification(
        VerificationType.FAN, [], model="primary", backup_model="guild/backup"))

    assert models == ["primary", "guild/backup"]


@pytest.mark.parametrize("responses, detail", [
    ([OVERLOADED] * settings.OPENROUTER_MAX_ATTEMPTS, "temporarily rate-limited upstream"),
    ([(404, {"detail": "Function id abc in account xyz is not found"})] * settings.OPENROUTER_MAX_ATTEMPTS, "Function id abc"),
])
def test_provider_error_is_logged_but_not_shown_in_discord(monkeypatch, responses, detail):
    client, _ = _client_returning(monkeypatch, *responses)
    log = MagicMock()
    monkeypatch.setattr("ai.openrouter_client.log", log)

    with pytest.raises(RuntimeError) as exc:
        asyncio.run(client.analyze_verification(VerificationType.FAN, [], model="primary"))

    assert detail in str(log.error.call_args)
    assert detail not in str(exc.value) and "primary" not in str(exc.value)
