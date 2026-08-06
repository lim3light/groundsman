from __future__ import annotations

import math
from datetime import timedelta
from typing import TYPE_CHECKING

import discord

from db.models import GuildConfig, VerificationType
from utils.logger import get_logger

if TYPE_CHECKING:
    from services.verification_service import VerificationService
    from services.review_service import ReviewService
    from ai.openrouter_client import OpenRouterClient
    from db.verification_repo import VerificationRepository

log = get_logger(__name__)


class ResubmitView(discord.ui.View):
    """
    Attached to the resubmission notice in the public log channel.
    Only the target user can interact — routes them back to the
    appropriate verification modal without needing to find the verify channel.
    Non-persistent: survives until next bot restart.
    """

    def __init__(
        self,
        member_id: int,
        verification_type: VerificationType,
        config: GuildConfig,
        verification_service: VerificationService,
        review_service: ReviewService,
        verification_repo: VerificationRepository,
        openrouter_client: OpenRouterClient,
    ) -> None:
        super().__init__(timeout=None)
        self._member_id = member_id
        self._verification_type = verification_type
        self._config = config
        self._verification_service = verification_service
        self._review_service = review_service
        self._verification_repo = verification_repo
        self._openrouter = openrouter_client

    def _review_view_factory(self, verification, config) -> discord.ui.View:
        from bot.views.review_view import ReviewView
        return ReviewView(
            verification=verification,
            review_service=self._review_service,
            openrouter_client=self._openrouter,
            verification_repo=self._verification_repo,
            config=config,
            verification_service=self._verification_service,
        )

    @discord.ui.button(
        label="Verify Again",
        style=discord.ButtonStyle.primary,
        emoji="🔄",
    )
    async def verify_again_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if interaction.user.id != self._member_id:
            await interaction.response.send_message(
                "This button is only for the user it was sent to.",
                ephemeral=True,
            )
            return

        guild = interaction.guild
        user = interaction.user
        if guild is None or not isinstance(user, discord.Member):
            await interaction.response.send_message(
                "Must be used inside the server.", ephemeral=True
            )
            return

        min_days = self._config.min_account_age_days
        if min_days > 0:
            eligible_at = user.created_at + timedelta(days=min_days)
            remaining = (eligible_at - discord.utils.utcnow()).total_seconds()
            if remaining > 0:
                days_left = max(1, math.ceil(remaining / 86400))
                label = "day" if days_left == 1 else "days"
                await interaction.response.send_message(
                    f"Your account is too new. Please wait **{days_left} more {label}**.",
                    ephemeral=True,
                )
                return

        existing = await self._verification_repo.get_pending(str(user.id), str(guild.id))
        if existing:
            await interaction.response.send_message(
                "⏳ You already have a pending verification. Please wait for the mod team to review it.",
                ephemeral=True,
            )
            return

        if self._verification_type == VerificationType.VISITOR:
            from bot.modals.verification_modal import VerificationModal

            questions = self._config.visitor_questions
            if not questions:
                await interaction.response.send_message(
                    "⚠️ Verification questions are not set up yet. Contact an admin.",
                    ephemeral=True,
                )
                return
            modal = VerificationModal(
                verification_type=VerificationType.VISITOR,
                questions=questions,
                config=self._config,
                verification_service=self._verification_service,
                review_service=self._review_service,
                review_view_factory=self._review_view_factory,
                user_id=str(user.id),
            )
            await interaction.response.send_modal(modal)
        else:
            from bot.views.fan_pre_check_view import FanPreCheckView

            questions = self._config.fan_questions
            if not questions:
                await interaction.response.send_message(
                    "⚠️ Verification questions are not set up yet. Contact an admin.",
                    ephemeral=True,
                )
                return
            pre_check = FanPreCheckView(
                fan_questions=questions,
                config=self._config,
                verification_service=self._verification_service,
                review_service=self._review_service,
                review_view_factory=self._review_view_factory,
            )
            await interaction.response.send_message(
                f"## Madridista Verification\n{user.mention} Before we open the questions, one quick thing:\n\n"
                "**Do you support any other football club besides Real Madrid?**",
                view=pre_check,
                ephemeral=True,
            )

        log.info(
            "ResubmitView: user=%s type=%s opened verification flow",
            user.id, self._verification_type.value,
        )
