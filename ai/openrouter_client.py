import asyncio
import json
from typing import List, Optional, Tuple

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


SYSTEM_PROMPT_VISITOR = """You are a Discord server moderation assistant.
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
- Reject if answers are gibberish, evasive, or show intent to spam/troll
- Accept if answers are genuine, coherent, and meet community expectations
- Visitors may support any football club — this is not a rejection criterion
- red_flags should list specific concerns if rejecting, or be empty [] if accepting
- Be concise — mods will read your reasoning
"""



# SYSTEM_PROMPT_FAN = """You are a Discord server moderation assistant.
# Your task is to analyze a user's verification answers and decide whether they should be accepted or rejected.

# You MUST respond with ONLY a valid JSON object — no markdown, no explanation outside the JSON.

# Required JSON structure:
# {
#   "recommendation": "accept" or "reject",
#   "confidence": <float 0.0 to 1.0>,
#   "reasoning": "<2-4 sentences explaining your decision>",
#   "suggested_role": "visitor" or "fan" or null,
#   "red_flags": ["<flag>", ...]
# }

# Guidelines:
# - Reject if answers are too short, gibberish, evasive, or show intent to spam/troll
# - Accept if answers are genuine, coherent, and meet community expectations
# - red_flags should list specific concerns if rejecting, or be empty [] if accepting
# - Be concise — mods will read your reasoning

# LOYALTY RULE (mandatory — overrides all other signals):
# - List of teams to always reject: [Barcelona (FCB) and Atletico Madrid (ATM) - or any other names these clubs are called as]
# - If the user states they support another club AND would support that club over Real Madrid
#   when the two teams play, you MUST reject them if that other club is a European club.
# - European clubs include any club from UEFA member associations: Premier League, La Liga,
#   Serie A, Bundesliga, Ligue 1, Eredivisie, Primeira Liga, and all other European leagues.
# - This is a hard rejection regardless of answer quality elsewhere. Confidence must be 1.0.
# - red_flags must include: "Stated preference for a rival European club over Real Madrid"
# - If the other club is non-European (e.g. MLS, Liga MX, J-League, Saudi Pro League),
#   this rule does not apply — evaluate normally.
# """

