from typing import Optional

from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase
from config import settings
from utils.logger import get_logger

log = get_logger(__name__)

_client: Optional[AsyncIOMotorClient] = None
_db: Optional[AsyncIOMotorDatabase] = None


async def init_db() -> AsyncIOMotorDatabase:
    """Initialise the Motor client and ensure indexes exist."""
    global _client, _db

    _client = AsyncIOMotorClient(settings.MONGO_URI)
    _db = _client[settings.MONGO_DB_NAME]

    await _ensure_indexes(_db)
    log.info("MongoDB connected: db=%s", settings.MONGO_DB_NAME)
    return _db


async def get_db() -> AsyncIOMotorDatabase:
    if _db is None:
        raise RuntimeError("DB not initialised. Call init_db() first.")
    return _db


async def close_db() -> None:
    if _client:
        _client.close()
        log.info("MongoDB connection closed.")


async def _ensure_indexes(db: AsyncIOMotorDatabase) -> None:
    """Create indexes once on startup. Safe to call repeatedly."""
    # Prevent duplicate pending submissions per user per guild
    await db.verifications.create_index(
        [("user_id", 1), ("guild_id", 1), ("status", 1)],
        name="user_guild_status",
    )
    # Fast lookups by thread_id (for review interactions)
    await db.verifications.create_index(
        [("thread_id", 1)],
        name="thread_id",
        sparse=True,
    )
    # Guild config unique per guild
    await db.guild_config.create_index(
        [("guild_id", 1)],
        name="guild_id",
        unique=True,
    )
    log.debug("MongoDB indexes verified.")
