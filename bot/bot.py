"""
VerificationBot — main bot class.

All services and repos are initialised here and shared
across cogs and views as bot attributes.
"""
from __future__ import annotations

import discord
from discord.ext import commands

from ai.openrouter_client import OpenRouterClient
from config import settings
from db.guild_config_repo import GuildConfigRepository
from db.mongo_client import close_db, init_db
from db.verification_repo import VerificationRepository
from services.review_service import ReviewService
from services.verification_service import VerificationService
from utils.logger import get_logger

log = get_logger(__name__)

COGS = [
    "bot.cogs.setup_cog",
    "bot.cogs.review_cog",
    "bot.cogs.debug_cog",
]

INTENTS = discord.Intents.default()


class VerificationBot(commands.Bot):
    def __init__(self) -> None:
        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=INTENTS,
            help_command=None,
        )
        # Declared here for type checkers; set in setup_hook
        self.guild_config_repo: GuildConfigRepository
        self.verification_repo: VerificationRepository
        self.verification_service: VerificationService
        self.review_service: ReviewService
        self.openrouter_client: OpenRouterClient

    def make_verification_view(self, include_pena: bool = True) -> discord.ui.View:
        """Build a VerificationView with live deps (e.g. for /setup_verification)."""
        from bot.views.verification_view import VerificationView

        return VerificationView(
            guild_config_repo=self.guild_config_repo,
            verification_repo=self.verification_repo,
            verification_service=self.verification_service,
            review_service=self.review_service,
            openrouter_client=self.openrouter_client,
            include_pena=include_pena,
        )

    async def setup_hook(self) -> None:
        """Async initialisation — called once before gateway connection."""

        # 1. Database
        db = await init_db()
        self.guild_config_repo = GuildConfigRepository(db)
        self.verification_repo = VerificationRepository(db)


        self.openrouter_client = OpenRouterClient()

        # 2. Services
        self.verification_service = VerificationService(repo=self.verification_repo)
        self.review_service = ReviewService(
            verification_repo=self.verification_repo,
            guild_config_repo=self.guild_config_repo,
            openrouter_client=self.openrouter_client,   # for auto mode

        )

        # 3. AI client
        # self.openrouter_client = OpenRouterClient()

        # 4. Register persistent verification view so buttons survive restarts.
        #    We pass dummy deps — discord.py only uses the custom_ids from this
        #    registration; actual deps are injected when a real interaction fires.
        self.add_view(self.make_verification_view())

        # 5. Load cogs
        for cog in COGS:
            try:
                await self.load_extension(cog)
                log.info("Loaded cog: %s", cog)
            except Exception as exc:
                log.error("Failed to load cog %s: %s", cog, exc, exc_info=True)

        # 6. Sync slash commands
        if settings.GUILD_ID:

            ### dev sync adjustments -- guild id from env will sync commands instantly, gloabal sync can take hours

            guild_obj = discord.Object(id=settings.GUILD_ID)
            self.tree.copy_global_to(guild=guild_obj)
            await self.tree.sync(guild=guild_obj)
            log.info("Slash commands synced to guild %s", settings.GUILD_ID)
        else:
            await self.tree.sync()
            log.info("Slash commands synced globally")

    async def on_ready(self) -> None:
        assert self.user is not None
        log.info("Bot ready: %s (ID: %s)", self.user, self.user.id)

    async def close(self) -> None:
        await self.openrouter_client.close()
        await close_db()
        await super().close()
        log.info("Bot shut down cleanly.")
