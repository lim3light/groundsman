from ai.openrouter_client import _apply_extra_context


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
