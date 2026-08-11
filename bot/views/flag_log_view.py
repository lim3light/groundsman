"""
FlagBypassView — attached to the "Content Filter — Submission Blocked" log embed.

Lets a mod push a false-positive submission through (e.g. a slur substring
inside an unrelated username/nickname) as if the content filter had never
fired, without the user needing to resubmit.

Non-persistent: holds the user's raw answers in memory, so it does not
survive a bot restart (same tradeoff as ReviewView / ResubmitView).
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Callable, List

import discord

from db.models import GuildConfig, QuestionAnswer, VerificationType
from utils.logger import get_logger

if TYPE_CHECKING:
    from services.verification_service import VerificationService
    from services.review_service import ReviewService

log = get_logger(__name__)


class FlagBypassView(discord.ui.View):
    def __init__(
        self,
        member_id: int,
        verification_type: VerificationType,
        raw_answers: List[str],
        pre_answers: List[QuestionAnswer],
        modal_questions: List[str],
        config: GuildConfig,
        verification_service: VerificationService,
        review_service: ReviewService,
        review_view_factory: Callable,
    ) -> None:
        super().__init__(timeout=None)
        self._member_id = member_id
        self._verification_type = verification_type
        self._raw_answers = raw_answers
        self._pre_answers = pre_answers
        self._modal_questions = modal_questions
        self._config = config
        self._verification_service = verification_service
        self._review_service = review_service
        self._review_view_factory = review_view_factory

    @discord.ui.button(label="Allow & Submit", style=discord.ButtonStyle.success, emoji="✅")
    async def allow_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await interaction.response.defer(thinking=True)

        guild = interaction.guild
        mod = interaction.user
        if guild is None:
            await interaction.followup.send("Could not determine guild context.", ephemeral=True)
            return

        member = guild.get_member(self._member_id)
        if member is None:
            try:
                member = await guild.fetch_member(self._member_id)
            except discord.NotFound:
                member = None
        if member is None:
            await interaction.followup.send(
                "That user is no longer in the server — cannot submit on their behalf.",
                ephemeral=True,
            )
            return

        success, error_msg, verification, previous_verification, _ = await self._verification_service.submit(
            guild=guild,
            user=member,
            verification_type=self._verification_type,
            raw_answers=self._raw_answers,
            config=self._config,
            pre_answers=self._pre_answers,
            modal_questions=self._modal_questions,
            bypass_filter=True,
        )

        if not success:
            await interaction.followup.send(
                f"Could not submit on behalf of {member.mention}: {error_msg}",
                ephemeral=True,
            )
            return

        review_view = self._review_view_factory(verification, self._config)
        thread = await self._review_service.create_review_thread(
            guild=guild,
            verification=verification,
            previous_verification=previous_verification,
            config=self._config,
            review_view=review_view,
        )

        self.stop()
        for item in self.children:
            item.disabled = True  # type: ignore[attr-defined]
        await interaction.message.edit(view=self)

        await self._review_service.post_bypass_notice(guild=guild, member=member, config=self._config)

        thread_note = f" — thread: {thread.mention}" if thread else " (thread creation failed — check logs)"
        await interaction.followup.send(
            f"Allowed by {mod.mention} — submitted on behalf of {member.mention}{thread_note}",
        )
        log.info(
            "Flag bypass: user=%s guild=%s allowed_by=%s",
            member.id, guild.id, mod,
        )

    async def on_error(
        self,
        interaction: discord.Interaction,
        error: Exception,
        item: discord.ui.Item,
    ) -> None:
        log.error(
            "FlagBypassView error for user=%s item=%s: %s",
            interaction.user.id, item, error, exc_info=True,
        )
        msg = "Something went wrong. Please try again."
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)
