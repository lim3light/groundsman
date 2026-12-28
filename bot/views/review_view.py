from __future__ import annotations

from typing import TYPE_CHECKING

import discord

from db.models import (
    GuildConfig,
    ReviewMethod,
    Verification,
    VerificationStatus,
    VerificationType,
)
from utils.logger import get_logger

if TYPE_CHECKING:
    from services.review_service import ReviewService
    from services.verification_service import VerificationService
    from ai.openrouter_client import OpenRouterClient
    from db.verification_repo import VerificationRepository

log = get_logger(__name__)


# ─── Manual Review Dropdown ───────────────────────────────────────────────────

class ManualDecisionSelect(discord.ui.Select):
    def __init__(self) -> None:
        options = [
            discord.SelectOption(
                label="Accept as Visitor",
                value="accept_visitor",
                emoji="👤",
                description="Grant visitor access",
            ),
            discord.SelectOption(
                label="Accept as Madridista",
                value="accept_fan",
                emoji="⭐",
                description="Grant fan member access",
            ),
            discord.SelectOption(
                label="Reject",
                value="reject",
                emoji="🚫",
                description="Reject this verification",
            ),
        ]
        super().__init__(
            placeholder="Select a decision...",
            options=options,
            custom_id="manual_decision_select",
            min_values=1,
            max_values=1,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        # Delegate to parent view
        await self.view.handle_manual_decision(interaction, self.values[0])


# ─── AI Confirm View ──────────────────────────────────────────────────────────

class AIConfirmView(discord.ui.View):
    """
    Shown after AI analysis — lets mod confirm or override the AI recommendation.
    """

    def __init__(
        self,
        verification: Verification,
        ai_recommendation: str,  # "accept" | "reject"
        review_service: ReviewService,
        config: GuildConfig,
    ) -> None:
        super().__init__(timeout=3600)
        self._verification = verification
        self._ai_recommendation = ai_recommendation
        self._review_service = review_service
        self._config = config

    @discord.ui.button(label="Confirm AI Decision", style=discord.ButtonStyle.success, emoji="✅")
    async def confirm_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await interaction.response.defer(thinking=True)
        status = (
            VerificationStatus.ACCEPTED
            if self._ai_recommendation == "accept"
            else VerificationStatus.REJECTED
        )
        await self._finalize(interaction, status, ReviewMethod.LLM)

    @discord.ui.button(label="Override — Accept", style=discord.ButtonStyle.secondary, emoji="👤")
    async def override_accept_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await interaction.response.defer(thinking=True)
        await self._finalize(interaction, VerificationStatus.ACCEPTED, ReviewMethod.MANUAL)

    @discord.ui.button(label="Override — Reject", style=discord.ButtonStyle.danger, emoji="🚫")
    async def override_reject_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await interaction.response.defer(thinking=True)
        await self._finalize(interaction, VerificationStatus.REJECTED, ReviewMethod.MANUAL)

    async def _finalize(
        self,
        interaction: discord.Interaction,
        status: VerificationStatus,
        method: ReviewMethod,
    ) -> None:
        guild = interaction.guild
        mod = interaction.user

        if guild is None or not isinstance(mod, discord.Member):
            await interaction.followup.send("Could not determine guild context.", ephemeral=True)
            return

        thread = interaction.channel
        if not isinstance(thread, discord.Thread):
            await interaction.followup.send("This action must be run in a thread.", ephemeral=True)
            return

        self.stop()
        for item in self.children:
            item.disabled = True  # type: ignore[attr-defined]

        
        ### handling AI decition roles via this 
        
        assigned_role_type = (
            self._verification.verification_type
            if status == VerificationStatus.ACCEPTED
            else VerificationType.REJECTED
        )


        await self._review_service.finalize(
            guild=guild,
            thread=thread,
            verification=self._verification,
            assigned_role_type=assigned_role_type,
            status=status,
            reviewed_by=mod,
            method=method,
            config=self._config,
        )

        if status == VerificationStatus.ACCEPTED:
            role_label = "Madridista" if assigned_role_type == VerificationType.FAN else "Visitor"
            label = f"ACCEPTED as {role_label}"
        else:
            label = "REJECTED"
        await interaction.followup.send(
            f"**Decision recorded:** {label}  — processed by {mod.mention}",
        )


############### resub view 

class ResubmitReasonModal(discord.ui.Modal, title="Request Resubmission"):
    reason: discord.ui.TextInput = discord.ui.TextInput(
        label="Reason / what to fix",
        placeholder="Tell the user what to address in their resubmission...",
        style=discord.TextStyle.paragraph,
        required=True,
        min_length=10,
        max_length=800,
        custom_id="resubmit_reason",
    )

    def __init__(
        self,
        verification: Verification,
        review_service: ReviewService,
        config: GuildConfig,
        parent_view: discord.ui.View,
        verification_service: VerificationService,
        verification_repo: VerificationRepository,
        openrouter_client: OpenRouterClient,
    ) -> None:
        super().__init__(timeout=600)
        self._verification = verification
        self._review_service = review_service
        self._config = config
        self._parent_view = parent_view
        self._verification_service = verification_service
        self._verification_repo = verification_repo
        self._openrouter = openrouter_client

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(thinking=True)

        guild = interaction.guild
        thread = interaction.channel

        if guild is None or not isinstance(thread, discord.Thread):
            await interaction.followup.send("Must be run in a review thread.", ephemeral=True)
            return

        from bot.views.resubmit_view import ResubmitView
        resubmit_view = ResubmitView(
            member_id=int(self._verification.user_id),
            verification_type=self._verification.verification_type,
            config=self._config,
            verification_service=self._verification_service,
            review_service=self._review_service,
            verification_repo=self._verification_repo,
            openrouter_client=self._openrouter,
        )

        success = await self._review_service.request_resubmission(
            guild=guild,
            thread=thread,
            verification=self._verification,
            mod=interaction.user,
            reason=self.reason.value,
            config=self._config,
            resubmit_view=resubmit_view,
        )

        if not success:
            await interaction.followup.send(
                "This verification has already been resolved — no action taken.",
                ephemeral=True,
            )
            return

        # Disable parent view controls
        self._parent_view.stop()
        for item in self._parent_view.children:
            item.disabled = True

        await interaction.followup.send(
            f"Resubmission requested — {interaction.user.mention} notified in public log."
        )
        log.info(
            "ResubmitReasonModal submitted: thread=%s by=%s",
            thread.id, interaction.user,
        )

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        log.error("ResubmitReasonModal error: %s", error, exc_info=True)
        msg = "Something went wrong. Try again."
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)
















