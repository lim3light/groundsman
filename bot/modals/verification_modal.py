from __future__ import annotations

from typing import TYPE_CHECKING, Callable, List, Optional

import discord
from discord.ui import Modal, TextInput
import asyncio
from db.models import GuildConfig, QuestionAnswer, VerificationType

from services import review_service
from utils.logger import get_logger
from utils.features import AVATAR_BANNER_ANALYSIS, is_beta_enabled
from utils.profile import fetch_user_profile

if TYPE_CHECKING:
    from services.verification_service import VerificationService
    from services.review_service import ReviewService
    from db.models import Verification

log = get_logger(__name__)


def _make_text_input(question: str, index: int) -> TextInput:
    label = f"{question.upper()}"
    if len(label) > 42:
        label = label[:30] + "..."
    return TextInput(
        label=label,
        # placeholder="Min 5 words, max 60 words",
        placeholder=question,
        # placeholder="How long have you been a fan and what got you into it? He he ha ha, this is bullshit, smh, why only 45 character limit for lables",
        style=discord.TextStyle.paragraph,
        required=True,
        min_length=10,
        max_length=400,
        custom_id=f"answer_{index}",
    )


class VerificationModal(Modal):
    """
    Dynamically constructed modal for visitor or fan verification.
    Questions are loaded from GuildConfig at the time the button is clicked.

    review_view_factory builds the mod-thread controls (sync):
        (verification: Verification, config: GuildConfig) -> discord.ui.View
    """

    def __init__(
        self,
        verification_type: VerificationType,
        questions: List[str],
        config: GuildConfig,
        verification_service: VerificationService,
        review_service: ReviewService,
        review_view_factory: Callable[
                [Verification, Optional[Verification], GuildConfig],
                discord.ui.View,],
        pre_answers: Optional[List[QuestionAnswer]] = None, ####
        user_id: Optional[str] = None,
    ) -> None:
        label = (
            "Visitor Verification"
            if verification_type == VerificationType.VISITOR
            else "Madridista Verification"
        )
        super().__init__(title=label, timeout=600)

        self._verification_type = verification_type
        self._questions = questions
        self._config = config
        self._verification_service = verification_service
        self._review_service = review_service
        self._review_view_factory = review_view_factory
        self._pre_answers: List[QuestionAnswer] = pre_answers or [] ####
        self._user_id = user_id



        self._inputs: List[TextInput] = []
        for i, question in enumerate(questions[:5], start=1):
            inp = _make_text_input(question, i)
            self.add_item(inp)
            self._inputs.append(inp)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)

        guild = interaction.guild
        user = interaction.user

        if guild is None or not isinstance(user, discord.Member):
            await interaction.followup.send(
                "This action must be performed inside a server.", ephemeral=True
            )
            return

        raw_answers = [inp.value for inp in self._inputs]

        profile = None
        if is_beta_enabled(self._config, AVATAR_BANNER_ANALYSIS):
            profile = await fetch_user_profile(user, interaction.client)

        ### adding previous verification to store older records
        ### added filter result
        success, error_msg, verification, previous_verification, filter_result = await self._verification_service.submit(
            guild=guild,
            user=user,
            verification_type=self._verification_type,
            raw_answers=raw_answers,
            config=self._config,
            pre_answers=self._pre_answers, #####
            modal_questions=self._questions, #####
            profile=profile,
        )

        # if not success:
        #     await interaction.followup.send(
        #         f"{user.mention} **Your answers did not meet the requirements:**\n{error_msg}\n\n"
        #         "Please click the verify button again to resubmit.",
        #         ephemeral=True, ##true
        #     )
        #     return

        if not success:

            if filter_result is not None:
                from bot.views.flag_log_view import FlagBypassView

                bypass_view = FlagBypassView(
                    member_id=user.id,
                    verification_type=self._verification_type,
                    raw_answers=raw_answers,
                    pre_answers=self._pre_answers,
                    modal_questions=self._questions,
                    config=self._config,
                    verification_service=self._verification_service,
                    review_service=self._review_service,
                    review_view_factory=self._review_view_factory,
                )
                asyncio.create_task(
                    self._review_service.post_flag_log(
                        guild=guild,
                        user=user,
                        filter_result=filter_result,
                        config=self._config,
                        view=bypass_view,
                    )
                )
            await interaction.followup.send(
                f"{user.mention} **Your answers did not meet the requirements:**\n{error_msg}\n\n"
                "Please click the verify button again to resubmit.",
                ephemeral=True,
            )
            return
        

        ### previous verification ---->>>>
        review_view = self._review_view_factory(
            verification, 
            self._config)

        thread = await self._review_service.create_review_thread(
            guild=guild,
            verification=verification,
            previous_verification=previous_verification,
            config=self._config,
            review_view=review_view,
        )

        if thread is None:
            await interaction.followup.send(
                "Your answers were received but we could not open a review thread. "
                "Please contact a moderator directly.",
                ephemeral=True,
            )
            return

        await interaction.followup.send(
            "Your verification has been submitted and is under review. "
            "A moderator will process it shortly — thank you!",
            ephemeral=True,
        )
        log.info(
            "Modal submitted: user=%s thread=%s type=%s",
            user.id,
            thread.id,
            self._verification_type.value,
        )




    async def on_error(
        self, interaction: discord.Interaction, error: Exception
    ) -> None:
        log.error(
            "Modal error for user=%s: %s", interaction.user.id, error, exc_info=True
        )
        msg = "Something went wrong while submitting. Please try again."
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)

    async def on_timeout(self) -> None:
        # Discord's client-side interaction failure ("This interaction failed")
        # for a late submit produces no traceback anywhere else — this is the
        # only signal we get that a user hit it.
        log.warning(
            "VerificationModal timed out unsubmitted: user=%s type=%s",
            self._user_id, self._verification_type.value,
        )
