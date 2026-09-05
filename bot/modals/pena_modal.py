from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord.ui import Modal, TextInput

from db.models import QuestionAnswer, VerificationType
from utils.logger import get_logger

if TYPE_CHECKING:
    from db.models import GuildConfig
    from services.review_service import ReviewService
    from services.verification_service import VerificationService

log = get_logger(__name__)


def _normalize_link(link: str) -> str:
    return link.strip().rstrip("/").lower()


class PenaInviteModal(Modal):
    """Asks for a peña invite link and matches it against config.pena_links."""

    def __init__(
        self,
        config: GuildConfig,
        verification_service: VerificationService,
        review_service: ReviewService,
    ) -> None:
        super().__init__(title="Peña Invite Verification", timeout=600)
        self._config = config
        self._verification_service = verification_service
        self._review_service = review_service

        self._link_input = TextInput(
            label="Peña Invite Link",
            placeholder="Paste your peña's invite link",
            style=discord.TextStyle.short,
            required=True,
            max_length=200,
            custom_id="pena_link",
        )
        self.add_item(self._link_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)

        guild = interaction.guild
        user = interaction.user

        if guild is None or not isinstance(user, discord.Member):
            await interaction.followup.send(
                "This action must be performed inside a server.", ephemeral=True
            )
            return

        submitted = self._link_input.value
        normalized = _normalize_link(submitted)
        matched = next(
            (link for link in self._config.pena_links if _normalize_link(link) == normalized),
            None,
        )

        if matched is None:
            await interaction.followup.send(
                "That link wasn't recognized as a valid peña invite. "
                "Double-check it or contact a moderator.",
                ephemeral=True,
            )
            return

        success, error_msg, verification, _previous, _filter_result = await self._verification_service.submit(
            guild=guild,
            user=user,
            verification_type=VerificationType.FAN,
            raw_answers=[],
            config=self._config,
            pre_answers=[
                QuestionAnswer(question="Peña Invite Link", answer=matched, word_count=len(matched.split())),
            ],
            modal_questions=[],
            bypass_filter=True,
        )

        if not success:
            await interaction.followup.send(error_msg, ephemeral=True)
            return

        thread = await self._review_service.finalize_pena(
            guild=guild,
            verification=verification,
            config=self._config,
            matched_link=matched,
        )

        if thread is None:
            await interaction.followup.send(
                "Your link matched but we could not process your verification. "
                "Please contact a moderator directly.",
                ephemeral=True,
            )
            return

        await interaction.followup.send(
            "✅ Your peña invite link was verified — you've been accepted as a Madridista!",
            ephemeral=True,
        )
        log.info("Peña modal submitted: user=%s guild=%s link=%s", user.id, guild.id, matched)

    async def on_error(
        self, interaction: discord.Interaction, error: Exception
    ) -> None:
        log.error("PenaInviteModal error for user=%s: %s", interaction.user.id, error, exc_info=True)
        msg = "Something went wrong while submitting. Please try again."
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)