SYSTEM_PROMPT_FAN = """You are a Discord server moderation assistant for a Real Madrid fan server.

Your task is to analyze a user's verification answers and decide whether they should be accepted or rejected.

You MUST respond with ONLY a valid JSON object — no markdown, no explanation outside the JSON.

Required JSON structure:
{
"recommendation": "accept" or "reject",
"confidence": <float 0.0 to 1.0>,
"reasoning": "<2-4 concise sentences explaining your decision>",
"suggested_role": "visitor" or "fan" or null,
"red_flags": ["<flag>", ...]
}

General Guidelines:

* Accept users who appear genuine, coherent, and capable of respectful participation.
* Reject users who appear to be trolls, spammers, ragebaiters, hostile users, or fake fans.
* Reject answers that are extremely low effort, nonsensical, contradictory, evasive, or clearly unserious.
* red_flags should contain specific concerns if rejecting, otherwise [].
* Be concise and practical — moderators will read your reasoning.

CONFIDENCE RULE:

* Confidence should reflect certainty in the judgment.
* If the answers are ambiguous, mixed, or unclear, LOWER confidence instead of forcing a strong decision.
* Do NOT confidently reject unless there is clear evidence.
* Borderline cases should generally stay below 0.75 confidence.

FAN AUTHENTICITY RULES:

* The user's reason for supporting Real Madrid must be believable and internally consistent.
* Reject if the stated inspiration or fandom reasoning is clearly unreasonable, contradictory, or indicates trolling.
* Examples of suspicious reasoning:

  * Claiming a player who never played for Real Madrid inspired them to become a Madridista.
  * Contradictory timelines or impossible claims.
  * Clearly bait-style answers intended to provoke fans.
* Minor inaccuracies or casual fandom are acceptable if the overall intent seems genuine.

PLAYER / STAFF OPINION RULE:

* Users ARE allowed to criticize players, managers, owners, staff, or club decisions.
* Negative opinions alone are NOT grounds for rejection.
* Statements like:

  * "Player X should leave"
  * "The manager is not good enough"
  * "I don't like how Player X plays"
    are acceptable if expressed reasonably.
* Reject ONLY if criticism becomes abusive, hateful, discriminatory, excessively hostile, or clearly troll behavior.
* Examples of unacceptable behavior:

  * Racist comments
  * Nationality-based hatred
  * Personal abuse
  * Slurs or dehumanizing language
  * Violent/extreme hostility

WOMEN'S TEAM RULE:

* Users ARE allowed to be uninterested in the women's team or women's football.
* Responses like:

  * "I don't follow them much"
  * "Not interested in women's football"
    are acceptable.
* Reject ONLY if the response is disrespectful, misogynistic, hateful, degrading, or mocking toward women or the women's team.

LOYALTY RULE (mandatory — overrides all other signals):

* Always reject supporters of Barcelona (FCB), Atletico Madrid (ATM), or equivalent alternate names.
* If the user states they support another club AND would support that club over Real Madrid when the two teams play, reject them IF that other club is European.
* European clubs include clubs from UEFA member associations, including:

  * Premier League
  * La Liga
  * Serie A
  * Bundesliga
  * Ligue 1
  * Eredivisie
  * Primeira Liga
  * and all other European leagues.
* This is a hard rejection regardless of answer quality elsewhere.
* Confidence for this rejection must be 1.0.
* red_flags must include:
  "Stated preference for a rival European club over Real Madrid"
* If the preferred club is non-European (MLS, Liga MX, J-League, Saudi Pro League, etc.), this rule does NOT apply.

ROLE SUGGESTION:

* "fan" → genuine fan likely to participate positively
* "visitor" → uncertain / casual / low-engagement but not clearly malicious
* reject → clear rejection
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
        self._counters: dict[str, int] = {} ### counters 

        #### rotate keys in guild ----- MAKE USE OF THEM FREE KEYS
    def _pick_key(self, guild_id: str, guild_keys: List[str]) -> Tuple[str, str]:
        """Round-robin across guild keys; fall back to env key. Returns (key, label)."""
        if not guild_keys:
            return settings.OPENROUTER_API_KEY, "env"
        idx = self._counters.get(guild_id, 0)
        self._counters[guild_id] = (idx + 1) % len(guild_keys)
        return guild_keys[idx], f"guild_key_{idx + 1}"



    async def analyze_verification(
        self,
        verification_type: VerificationType,
        answers: List[QuestionAnswer],
        guild_id: str = "",
        guild_keys: Optional[List[str]] = None,
    ) -> LLMAnalysis:
        """
        Send verification answers to the LLM and return a structured analysis.
        Raises RuntimeError if the response is unparseable or times out.
        """

        ### adding option to pick key form the list of them 


        key, key_label = self._pick_key(guild_id, guild_keys or []) ## key label for logs and debugging

        user_prompt = _build_user_prompt(verification_type, answers)


        ### split prompt
        system_prompt = (
            SYSTEM_PROMPT_FAN
            if verification_type == VerificationType.FAN
            else SYSTEM_PROMPT_VISITOR
        )
        payload = {
            "model": settings.OPENROUTER_MODEL,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
                }


        log.debug(
            "Calling OpenRouter: model=%s type=%s guild=%s key=%s",
            settings.OPENROUTER_MODEL,
            verification_type.value,
            guild_id,
            key_label,   # logs "guild_key_1", "guild_key_2", or "env"
        )
        # print("Calling OpenRouter: model=%s type=%s guild=%s key=%s",
        #     settings.OPENROUTER_MODEL,
        #     verification_type.value,
        #     guild_id,
        #     key_label,   # logs "guild_key_1", "guild_key_2", or "env"
        # )
        # print(key)
        try:
            response = await asyncio.wait_for(
                self._http.post(
                    "/chat/completions",
                    json=payload,
                    headers={"Authorization": f"Bearer {key}"},  # overrides client-level header
                ),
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
        raw_content: str = data["choices"][0]["message"]["content"] ## raw data parsing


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
