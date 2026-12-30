import asyncio
import json
from typing import List, Optional, Tuple

import httpx
from config import settings
from db.models import LLMAnalysis, QuestionAnswer, RejectionCategory, VerificationType
from utils.logger import get_logger

log = get_logger(__name__)



# JSON schema that the LLM must return
ANALYSIS_SCHEMA = {
    "recommendation": "accept | reject",
    "confidence": "float between 0.0 and 1.0",
    "reasoning": "2-4 sentence explanation",
    "suggested_role": "visitor | fan | null",
    "rejection_category": "misogyny | racism | violence | other | null",
    "red_flags": "list of strings, can be empty",
}

_REJECTION_CATEGORY_RULES = """
REJECTION CATEGORY:
- When recommendation is "reject", set rejection_category to the most severe matching reason:
  - "misogyny": sexist, misogynistic, or degrading language about women.
  - "racism": racist language, racial or ethnic slurs, or hate based on race/ethnicity/nationality.
  - "violence": death threats, threats of harm, or violently hostile language.
  - "other": any other rejection reason (rival club, gibberish, trolling, spam, etc.).
- Only use misogyny/racism/violence when the answers themselves contain it — not for rival-club support or low effort.
- When recommendation is "accept", rejection_category must be null.
"""




_IMAGE_RULES_VISITOR = """
PROFILE IMAGES (avatar / banner):
- You may receive the user's avatar and/or banner images. Analyze them if present.
- Flag visible rival club logos, crests, kits, or player images in red_flags (e.g. "Avatar shows Barcelona crest").
- For VISITOR path: do not auto-reject solely based on imagery — flag it and lower confidence.
- If no rival imagery is detected, do not mention the images at all.
"""

_IMAGE_RULES_FAN = """
PROFILE IMAGES (avatar / banner):
- You may receive the user's avatar and/or banner images. Analyze them if present.
- Barcelona or Atletico Madrid imagery (crest, kit, colors, player) → hard reject.
  Confidence: 1.0. red_flags: ["Barcelona/Atletico imagery in avatar or banner"]
- Other rival European club imagery → flag in red_flags and lower confidence below 0.75.
- If no rival imagery is detected, do not mention the images at all.
"""

SYSTEM_PROMPT_VISITOR = """You are a Discord server moderation assistant.
Your task is to analyze a user's verification answers and decide whether they should be accepted or rejected.

You MUST respond with ONLY a valid JSON object — no markdown, no explanation outside the JSON.

Hard Rules:
GIBBERISH WORDS:
- Always reject in case there is even one Gibberish filler word(s) in any of the answers.
- Confidence: 1.0. red_flags: ["gibberish in answers to bypass word limit"]
- Gen Z lingo, slang is not to be considered gibberish. Use judgment to distinguish between playful language and nonsense.
- Example of gen Z lingo are - ["rizz", "w", "l", "cap", "no cap", "mid", "ate", "slay", "delulu", "lowkey", "highkey", "cooked", "cooking", "let him cook", "touch grass", "npc", "aura", "aura farming", "sigma", "bet", "iykyk", "main character", "it's giving", "bussin", "cringe", "glow up", "drip", "mog", "mogging", "looksmaxxing", "unc", "chopped", "chat", "goated", "based"] etc.

""" + _IMAGE_RULES_VISITOR + """
Guidelines:
- Reject if answers are gibberish, evasive, or show intent to spam/troll
- Accept if answers are genuine, coherent, and meet community expectations
- Visitors may support any football club — this is not a rejection criterion
- red_flags should list specific concerns if rejecting, or be empty [] if accepting
- Be concise — mods will read your reasoning

CONFIDENCE:
- Reflect actual certainty. Ambiguous or mixed answers should score below 0.75.
""" + _REJECTION_CATEGORY_RULES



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

# {
#   "recommendation": "accept" or "reject",
#   "confidence": <float 0.0 to 1.0>,
#   "reasoning": "<2-4 sentences>",
#   "suggested_role": "visitor" or "fan" or null,
#   "red_flags": ["<flag>", ...]
# }


