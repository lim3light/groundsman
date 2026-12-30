from __future__ import annotations

from typing import List, Optional

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Discord — accept common .env key names (see env.example)
    DISCORD_TOKEN: str = Field(
        validation_alias=AliasChoices(
            "DISCORD_TOKEN",
            "DISCORD_BOT_TOKEN",
            "discord_bot_token",
        ),
    )

    # MongoDB
    MONGO_URI: str = "mongodb://localhost:27017"
    MONGO_DB_NAME: str = "verificationbot"

    # OpenRouter
    OPENROUTER_API_KEY: str = Field(
        validation_alias=AliasChoices(
            "OPENROUTER_API_KEY",
            "openrouter_api_key",
        ),
    )
    OPENROUTER_MODEL: str = "z-ai/glm-5.3:free"
    OPENROUTER_VISION_MODEL: str = "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free"
    OPENROUTER_BACKUP_MODEL: str = "nvidia/nemotron-3.5-super-vl:free"  # used after a 404/429/502/503; must accept images
    OPENROUTER_BASE_URL: str = "https://openrouter.ai/api/v1"
    OPENROUTER_TIMEOUT: int = 120  # seconds
    OPENROUTER_MAX_ATTEMPTS: int = 3

    
    
    # Optional: ### dev setup
    ### will see faster dev changes

    GUILD_ID: Optional[int] = None
    OWNER_ID: str = ""  # legacy var name, still honoured — accepts one ID or a comma-separated list
    OWNER_IDS: str = ""  # comma-separated, e.g. "123456789012345678,234567890123456789"

    @property
    def owner_ids(self) -> List[int]:
        raw = f"{self.OWNER_ID},{self.OWNER_IDS}"
        seen: List[int] = []
        for part in raw.split(","):
            part = part.strip()
            if not part:
                continue
            owner_id = int(part)
            if owner_id not in seen:
                seen.append(owner_id)
        return seen


settings = Settings()

# Default questions — used when guild_config has none set yet.
# Admins can override via /configure questions command.
DEFAULT_VISITOR_QUESTIONS: List[str] = [
    "How did you find this server?",
    "What brings you here today?",
    "Tell us a bit about yourself.",
    "Have you read and agreed to the server rules? (yes/no + brief reason)",
    "What are your expectations from this community?",
]

DEFAULT_FAN_QUESTIONS: List[str] = [
    "How long have you been a fan and what got you into it?",
    "What is your favourite memory or moment related to your fandom?",
    "How did you find this server?",
    "What do you hope to contribute to this community?",
    "Is there anything else you'd like the mods to know about you?",
]

WORD_MIN: int = 5
WORD_MAX: int = 60

