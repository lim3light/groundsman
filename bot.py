"""Basic Discord bot with ping reply and modal interaction."""

from __future__ import annotations

import logging
import os
from pathlib import Path

import discord
from discord.ext import commands
from dotenv import load_dotenv


LOG_DIR = Path("logs")
LOG_FILE = LOG_DIR / "bot.log"


def configure_logging() -> None:
    """Configure file and console logging for the bot process."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        handlers=[
            logging.FileHandler(LOG_FILE, encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )


def is_pinging_bot(message: discord.Message, bot_user_id: int) -> bool:
    """Return True when the incoming message mentions the bot user."""
    if message.author.bot:
        return False
    return any(user.id == bot_user_id for user in message.mentions)


class HowAreYouModal(discord.ui.Modal, title="How are you doing?"):
    """Simple modal shown after a user pings the bot."""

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
        logging.info(
            "Modal submitted by user_id=%s mood=%s",
            interaction.user.id,
            self.mood.value,
        )
        await interaction.response.send_message(
            (
                f"Thanks for sharing, {interaction.user.mention}! "
                f"You said you're feeling: **{self.mood.value}**."
            ),
            ephemeral=True,
        )


class GroundsmanBot(commands.Bot):
    """Custom Bot class for event registration and lifecycle hooks."""

    async def setup_hook(self) -> None:
        logging.info("Bot setup hook completed")

    async def on_ready(self) -> None:
        if self.user:
            logging.info("Logged in as %s (%s)", self.user.name, self.user.id)
            print(f"Logged in as {self.user} (id: {self.user.id})")

    async def on_message(self, message: discord.Message) -> None:
        # Allow command processing if commands are added later.
        await self.process_commands(message)

        if not self.user:
            return

        if is_pinging_bot(message, self.user.id):
            logging.info(
                "Bot pinged by user_id=%s in channel_id=%s",
                message.author.id,
                message.channel.id,
            )
            await message.reply(
                "Hey! You pinged me. Please fill out this quick check-in form."
            )

            # A message ping cannot directly open a modal; we send a button and
            # launch the modal from the interaction callback.
            view = discord.ui.View(timeout=120)

            async def open_modal_callback(interaction: discord.Interaction) -> None:
                await interaction.response.send_modal(HowAreYouModal())

            open_modal_button = discord.ui.Button(
                label="Open check-in modal",
                style=discord.ButtonStyle.primary,
            )
            open_modal_button.callback = open_modal_callback
            view.add_item(open_modal_button)

            await message.channel.send(
                f"{message.author.mention} Click below to open the modal:",
                view=view,
            )


def build_bot() -> GroundsmanBot:
    """Build and return a configured bot instance."""
    intents = discord.Intents.default()
    intents.message_content = True
    return GroundsmanBot(command_prefix="!", intents=intents)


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
