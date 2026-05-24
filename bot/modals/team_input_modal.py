"""
TeamInputModal — intermediate modal capturing "which other team?".

Fired when user answers Yes on FanPreCheckView.
On submit: injects a conditional question into the full VerificationModal
and opens it immediately (interaction is unresponded at on_submit time,
so send_modal is valid here).

Conditional question pattern:
    "Who will you support when {team} plays Real Madrid?"

This question is appended as Q5 of the fan modal.
fan_questions is trimmed to [:4] to stay within Discord's 5-component limit.

The team name itself is stored as a pre-built QuestionAnswer (bypasses
word-count validation — it's a proper noun, not an essay answer).
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Callable, List

import discord
from discord.ui import Modal, TextInput

from db.models import GuildConfig, QuestionAnswer, VerificationType
from utils.logger import get_logger

if TYPE_CHECKING:
    from services.verification_service import VerificationService
    from services.review_service import ReviewService

log = get_logger(__name__)

# Hard cap: Discord modals allow max 5 TextInput components.
# We reserve 1 slot for the injected loyalty question.
_MAX_BASE_QUESTIONS = 4


class TeamInputModal(Modal):
    """Single-field modal: captures the other team name before full verification."""

    other_team: TextInput = TextInput(
        label="Which club do you also support?",
        placeholder="e.g. Barcelona, PSG, Arsenal, Juventus...",
        style=discord.TextStyle.short,
        required=True,
        min_length=2,
        max_length=50,
        custom_id="other_team_input",
    )

    def __init__(
        self,
        fan_questions: List[str],
        config: GuildConfig,
        verification_service: VerificationService,
        review_service: ReviewService,
        review_view_factory: Callable,
    ) -> None:
        super().__init__(title="One more thing...", timeout=180)
        self._fan_questions = fan_questions
        self._config = config
        self._verification_service = verification_service
        self._review_service = review_service
        self._review_view_factory = review_view_factory

    async def on_submit(self, interaction: discord.Interaction) -> None:
        from bot.modals.verification_modal import VerificationModal

        team = self.other_team.value.strip()

        # Build pre-answer — stored in the verification record but NOT validated
        # against word limits (team name is a proper noun, always 1-3 words).
        pre_answer = QuestionAnswer(
            question="Which other club do you support besides Real Madrid?",
            answer=team,
            word_count=len(team.split()),
        )

        # Injected conditional question uses the captured team name
        conditional_question = (
            f"Who will you support when {team} plays Real Madrid?"
        )

        # Trim base questions to fit within Discord's 5-component cap
        trimmed_questions = self._fan_questions[:_MAX_BASE_QUESTIONS]
        modal_questions = trimmed_questions + [conditional_question]

        log.info(
            "TeamInputModal: user=%s team=%r → opening VerificationModal (%d questions + 1 injected)",
            interaction.user.id,
            team,
            len(trimmed_questions),
        )

        modal = VerificationModal(
            verification_type=VerificationType.FAN,
            questions=modal_questions,
            config=self._config,
            verification_service=self._verification_service,
            review_service=self._review_service,
            review_view_factory=self._review_view_factory,
            pre_answers=[pre_answer],
        )
        # Responding to this modal's submit interaction with a new modal.
        # discord.py allows this — the submit interaction is still unresponded here.
        await interaction.response.send_modal(modal)

    async def on_error(
        self, interaction: discord.Interaction, error: Exception
    ) -> None:
        log.error(
            "TeamInputModal error for user=%s: %s",
            interaction.user.id,
            error,
            exc_info=True,
        )
        msg = "Something went wrong. Please try verifying again."
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)