import asyncio
import json
from typing import List, Optional

import httpx

from config import settings
from db.models import LLMAnalysis, QuestionAnswer, VerificationType
from utils.logger import get_logger

log = get_logger(__name__)

# JSON schema that the LLM must return
ANALYSIS_SCHEMA = {
    "recommendation": "accept | reject",
    "confidence": "float between 0.0 and 1.0",
    "reasoning": "2-4 sentence explanation",
    "suggested_role": "visitor | fan | null",
    "red_flags": "list of strings, can be empty",
}

SYSTEM_PROMPT = """You are a Discord server moderation assistant.
Your task is to analyze a user's verification answers and decide whether they should be accepted or rejected.

You MUST respond with ONLY a valid JSON object — no markdown, no explanation outside the JSON.

Required JSON structure:
{
  "recommendation": "accept" or "reject",
  "confidence": <float 0.0 to 1.0>,
  "reasoning": "<2-4 sentences explaining your decision>",
  "suggested_role": "visitor" or "fan" or null,
  "red_flags": ["<flag>", ...]
}

Guidelines:
- Reject if answers are too short, gibberish, evasive, or show intent to spam/troll
- Accept if answers are genuine, coherent, and meet community expectations
- red_flags should list specific concerns if rejecting, or be empty [] if accepting
- Be concise — mods will read your reasoning
"""


def _build_user_prompt(
    verification_type: VerificationType,
    answers: List[QuestionAnswer],
) -> str:
    lines = [
        f"Verification type: {verification_type.value.upper()}",
        "",
        "User answers:",
    ]
    for i, qa in enumerate(answers, start=1):
        lines.append(f"Q{i}: {qa.question}")
        lines.append(f"A{i}: {qa.answer}")
        lines.append(f"    (word count: {qa.word_count})")
        lines.append("")
    return "\n".join(lines)


def _parse_and_validate(raw: str) -> LLMAnalysis:
    """
    Parse raw LLM text → LLMAnalysis.
    Raises ValueError if the output is structurally invalid.
    """
    # Strip markdown code fences if the model wrapped its output
    clean = raw.strip()
    if clean.startswith("```"):
        clean = clean.split("```")[1]
        if clean.startswith("json"):
            clean = clean[4:]
    clean = clean.strip()

    data = json.loads(clean)  # raises json.JSONDecodeError on bad JSON

    recommendation = data.get("recommendation", "").lower()
    if recommendation not in ("accept", "reject"):
        raise ValueError(f"Invalid recommendation: {recommendation!r}")

    confidence = float(data.get("confidence", 0))
    if not 0.0 <= confidence <= 1.0:
        raise ValueError(f"Confidence out of range: {confidence}")

    suggested_role = data.get("suggested_role")
    if suggested_role not in (None, "visitor", "fan"):
        suggested_role = None  # coerce unknown values rather than hard-failing

    return LLMAnalysis(
        recommendation=recommendation,
        confidence=confidence,
        reasoning=str(data.get("reasoning", ""))[:1000],  # truncate safety
        suggested_role=suggested_role,
        red_flags=[str(f) for f in data.get("red_flags", [])],
        raw_response=raw,
    )


class OpenRouterClient:
    def __init__(self) -> None:
        self._http = httpx.AsyncClient(
            base_url=settings.OPENROUTER_BASE_URL,
            headers={
                "Authorization": f"Bearer {settings.OPENROUTER_API_KEY}",
                "Content-Type": "application/json",
                "HTTP-Referer": "https://discord-verbot.local",
            },
            timeout=settings.OPENROUTER_TIMEOUT,
        )

    async def analyze_verification(
        self,
        verification_type: VerificationType,
        answers: List[QuestionAnswer],
    ) -> LLMAnalysis:
        """
        Send verification answers to the LLM and return a structured analysis.
        Raises RuntimeError if the response is unparseable or times out.
        """
        user_prompt = _build_user_prompt(verification_type, answers)

        payload = {
            "model": settings.OPENROUTER_MODEL,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.2,       # low temp for consistent structured output
            "max_tokens": 512,
        }

        log.debug(
            "Calling OpenRouter: model=%s type=%s",
            settings.OPENROUTER_MODEL,
            verification_type.value,
        )

        try:
            response = await asyncio.wait_for(
                self._http.post("/chat/completions", json=payload),
                timeout=settings.OPENROUTER_TIMEOUT,
            )
            response.raise_for_status()
        except asyncio.TimeoutError:
            log.error("OpenRouter request timed out after %ds", settings.OPENROUTER_TIMEOUT)
            raise RuntimeError("AI analysis timed out. Please use manual review.")
        except httpx.HTTPStatusError as exc:
            log.error("OpenRouter HTTP error: %s", exc.response.text)
            raise RuntimeError(f"AI service returned an error ({exc.response.status_code}).")
        except httpx.RequestError as exc:
            log.error("OpenRouter request error: %s", exc)
            raise RuntimeError("Could not reach AI service. Please use manual review.")

        data = response.json()
        raw_content: str = data["choices"][0]["message"]["content"]

        try:
            analysis = _parse_and_validate(raw_content)
        except (json.JSONDecodeError, ValueError, KeyError) as exc:
            log.error("LLM output validation failed: %s | raw=%r", exc, raw_content)
            raise RuntimeError(
                "AI returned an unreadable response. Please use manual review."
            )

        log.info(
            "LLM analysis complete: recommendation=%s confidence=%.2f",
            analysis.recommendation,
            analysis.confidence,
        )
        return analysis

    async def close(self) -> None:
        await self._http.aclose()
