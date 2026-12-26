import json

from ai.openrouter_client import OpenRouterClient, _apply_extra_context, _parse_and_validate
from db.models import RejectionCategory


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
