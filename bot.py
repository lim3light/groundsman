"""Discord verification bot with persistent UI and mod review flow."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import cast
from uuid import uuid4

import discord
from discord.ext import commands
from dotenv import load_dotenv


LOG_DIR = Path("logs")
LOG_FILE = LOG_DIR / "bot.log"


def configure_logging() -> None:
    ## configure file and console logging for the bot process
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        handlers=[
            logging.FileHandler(LOG_FILE, encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )


def required_env_int(name: str) -> int:
    ## parse file for env variables
    raw_value = os.getenv(name)
    if not raw_value:
        raise RuntimeError(f"{name} is not set.")
    try:
        return int(raw_value)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be a valid integer Discord channel ID.") from exc


@dataclass
class SubmissionRecord:
    ## record submission details for moderation and logging
    user_id: int
    mood: str
    details: str
    source_channel_id: int


class ReviewSelect(discord.ui.Select):
    """Dropdown for moderators to choose review outcome."""

    def __init__(self, submission_id: str):
        self.submission_id = submission_id
        options = [
            discord.SelectOption(label="Kudos", value="kudos", emoji="✅"),
            discord.SelectOption(label="Poopers", value="poopers", emoji="❌"),
        ]
        super().__init__(
            placeholder="Choose review outcome",
            min_values=1,
            max_values=1,
            options=options,
            custom_id=f"review_select:{submission_id}",
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        bot = cast("GroundsmanBot", interaction.client)

        if not interaction.user.guild_permissions.manage_messages:
            await interaction.response.send_message(
                "Only moderators can use this review action.",
                ephemeral=True,
            )
            return

        submission = bot.submissions.get(self.submission_id)
        if submission is None:
            await interaction.response.send_message(
                "Submission not found or has expired.",
                ephemeral=True,
            )
            return

        decision = self.values[0]
        logging.info(
            "Review decision=%s by mod_id=%s for user_id=%s",
            decision,
            interaction.user.id,
            submission.user_id,
        )

        if decision == "kudos":
            log_channel = bot.get_channel(bot.log_channel_id)
            if not isinstance(log_channel, discord.TextChannel):
                await interaction.response.send_message(
                    "Log channel is unavailable. Please contact an admin.",
                    ephemeral=True,
                )
                return

            embed = discord.Embed(
                title="Verified: Kudos",
                description="A moderator approved this user submission.",
                color=discord.Color.green(),
            )
            embed.add_field(name="User ID", value=str(submission.user_id), inline=True)
            embed.add_field(name="Reviewed By", value=interaction.user.mention, inline=True)
            embed.add_field(name="Mood Answer", value=submission.mood, inline=False)
            embed.add_field(
                name="Additional Details",
                value=submission.details or "No additional details provided.",
                inline=False,
            )
            embed.add_field(
                name="Source Channel ID",
                value=str(submission.source_channel_id),
                inline=True,
            )
            await log_channel.send(embed=embed)

        await interaction.response.send_message(
            f"Decision recorded: **{decision.title()}**.",
            ephemeral=True,
        )


class ReviewView(discord.ui.View):
    ## persistent review controls shown to moderators

    def __init__(self, submission_id: str):
        super().__init__(timeout=None)
        self.add_item(ReviewSelect(submission_id=submission_id))


class HowAreYouModal(discord.ui.Modal, title="How are you doing?"):
    """Modal shown to users after they click Yes."""

    mood = discord.ui.TextInput(
        label="How are you doing today?",
        placeholder="I'm feeling awesome!",
        required=True,
        max_length=100,
    )
    details = discord.ui.TextInput(
        label="Anything you'd like to share?",
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=500,
    )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        bot = cast("GroundsmanBot", interaction.client)
        review_channel = bot.get_channel(bot.review_channel_id)
        if not isinstance(review_channel, discord.TextChannel):
            await interaction.response.send_message(
                "Review channel is unavailable. Please contact an admin.",
                ephemeral=True,
            )
            return

        submission_id = str(uuid4())[:8]
        bot.submissions[submission_id] = SubmissionRecord(
            user_id=interaction.user.id,
            mood=self.mood.value,
            details=self.details.value or "",
            source_channel_id=interaction.channel_id or 0,
        )

        logging.info(
            "Modal submitted by user_id=%s submission_id=%s",
            interaction.user.id,
            submission_id,
        )

        seed_message = await review_channel.send(
            (
                f"Review request for user `{interaction.user.id}`.\n"
                f"Submission ID: `{submission_id}`"
            )
        )
        review_thread = await seed_message.create_thread(
            name=f"review-{interaction.user.id}",
            auto_archive_duration=1440,
        )

        review_embed = discord.Embed(
            title="User Verification Submission",
            description="Moderator action required.",
            color=discord.Color.blurple(),
        )
        review_embed.add_field(name="User", value=interaction.user.mention, inline=True)
        review_embed.add_field(name="User ID", value=str(interaction.user.id), inline=True)
        review_embed.add_field(name="Mood Answer", value=self.mood.value, inline=False)
        review_embed.add_field(
            name="Additional Details",
            value=self.details.value or "No additional details provided.",
            inline=False,
        )

        await review_thread.send(embed=review_embed, view=ReviewView(submission_id=submission_id))
        await interaction.response.send_message(
            "Thanks! Your response has been submitted for moderator review.",
            ephemeral=True,
        )


class VerificationPanelView(discord.ui.View):
    # """Persistent Yes/No buttons displayed in channel A."""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Yes",
        style=discord.ButtonStyle.success,
        custom_id="verification_panel:yes",
    )
    async def yes_button(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await interaction.response.send_modal(HowAreYouModal())

    @discord.ui.button(
        label="No",
        style=discord.ButtonStyle.secondary,
        custom_id="verification_panel:no",
    )
    async def no_button(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await interaction.response.send_message(
            "No problem. If you change your mind, use the panel again.",
            ephemeral=True,
        )


class GroundsmanBot(commands.Bot):
    """Custom Bot class for event registration and lifecycle hooks."""

    def __init__(
        self,
        *,
        command_prefix: str,
        intents: discord.Intents,
        verification_channel_id: int,
        review_channel_id: int,
        log_channel_id: int,
    ):
        super().__init__(command_prefix=command_prefix, intents=intents)
        self.verification_channel_id = verification_channel_id
        self.review_channel_id = review_channel_id
        self.log_channel_id = log_channel_id
        self.submissions: dict[str, SubmissionRecord] = {}

    async def setup_hook(self) -> None:
        self.add_view(VerificationPanelView())
        logging.info("Bot setup hook completed with persistent views")

    async def ensure_verification_panel(self) -> None:
        """Ensure channel A always contains the verification panel message."""
        verification_channel = self.get_channel(self.verification_channel_id)
        if not isinstance(verification_channel, discord.TextChannel):
            logging.error(
                "Verification channel unavailable channel_id=%s",
                self.verification_channel_id,
            )
            return

        panel_embed = discord.Embed(
            title="Welcome to Verification",
            description="Please answer this question to continue.",
            color=discord.Color.dark_blue(),
        )
        panel_embed.add_field(
            name="Question",
            value="Would you like to complete the check-in now?",
            inline=False,
        )
        panel_embed.set_footer(text="groundsman_verification_panel")

        async for message in verification_channel.history(limit=50):
            if (
                message.author.id == self.user.id
                and message.embeds
                and message.embeds[0].footer
                and message.embeds[0].footer.text == "groundsman_verification_panel"
            ):
                await message.edit(embed=panel_embed, view=VerificationPanelView())
                logging.info("Updated existing verification panel message id=%s", message.id)
                return

        created = await verification_channel.send(
            embed=panel_embed,
            view=VerificationPanelView(),
        )
        logging.info("Created verification panel message id=%s", created.id)

    async def on_ready(self) -> None:
        if self.user:
            logging.info("Logged in as %s (%s)", self.user.name, self.user.id)
            print(f"Logged in as {self.user} (id: {self.user.id})")
            await self.ensure_verification_panel()


def build_bot() -> GroundsmanBot:
    """Build and return a configured bot instance."""
    intents = discord.Intents.default()
    return GroundsmanBot(
        command_prefix="!",
        intents=intents,
        verification_channel_id=required_env_int("CHANNEL_A_ID"),
        review_channel_id=required_env_int("CHANNEL_B_ID"),
        log_channel_id=required_env_int("CHANNEL_C_ID"),
    )


def main() -> None:
    load_dotenv()
    configure_logging()
    token = os.getenv("DISCORD_BOT_TOKEN")
    if not token:
        raise RuntimeError(
            "DISCORD_BOT_TOKEN is not set. Add it to your environment first."
        )

    bot = build_bot()
    bot.run(token)


if __name__ == "__main__":
    main()
