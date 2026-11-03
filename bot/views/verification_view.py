"""
VerificationView — persistent view with Visitor / Fan buttons.

Registered once in setup_hook() so button interactions survive restarts.
custom_ids must remain stable strings.
"""
from __future__ import annotations
import asyncio
from datetime import timedelta
import math
from typing import Optional

import discord

from db.guild_config_repo import GuildConfigRepository
from db.models import GuildConfig, VerificationType
from db.verification_repo import VerificationRepository
from services.review_service import ReviewService
from services.verification_service import VerificationService
from ai.openrouter_client import OpenRouterClient
from utils.logger import get_logger

log = get_logger(__name__)

VISITOR_BTN_ID = "verify_visitor_btn"
FAN_BTN_ID = "verify_fan_btn"
PENA_BTN_ID = "verify_pena_btn"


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
        include_pena: bool = True,
    ) -> None:
        super().__init__(timeout=None)
        # The startup-registered view keeps every button so clicks on any posted
        # message still route; only the posted message omits Peña when disabled.
        if not include_pena:
            self.remove_item(self.pena_button)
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

    @discord.ui.button(
        label="Peña Invite",
        style=discord.ButtonStyle.secondary,
        emoji="🎟️",
        custom_id=PENA_BTN_ID,
    )
    async def pena_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await self._handle_pena(interaction)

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

        config, existing = await asyncio.gather(
            self._guild_config_repo.get(guild_id),
            self._verification_repo.get_pending(user_id, guild_id),
        )

        if not await self._check_account_age(interaction, user, config):
            return

        # Pending check before opening modal — saves a wasted interaction
        if existing:
            await interaction.response.send_message(
                "⏳ You already have a pending verification. "
                "Please wait for the mod team to review it.",
                ephemeral=True,
            )
            return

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
            user_id=user_id,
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

        config, existing = await asyncio.gather(
            self._guild_config_repo.get(guild_id),
            self._verification_repo.get_pending(user_id, guild_id),
        )

        if not await self._check_account_age(interaction, user, config):
            return

        if existing:
            await interaction.response.send_message(
                "⏳ You already have a pending verification. "
                "Please wait for the mod team to review it.",
                ephemeral=True,
            )
            return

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

    ############### peña invite link
    async def _handle_pena(self, interaction: discord.Interaction) -> None:
        from bot.modals.pena_modal import PenaInviteModal

        guild = interaction.guild
        user = interaction.user

        if guild is None or not isinstance(user, discord.Member):
            await interaction.response.send_message(
                "This can only be used inside the server.", ephemeral=True
            )
            return

        guild_id = str(guild.id)
        user_id = str(user.id)

        config = await self._guild_config_repo.get(guild_id)

        # Gate must be checked before anything else — disabled means unusable
        # for everyone, regardless of account age or pending status.
        if not config.pena_section_enabled:
            await interaction.response.send_message(
                "This verification option isn't available right now.", ephemeral=True
            )
            return

        if not await self._check_account_age(interaction, user, config):
            return

        existing = await self._verification_repo.get_pending(user_id, guild_id)
        if existing:
            await interaction.response.send_message(
                "⏳ You already have a pending verification. "
                "Please wait for the mod team to review it.",
                ephemeral=True,
            )
            return

        if not config.pena_links or not config.pena_role_ids:
            await interaction.response.send_message(
                "⚠️ Peña verification is not set up yet. Contact an admin.",
                ephemeral=True,
            )
            return

        modal = PenaInviteModal(
            config=config,
            verification_service=self._verification_service,
            review_service=self._review_service,
        )
        await interaction.response.send_modal(modal)
        log.info("Peña modal opened: user=%s guild=%s", user_id, guild_id)

    async def _check_account_age(
        self,
        interaction: discord.Interaction,
        user: discord.Member,
        config: GuildConfig,
    ) -> bool:
        minimum_days = config.min_account_age_days
        if minimum_days <= 0:
            return True

        eligible_at = user.created_at + timedelta(days=minimum_days)
        remaining_seconds = (eligible_at - discord.utils.utcnow()).total_seconds()
        if remaining_seconds <= 0:
            return True

        remaining_days = max(1, math.ceil(remaining_seconds / 86400))
        day_label = "day" if remaining_days == 1 else "days"
        await interaction.response.send_message(
            "Your Discord account is too new to apply for verification. "
            f"Please wait **{remaining_days} more {day_label}** and try again.",
            ephemeral=True,
        )
        log.info(
            "Verification blocked by account age: user=%s guild=%s minimum_days=%s remaining_days=%s",
            user.id,
            interaction.guild_id,
            minimum_days,
            remaining_days,
        )
        return False


    async def on_error(
        self,
        interaction: discord.Interaction,
        error: Exception,
        item: discord.ui.Item,
    ) -> None:
        log.error(
            "VerificationView error for user=%s item=%s: %s",
            interaction.user.id, item, error, exc_info=True,
        )
        msg = "Something went wrong. Please try again."
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)

    #### adding older option as well
    def _make_review_view(self, verification, config) -> discord.ui.View:
        from bot.views.review_view import ReviewView
        return ReviewView(
            verification=verification,
            review_service=self._review_service,
            openrouter_client=self._openrouter,
            verification_repo=self._verification_repo,
            config=config,
            verification_service=self._verification_service,
        )

    
