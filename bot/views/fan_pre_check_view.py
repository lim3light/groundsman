"""
FanPreCheckView — ephemeral pre-modal shown before fan verification.

Asks: "Do you support another team besides Real Madrid?"

  Yes → DualTeamModal: single 5-field modal capturing team name + 3 base
        fan questions + fixed loyalty question. No modal chaining.
        (Discord disallows modal → modal; this was the previous bug.)

  No  → Standard VerificationModal with all fan questions unchanged.
"""
from __future__ import annotations

from typing import Callable, List, Optional, TYPE_CHECKING

import discord
from discord.ui import Modal, TextInput

from db.models import GuildConfig, QuestionAnswer, VerificationType
from utils.logger import get_logger
from utils.features import AVATAR_BANNER_ANALYSIS, is_beta_enabled
from utils.profile import fetch_user_profile
import asyncio

if TYPE_CHECKING:
    from services.verification_service import VerificationService
    from services.review_service import ReviewService
    from db.models import Verification

log = get_logger(__name__)

# Discord hard cap: 5 TextInput components per modal.
# Yes path uses 1 slot for team name + 1 for loyalty Q → 3 slots for base Qs.
_BASE_Q_LIMIT_YES = 3


def _make_input(
    question: str,
    index: int,
    style: discord.TextStyle = discord.TextStyle.paragraph,
    min_length: int = 10,
    max_length: int = 400,
) -> TextInput:
    label = question.upper()
    if len(label) > 42:
        label = label[:30] + "..."
    return TextInput(
        label=label,
        placeholder=question,
        style=style,
        required=True,
        min_length=min_length,
        max_length=max_length,
        custom_id=f"dual_answer_{index}",
    )


class DualTeamModal(Modal):
    """
    Single modal for users who support a second club.
    Layout (all 5 Discord fields used):
        [0] Which other club do you support?   (short, no word-count validation)
        [1] fan_questions[0]
        [2] fan_questions[1]
        [3] fan_questions[2]
        [4] If your other club played Real Madrid, who would you support?
    """

    LOYALTY_QUESTION = "If your other club played Real Madrid, who would you support?"

    def __init__(
        self,
        fan_questions: List[str],
        config: GuildConfig,
        verification_service: VerificationService,
        review_service: ReviewService,
        review_view_factory: Callable,
        user_id: Optional[str] = None,
    ) -> None:
        super().__init__(title="Madridista Verification", timeout=300)

        self._config = config
        self._verification_service = verification_service
        self._review_service = review_service
        self._review_view_factory = review_view_factory
        self._user_id = user_id
        # Trim to 3 so team name + loyalty Q fit within the 5-field cap
        self._base_questions = fan_questions[:_BASE_Q_LIMIT_YES]

        # Field 0 — team name (short input, bypasses word-count validation)
        self._team_input = TextInput(
            label="WHICH OTHER CLUB DO YOU SUPPORT?",
            placeholder="e.g. Barcelona, Arsenal, Juventus...",
            style=discord.TextStyle.short,
            required=True,
            min_length=2,
            max_length=50,
            custom_id="dual_team_name",
        )
        self.add_item(self._team_input)

        # Fields 1-3 — base fan questions
        self._base_inputs: List[TextInput] = []
        for i, q in enumerate(self._base_questions, start=1):
            inp = _make_input(q, i)
            self.add_item(inp)
            self._base_inputs.append(inp)

        # Field 4 — fixed loyalty question
        self._loyalty_input = _make_input(self.LOYALTY_QUESTION, index=4)
        self.add_item(self._loyalty_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)

        guild = interaction.guild
        user = interaction.user

        if guild is None or not isinstance(user, discord.Member):
            await interaction.followup.send(
                "This action must be performed inside a server.", ephemeral=True
            )
            return

        team = self._team_input.value.strip()

        # Team name stored as pre_answer — skips word-count validation
        team_pre_answer = QuestionAnswer(
            question="Which other club do you support besides Real Madrid?",
            answer=team,
            word_count=len(team.split()),
        )

        # Base answers — word-count validated in service
        raw_answers = [inp.value for inp in self._base_inputs]

        # Loyalty answer appended as a modal question (word-count validated)
        raw_answers.append(self._loyalty_input.value)
        modal_questions = self._base_questions + [self.LOYALTY_QUESTION]

        profile = None
        if is_beta_enabled(self._config, AVATAR_BANNER_ANALYSIS):
            profile = await fetch_user_profile(user, interaction.client)

        success, error_msg, verification, previous_verification, filter_result = (
            await self._verification_service.submit(
                guild=guild,
                user=user,
                verification_type=VerificationType.FAN,
                raw_answers=raw_answers,
                config=self._config,
                pre_answers=[team_pre_answer],
                modal_questions=modal_questions,
                profile=profile,
            )
        )

        if not success:
            if filter_result is not None:
                from bot.views.flag_log_view import FlagBypassView

                bypass_view = FlagBypassView(
                    member_id=user.id,
                    verification_type=VerificationType.FAN,
                    raw_answers=raw_answers,
                    pre_answers=[team_pre_answer],
                    modal_questions=modal_questions,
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

        review_view = self._review_view_factory(verification, self._config)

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
            "DualTeamModal submitted: user=%s thread=%s team=%r",
            user.id, thread.id, team,
        )

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        log.error(
            "DualTeamModal error for user=%s: %s", interaction.user.id, error, exc_info=True
        )
        msg = "Something went wrong while submitting. Please try again."
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)

    async def on_timeout(self) -> None:
        log.warning("DualTeamModal timed out unsubmitted: user=%s", self._user_id)