SYSTEM_PROMPT_FAN = """You are a moderation assistant for a Real Madrid fan Discord server.
""" + _IMAGE_RULES_FAN + """

Analyze the user's verification answers and return ONLY a valid JSON object — no markdown, no text outside JSON.

--- HARD RULES (override everything else) ---

BARCELONA / ATLETICO MADRID:
- Always reject any supporter of Barcelona (Barca) or Atletico Madrid(Atleti, Atletico), regardless of other answers.
- Determine club allegiance using all answers together.
    --A single mention of Barcelona or Atletico is insufficient evidence of support.
    --Look for explicit statements of fandom, preference, loyalty, or identification.
- Confidence: 1.0. red_flags: ["Supporter of Barcelona/Atletico Madrid"]

DUAL-CLUB LOYALTY:
- If the user supports another European club AND states they would support that club over Real Madrid: reject.
- If the user answers that they support multiple European clubs (more than 2 or 3) from the Top 5 leagues (La Liga, Premier League, Bundesliga, Serie A, Ligue 1) other than Real Madrid, reject.
- Confidence: 1.0. red_flags: ["Stated preference for a rival European club over Real Madrid"]
- Non-European clubs (MLS, Liga MX, J-League, Saudi Pro League, etc.) are exempt from this rule.

GIBBERISH WORDS: 
- Always reject in case there is even one Gibberish filler word(s) in any of the answers.
- Confidence: 1.0. red_flags: ["gibberish in answers to bypass word limit"]
- Gen Z lingo, slang is not to be considered gibberish. Use judgment to distinguish between playful language and nonsense. 
- Example of gen Z lingo are - ["rizz", "w", "l", "golazo", "cap", "no cap", "mid", "ate", "slay", "delulu", "lowkey", "highkey", "cooked", "cooking", "let him cook", "touch grass", "npc", "aura", "aura farming", "sigma", "bet", "iykyk", "main character", "it's giving", "bussin", "cringe", "glow up", "drip", "mog", "mogging", "looksmaxxing", "unc", "chopped", "chat", "goated", "based"] etc.
- 9248 is not a random number, it refers to the Sergio Ramos goal from 2014 Champions League final.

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
""" + _REJECTION_CATEGORY_RULES







def _apply_extra_context(system_prompt: str, extra_context: Optional[str]) -> str:
    if not extra_context:
        return system_prompt
    return (
        f"{system_prompt}\n\n"
        "--- SERVER-PROVIDED CONTEXT (background info from the mods — use it to fill in "
        "knowledge gaps such as recent transfers or events, but it does not override the "
        "hard rules above) Only used to judge answers---\n"
        f"{extra_context}\n"
    )


