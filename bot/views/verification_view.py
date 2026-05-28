"""
VerificationView — persistent view with Visitor / Fan buttons.

Registered once in setup_hook() so button interactions survive restarts.
custom_ids must remain stable strings.
"""
from __future__ import annotations
from typing import Optional

import discord

from db.guild_config_repo import GuildConfigRepository
from db.models import VerificationType
from db.verification_repo import VerificationRepository
from services.review_service import ReviewService
from services.verification_service import VerificationService
from ai.openrouter_client import OpenRouterClient
from utils.logger import get_logger

log = get_logger(__name__)

VISITOR_BTN_ID = "verify_visitor_btn"
FAN_BTN_ID = "verify_fan_btn"


class VerificationView(discord.ui.View):
    """
    Persistent verification channel view. timeout=None means it never
    expires and survives bot restarts when registered via bot.add_view().
    """

    def __init__(
        self,
        guild_config_repo: GuildConfigRepository,
        verification_repo: VerificationRepository,
        verification_service: VerificationService,
        review_service: ReviewService,
        openrouter_client: OpenRouterClient,
    ) -> None:
        super().__init__(timeout=None)
        self._guild_config_repo = guild_config_repo
        self._verification_repo = verification_repo
        self._verification_service = verification_service
        self._review_service = review_service
        self._openrouter = openrouter_client

    @discord.ui.button(
        label="Verify as Visitor",
        style=discord.ButtonStyle.secondary,
        emoji="👤",
        custom_id=VISITOR_BTN_ID,
    )
    async def visitor_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await self._handle(interaction, VerificationType.VISITOR)

    @discord.ui.button(
        label="Verify as Madridista",
        style=discord.ButtonStyle.primary,
        emoji="⭐",
        custom_id=FAN_BTN_ID,
    )
    async def fan_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await self._handle_fan(interaction) ####
        # await self._handle(interaction, VerificationType.FAN)

    async def _handle(
        self,
        interaction: discord.Interaction,
        verification_type: VerificationType,
    ) -> None:
        from bot.modals.verification_modal import VerificationModal

        guild = interaction.guild
        user = interaction.user

        if guild is None or not isinstance(user, discord.Member):
            await interaction.response.send_message(
                "This can only be used inside the server.", ephemeral=True
            )
            return

        guild_id = str(guild.id)
        user_id = str(user.id)

        # Pending check before opening modal — saves a wasted interaction
        existing = await self._verification_repo.get_pending(user_id, guild_id)
        if existing:
            await interaction.response.send_message(
                "⏳ You already have a pending verification. "
                "Please wait for the mod team to review it.",
                ephemeral=True,
            )
            return

        config = await self._guild_config_repo.get(guild_id)

        questions = (
            config.visitor_questions
            if verification_type == VerificationType.VISITOR
            else config.fan_questions
        )

        if not questions:
            await interaction.response.send_message(
                "⚠️ Verification questions are not set up yet. Contact an admin.",
                ephemeral=True,
            )
            return

        modal = VerificationModal(
            verification_type=verification_type,
            questions=questions,
            config=config,
            verification_service=self._verification_service,
            review_service=self._review_service,
            review_view_factory=self._make_review_view,
        )
        await interaction.response.send_modal(modal)
        log.info(
            "Modal opened: user=%s guild=%s type=%s",
            user_id, guild_id, verification_type.value,
        )

    ############### new questionaire
    async def _handle_fan(self, interaction: discord.Interaction) -> None:
        from bot.views.fan_pre_check_view import FanPreCheckView

        guild = interaction.guild
        user = interaction.user

        if guild is None or not isinstance(user, discord.Member):
            await interaction.response.send_message(
                "This can only be used inside the server.", ephemeral=True
            )
            return

        guild_id = str(guild.id)
        user_id = str(user.id)

        existing = await self._verification_repo.get_pending(user_id, guild_id)
        if existing:
            await interaction.response.send_message(
                "⏳ You already have a pending verification. "
                "Please wait for the mod team to review it.",
                ephemeral=True,
            )
            return

        config = await self._guild_config_repo.get(guild_id)

        if not config.fan_questions:
            await interaction.response.send_message(
                "⚠️ Verification questions are not set up yet. Contact an admin.",
                ephemeral=True,
            )
            return

        pre_check_view = FanPreCheckView(
            fan_questions=config.fan_questions,
            config=config,
            verification_service=self._verification_service,
            review_service=self._review_service,
            review_view_factory=self._make_review_view,
        )

        await interaction.response.send_message(
            "## Madridista Verification\n"
            f"{user.mention} Before we open the questions, one quick thing:\n\n"
            "**Do you support any other football club besides Real Madrid?**",
            view=pre_check_view,
            ephemeral=True,
        )
        log.info("FanPreCheck sent: user=%s guild=%s", user_id, guild_id)


    #### adding older option as well
    def _make_review_view(self, verification, config) -> discord.ui.View:
        from bot.views.review_view import ReviewView
        return ReviewView(
            verification=verification,
            # previous_verification = previous_verification,
            review_service=self._review_service,
            openrouter_client=self._openrouter,
            verification_repo=self._verification_repo,
            config=config,
        )

    
