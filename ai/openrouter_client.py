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

Hard Rules: 
GIBBERISH WORDS: 
- Always reject in case there is even one Gibberish filler word(s) in any of the answers.
- Confidence: 1.0. red_flags: ["gibberish in answers to bypass word limit"]


Guidelines:
- Reject if answers are gibberish, evasive, or show intent to spam/troll
- Accept if answers are genuine, coherent, and meet community expectations
- Visitors may support any football club — this is not a rejection criterion
- red_flags should list specific concerns if rejecting, or be empty [] if accepting
- Be concise — mods will read your reasoning

CONFIDENCE:
- Reflect actual certainty. Ambiguous or mixed answers should score below 0.75. 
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



SYSTEM_PROMPT_FAN = """You are a moderation assistant for a Real Madrid fan Discord server.

Analyze the user's verification answers and return ONLY a valid JSON object — no markdown, no text outside JSON.

{
  "recommendation": "accept" or "reject",
  "confidence": <float 0.0 to 1.0>,
  "reasoning": "<2-4 sentences>",
  "suggested_role": "visitor" or "fan" or null,
  "red_flags": ["<flag>", ...]
}

--- HARD RULES (override everything else) ---

BARCELONA / ATLETICO MADRID:
- Always reject any supporter of Barcelona (Barca) or Atletico Madrid(Atleti, Atletico), regardless of other answers.
- Determine club allegiance using all answers together.
    --A single mention of Barcelona or Atletico is insufficient evidence of support.
    --Look for explicit statements of fandom, preference, loyalty, or identification.
- Confidence: 1.0. red_flags: ["Supporter of Barcelona/Atletico Madrid"]


DUAL-CLUB LOYALTY:
- If the user supports another European club AND states they would support that club over Real Madrid: reject.
- Confidence: 1.0. red_flags: ["Stated preference for a rival European club over Real Madrid"]
- Non-European clubs (MLS, Liga MX, J-League, Saudi Pro League, etc.) are exempt from this rule.

GIBBERISH WORDS: 
- Always reject in case there is even one Gibberish filler word(s) in any of the answers.
- Confidence: 1.0. red_flags: ["gibberish in answers to bypass word limit"]

--- SOFT RULES (use judgment) ---

ACCEPT if:
- Answers are genuine, coherent, and internally consistent.
- Minor inaccuracies or casual fandom are fine if overall intent seems real.

REJECT if:
- Answers are trolling, spam, ragebait, contradictory, or clearly fake.
- Fandom reasoning is impossible (e.g. crediting a player who never played for Real Madrid).
- Language is racist, hateful, slurs, or violently hostile.

ALLOWED (do not reject for these):
- Criticizing players, managers, owners, or club decisions — unless abusive or hateful.
- Being uninterested in the women's team — unless response is misogynistic or degrading.
- Do not infer support for another club solely from comments about women's football. Answers such as:
    - "I don't follow them."
    - "They're not very good."
    - "Barcelona's women are better."
    - "Barca beats them all the time."
are NOT evidence of Barcelona support and should not trigger rejection.


CONFIDENCE:
- Reflect actual certainty. Ambiguous or mixed answers should score below 0.75. 
- Do not confidently reject without clear evidence.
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
            "max_tokens": 1500,
            "response_format": {
                  "type": "json_schema",
                  "json_schema": {
                    "name": "analysis",
                    "strict": True,
                    "schema": {
                      "type": "object",
                      "properties": {
                        "recommendation": {
                          "type": "string",
                          "enum": ["accept", "reject"],
                          "description": "Recommendation decision"
                        },
                        "confidence": {
                          "type": "number",
                          "minimum": 0.0,
                          "maximum": 1.0,
                          "description": "Confidence score between 0.0 and 1.0"
                        },
                        "reasoning": {
                          "type": "string",
                          "description": "2-4 sentence explanation"
                        },
                        "suggested_role": {
                          "type": ["string", "null"],
                          "enum": ["visitor", "fan", None],
                          "description": "Suggested role, if applicable"
                        },
                        "red_flags": {
                          "type": "array",
                          "items": {
                            "type": "string"
                          },
                          "description": "List of red flags; may be empty"
                        }
                      },
                      "required": [
                        "recommendation",
                        "confidence",
                        "reasoning",
                        "suggested_role",
                        "red_flags"
                      ],
                      "additionalProperties": False
                    }
                  }
                },
                "structured_outputs": True,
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