class FanPreCheckView(discord.ui.View):
    """
    Ephemeral view shown after clicking 'Verify as RM Fan'.
    Not persistent — 180s timeout is fine since user must respond to proceed.
    """

    def __init__(
        self,
        fan_questions: List[str],
        config: GuildConfig,
        verification_service: VerificationService,
        review_service: ReviewService,
        review_view_factory: Callable,
    ) -> None:
        super().__init__(timeout=180)
        self._fan_questions = fan_questions
        self._config = config
        self._verification_service = verification_service
        self._review_service = review_service
        self._review_view_factory = review_view_factory

    @discord.ui.button(
        label="Yes, I also support another club",
        style=discord.ButtonStyle.secondary,
        emoji="⚽",
        row=0,
    )
    async def yes_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        modal = DualTeamModal(
            fan_questions=self._fan_questions,
            config=self._config,
            verification_service=self._verification_service,
            review_service=self._review_service,
            review_view_factory=self._review_view_factory,
            user_id=str(interaction.user.id),
        )
        await interaction.response.send_modal(modal)
        log.info("FanPreCheck: user=%s → DualTeamModal", interaction.user.id)

    @discord.ui.button(
        label="No, Real Madrid only",
        style=discord.ButtonStyle.primary,
        emoji="⭐",
        row=0,
    )
    async def no_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        from bot.modals.verification_modal import VerificationModal

        modal = VerificationModal(
            verification_type=VerificationType.FAN,
            questions=self._fan_questions,
            config=self._config,
            verification_service=self._verification_service,
            review_service=self._review_service,
            review_view_factory=self._review_view_factory,
            pre_answers=[],
            user_id=str(interaction.user.id),
        )
        await interaction.response.send_modal(modal)
        log.info("FanPreCheck: user=%s → standard VerificationModal", interaction.user.id)

    async def on_error(
        self,
        interaction: discord.Interaction,
        error: Exception,
        item: discord.ui.Item,
    ) -> None:
        log.error(
            "FanPreCheckView error for user=%s item=%s: %s",
            interaction.user.id, item, error, exc_info=True,
        )
        msg = "Something went wrong. Please try again."
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)

    async def on_timeout(self) -> None:
        for item in self.children:
            item.disabled = True  # type: ignore[attr-defined]