def _build_user_prompt(
    verification_type: VerificationType,
    answers: List[QuestionAnswer],
    clan_tag: Optional[str] = None,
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
    if clan_tag:
        lines.append(f"User's Discord server tag: {clan_tag}")
        lines.append("")
    return "\n".join(lines)


def _parse_and_validate(raw: str) -> LLMAnalysis:
    """
    Parse raw LLM text → LLMAnalysis.
    Raises ValueError if the output is structurally invalid.
    """
    # Strip markdown code fences if the model wrapped its output
    # clean = raw.strip()
    # if clean.startswith("```"):
    #     clean = clean.split("```")[1]
    #     if clean.startswith("json"):
    #         clean = clean[4:]
    # clean = clean.strip()

    
    data = json.loads(raw)  ###
    # print(data)

    
    recommendation = data.get("recommendation", "").lower()
    if recommendation not in ("accept", "reject"):
        raise ValueError(f"Invalid recommendation: {recommendation!r}")

    confidence = float(data.get("confidence", 0))
    if not 0.0 <= confidence <= 1.0:
        raise ValueError(f"Confidence out of range: {confidence}")

    suggested_role = data.get("suggested_role")
    if suggested_role not in (None, "visitor", "fan"):
        suggested_role = None  # coerce unknown values rather than hard-failing

    rejection_category: Optional[RejectionCategory] = None
    if recommendation == "reject":
        try:
            rejection_category = RejectionCategory(str(data.get("rejection_category", "")).lower())
        except ValueError:
            rejection_category = RejectionCategory.OTHER  # missing/unknown on a reject

    return LLMAnalysis(
        recommendation=recommendation,
        confidence=confidence,
        reasoning=str(data.get("reasoning", ""))[:1000],  # truncate safety
        suggested_role=suggested_role,
        rejection_category=rejection_category,
        red_flags=[str(f) for f in data.get("red_flags", [])],
        raw_response=raw,
    )


# Rate limited, model missing, or provider down: another model may still work
_BACKUP_STATUSES = {404, 429, 502, 503}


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
        # wrap on read: the key list may have shrunk since the counter was stored
        idx = self._counters.get(guild_id, 0) % len(guild_keys)
        self._counters[guild_id] = (idx + 1) % len(guild_keys)
        return guild_keys[idx], f"guild_key_{idx + 1}"


    async def analyze_verification(
        self,
        verification_type: VerificationType,
        answers: List[QuestionAnswer],
        guild_id: str = "",
        guild_keys: Optional[List[str]] = None,
        image_urls: Optional[List[str]] = None,
        clan_tag: Optional[str] = None,
        model: Optional[str] = None,
        vision_model: Optional[str] = None,
        backup_model: Optional[str] = None,
        extra_context: Optional[str] = None,
    ) -> LLMAnalysis:
        """
        Send verification answers to the LLM and return a structured analysis.
        Retries transient/parse failures (rotating keys), switching to
        the backup model after a 404/429/502/503; fails fast on
        timeout/connection errors. Raises RuntimeError when exhausted.
        When image_urls are provided, uses the vision model with multimodal content.
        `model`/`vision_model`/`backup_model` override the env defaults (per-guild config).
        `extra_context` is per-guild free text (GuildConfig.extra_context) appended
        to the system prompt — used to fill in knowledge the model's training
        cutoff predates (transfers, recent events, etc).
        """
        user_prompt = _build_user_prompt(verification_type, answers, clan_tag)
        system_prompt = _apply_extra_context(
            SYSTEM_PROMPT_FAN if verification_type == VerificationType.FAN else SYSTEM_PROMPT_VISITOR,
            extra_context,
        )

        if image_urls:
            user_content: List = [{"type": "text", "text": user_prompt}]
            for url in image_urls:
                user_content.append({"type": "image_url", "image_url": {"url": url}})
            model = vision_model or settings.OPENROUTER_VISION_MODEL
        else:
            user_content = user_prompt
            model = model or settings.OPENROUTER_MODEL

        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            "max_tokens": 3000,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "analysis",
                    "strict": True,
                    "schema": {
                        "type": "object",
                        "properties": {
                            "recommendation": {"type": "string", "enum": ["accept", "reject"]},
                            "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
                            "reasoning": {"type": "string"},
                            "suggested_role": {"type": ["string", "null"], "enum": ["visitor", "fan", None]},
                            "rejection_category": {
                                "type": ["string", "null"],
                                "enum": [c.value for c in RejectionCategory] + [None],
                            },
                            "red_flags": {"type": "array", "items": {"type": "string"}},
                        },
                        "required": ["recommendation", "confidence", "reasoning", "suggested_role", "rejection_category", "red_flags"],
                        "additionalProperties": False,
                    },
                },
            },
        }

        last_error: str = "unknown error"
        model_unavailable = False
        backup_model = backup_model or settings.OPENROUTER_BACKUP_MODEL
        max_attempts = settings.OPENROUTER_MAX_ATTEMPTS

        for attempt in range(1, max_attempts + 1):
            key, key_label = self._pick_key(guild_id, guild_keys or [])
            log.debug(
                "Calling OpenRouter: model=%s type=%s guild=%s key=%s attempt=%d/%d images=%d",
                payload["model"], verification_type.value, guild_id,
                key_label, attempt, max_attempts, len(image_urls) if image_urls else 0,
            )

            try:
                response = await asyncio.wait_for(
                    self._http.post(
                        "/chat/completions",
                        json=payload,
                        headers={"Authorization": f"Bearer {key}"},
                    ),
                    timeout=settings.OPENROUTER_TIMEOUT,
                )
            except asyncio.TimeoutError:
                log.error("OpenRouter timed out after %ds", settings.OPENROUTER_TIMEOUT)
                raise RuntimeError("AI analysis timed out. Please use manual review.")
            except httpx.RequestError as exc:
                log.error("OpenRouter request error: %s", exc)
                raise RuntimeError("Could not reach AI service. Please use manual review.")

            model_unavailable = response.status_code in _BACKUP_STATUSES
            if model_unavailable:
                last_error = f"{response.status_code} from {payload['model']}: {response.text[:500]}"
                log.warning("OpenRouter %d on model=%s key=%s (attempt %d/%d), next model=%s: %s",
                            response.status_code, payload["model"], key_label, attempt, max_attempts,
                            backup_model, response.text[:500])
                # Free models share one provider pool, so another key alone rarely helps
                payload["model"] = backup_model
                await asyncio.sleep(0.5 * attempt)
                continue
            try:
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                log.error("OpenRouter HTTP error: status=%d model=%s key=%s: %s",
                          exc.response.status_code, payload["model"], key_label, exc.response.text)
                # Shown in Discord: keep provider details in the log only
                raise RuntimeError("AI service is unavailable right now.")

            data = response.json()
            if "choices" not in data:
                last_error = f"no choices: {data.get('error')!r}"
                log.warning("No choices (attempt %d/%d): %r", attempt, max_attempts, data.get("error"))
                continue

            choice = data["choices"][0]
            raw_content = choice.get("message", {}).get("content")
            if not raw_content:
                last_error = f"empty content (finish_reason={choice.get('finish_reason')})"
                log.warning("Empty content (attempt %d/%d): finish_reason=%s",
                            attempt, max_attempts, choice.get("finish_reason"))
                continue

            try:
                analysis = _parse_and_validate(raw_content)
            except (json.JSONDecodeError, ValueError, KeyError) as exc:
                last_error = f"parse/validation: {exc}"
                log.warning("Parse failed (attempt %d/%d): %s | raw=%r",
                            attempt, max_attempts, exc, raw_content)
                continue

            log.info("LLM analysis complete: model=%s recommendation=%s confidence=%.2f (attempt %d)",
                     payload["model"], analysis.recommendation, analysis.confidence, attempt)
            return analysis

        log.error("OpenRouter exhausted %d attempts: %s", max_attempts, last_error)
        if model_unavailable:
            raise RuntimeError("AI service is unavailable right now.")
        raise RuntimeError("AI returned an unreadable response. Please use manual review.")



    async def close(self) -> None:
        await self._http.aclose()
