from datetime import datetime
from typing import Optional

from motor.motor_asyncio import AsyncIOMotorDatabase

from config import (
    DEFAULT_FAN_QUESTIONS,
    DEFAULT_VISITOR_QUESTIONS,
    WORD_MAX,
    WORD_MIN,
)
from db.models import GuildConfig
from utils.logger import get_logger

log = get_logger(__name__)


class GuildConfigRepository:
    def __init__(self, db: AsyncIOMotorDatabase) -> None:
        self._col = db.guild_config

    async def get(self, guild_id: str) -> GuildConfig:
        """
        Fetch guild config. Returns a default config (not saved) if not found.
        Callers that mutate config must call upsert() explicitly.
        """
        doc = await self._col.find_one({"guild_id": guild_id})
        if doc is None:
            log.debug("No guild_config found for guild=%s, returning defaults", guild_id)
            return GuildConfig(
                guild_id=guild_id,
                visitor_questions=DEFAULT_VISITOR_QUESTIONS,
                fan_questions=DEFAULT_FAN_QUESTIONS,
                word_min=WORD_MIN,
                word_max=WORD_MAX,
            )
        doc.pop("_id", None)
        return GuildConfig(**doc)

    async def upsert(self, config: GuildConfig) -> None:
        """Insert or replace the guild config document."""
        config.updated_at = datetime.utcnow()
        payload = config.model_dump()
        await self._col.update_one(
            {"guild_id": config.guild_id},
            {"$set": payload},
            upsert=True,
        )
        log.debug("Guild config upserted for guild=%s", config.guild_id)

    async def set_field(self, guild_id: str, field: str, value) -> None:
        """Patch a single field without loading the full document."""
        await self._col.update_one(
            {"guild_id": guild_id},
            {
                "$set": {field: value, "updated_at": datetime.utcnow()},
                "$setOnInsert": {"guild_id": guild_id, "created_at": datetime.utcnow()},
            },
            upsert=True,
        )
        log.debug("Guild config field '%s' updated for guild=%s", field, guild_id)

    async def set_verification_message_id(
        self, guild_id: str, message_id: str
    ) -> None:
        await self.set_field(guild_id, "verification_message_id", message_id)