# ─── Main Review View ─────────────────────────────────────────────────────────

class ReviewView(discord.ui.View):
    """
    The initial view posted in every mod-review thread.
    Contains Manual Review dropdown + AI Analyze button.
    """

    def __init__(
        self,
        verification: Verification,
        review_service: ReviewService,
        openrouter_client: OpenRouterClient,
        verification_repo: VerificationRepository,
        config: GuildConfig,
        verification_service: VerificationService,
    ) -> None:
        super().__init__(timeout=None)   # persistent per thread
        self._verification = verification
        self._review_service = review_service
        self._openrouter = openrouter_client
        self._verification_repo = verification_repo
        self._config = config
        self._verification_service = verification_service

        # Add the dropdown
        self._select = ManualDecisionSelect()
        self.add_item(self._select)

    @discord.ui.button(
        label="AI Analyze",
        style=discord.ButtonStyle.primary,
        emoji="🤖",
        row=1,
    )


    async def ai_analyze_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await interaction.response.defer(thinking=True)

        # self._config dates from when the thread was opened — models/keys may have changed
        config = await self._review_service.current_config(self._verification.guild_id)

        image_urls = [u for u in [self._verification.avatar_url, self._verification.banner_url] if u]
        try:
            analysis = await self._openrouter.analyze_verification(
                verification_type=self._verification.verification_type,
                answers=self._verification.answers,
                guild_id=self._verification.guild_id,
                guild_keys=config.openrouter_keys,
                image_urls=image_urls or None,
                clan_tag=self._verification.clan_tag,
                model=config.openrouter_model,
                vision_model=config.openrouter_vision_model,
                backup_model=config.openrouter_backup_model,
                extra_context=config.extra_context,
            )

        except RuntimeError as exc:
            await interaction.followup.send(
                f"**AI Analysis failed:** {exc}\nPlease use Manual Review.",
                ephemeral=True,
            )
            return

        # Persist analysis to DB
        await self._verification_repo.set_llm_analysis(
            str(interaction.channel.id), analysis  # type: ignore[union-attr]
        )

        confirm_view = AIConfirmView(
            verification=self._verification,
            ai_recommendation=analysis.recommendation,
            review_service=self._review_service,
            config=config,
        )

        await self._review_service.post_llm_result(
            thread=interaction.channel,  # type: ignore[arg-type]
            analysis=analysis,
            confirm_view=confirm_view,
        )
        await interaction.followup.send("AI analysis posted above.", ephemeral=True)

    async def handle_manual_decision(
        self, interaction: discord.Interaction, value: str
    ) -> None:
        await interaction.response.defer(thinking=True)

        guild = interaction.guild
        mod = interaction.user

        if guild is None or not isinstance(mod, discord.Member):
            await interaction.followup.send("Could not resolve guild context.", ephemeral=True)
            return

        thread = interaction.channel
        if not isinstance(thread, discord.Thread):
            await interaction.followup.send("Must be used inside a thread.", ephemeral=True)
            return


        assigned_role_type = None


        if value == "accept_visitor":
            status = VerificationStatus.ACCEPTED

            # Patch verification_type for role mapping if originally fan
            # self._verification.verification_type
            # self._verification.verification_type = VerificationType.VISITOR

            assigned_role_type = VerificationType.VISITOR

              # use as-is, role determined by config
        elif value == "accept_fan":
            status = VerificationStatus.ACCEPTED

            # self._verification.verification_type = VerificationType.FAN

            assigned_role_type = VerificationType.FAN


        elif value == "reject":
            status = VerificationStatus.REJECTED

            assigned_role_type = VerificationType.REJECTED

            ### assigned role type value NONE for now -- changed may30
        else:
            await interaction.followup.send("Unknown decision value.", ephemeral=True)
            return

        # Disable all controls
        self.stop()
        for item in self.children:
            item.disabled = True  # type: ignore[attr-defined]

        await self._review_service.finalize(
            guild=guild,
            thread=thread,
            verification=self._verification,
            assigned_role_type=assigned_role_type,
            status=status,
            reviewed_by=mod,
            method=ReviewMethod.MANUAL,
            config=self._config,
        )

        if status == VerificationStatus.ACCEPTED:
            role_label = "Madridista" if assigned_role_type == VerificationType.FAN else "Visitor"
            label = f"ACCEPTED as {role_label}"
        else:
            label = "REJECTED"
        await interaction.followup.send(
            f"**Decision recorded:** {label} — processed by {mod.mention}",
        )
        log.info(
            "Manual review decision: thread=%s status=%s by=%s",
            thread.id,
            status.value,
            mod,
        )



    @discord.ui.button(
        label="Request Resubmit",
        style=discord.ButtonStyle.secondary,
        emoji="🔄",
        row=1,
    )


    #### button defn

    async def resubmit_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        modal = ResubmitReasonModal(
            verification=self._verification,
            review_service=self._review_service,
            config=self._config,
            parent_view=self,
            verification_service=self._verification_service,
            verification_repo=self._verification_repo,
            openrouter_client=self._openrouter,
        )
        await interaction.response.send_modal(modal)
