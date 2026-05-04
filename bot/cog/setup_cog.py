from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from db.guild_config_repo import GuildConfigRepository
from db.models import GuildConfig
from utils.logger import get_logger

if TYPE_CHECKING:
    from bot.bot import VerificationBot

log = get_logger(__name__)


class SetupCog(commands.Cog, name="Setup"):
    """Admin commands for configuring the verification bot."""

    def __init__(self, bot: VerificationBot) -> None:
        self.bot = bot

    # ── /setup_verification ────────────────────────────────────────────────

    @app_commands.command(
        name="setup_verification",
        description="Post the persistent verification message in this channel.",
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    async def setup_verification(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)

        guild = interaction.guild
        channel = interaction.channel

        if not isinstance(channel, discord.TextChannel):
            await interaction.followup.send("Run this in a text channel.", ephemeral=True)
            return

        config = await self.bot.guild_config_repo.get(str(guild.id))

        embed = discord.Embed(
            title="Server Verification",
            description=(
                "Welcome! Please choose your verification path below.\n\n"
                "**👤 Visitor** — new here and want to look around\n"
                "**⭐ RM Fan** — you're a fan and want full community access\n\n"
                "A popup will appear with a few short questions. "
                "Answer honestly and a mod will review your submission shortly."
            ),
            colour=discord.Colour.blurple(),
        )
        embed.set_footer(text="Min 5 words, max 60 words per answer")

        # Import here to avoid circular imports at module level
        from bot.views.verification_view import VerificationView

        view = self.bot.make_verification_view()
        msg = await channel.send(embed=embed, view=view)

        # Persist message ID and channel ID
        config.verification_channel_id = str(channel.id)
        config.verification_message_id = str(msg.id)
        await self.bot.guild_config_repo.upsert(config)

        await interaction.followup.send(
            f"Verification message posted in {channel.mention}. "
            f"Message ID: `{msg.id}`",
            ephemeral=True,
        )
        log.info(
            "Verification message set up: guild=%s channel=%s message=%s",
            guild.id,
            channel.id,
            msg.id,
        )

    # ── /configure ─────────────────────────────────────────────────────────

    configure_group = app_commands.Group(
        name="configure",
        description="Configure bot settings",
        guild_only=True,
        default_permissions=discord.Permissions(administrator=True),
    )

    @configure_group.command(name="roles", description="Set verification result roles")
    @app_commands.describe(
        visitor_role="Role given to accepted visitors",
        fan_role="Role given to accepted fans",
        rejected_role="Role given to rejected users",
    )
    async def configure_roles(
        self,
        interaction: discord.Interaction,
        visitor_role: discord.Role,
        fan_role: discord.Role,
        rejected_role: discord.Role,
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        config = await self.bot.guild_config_repo.get(str(interaction.guild.id))
        config.visitor_role_id = str(visitor_role.id)
        config.fan_role_id = str(fan_role.id)
        config.rejected_role_id = str(rejected_role.id)
        await self.bot.guild_config_repo.upsert(config)
        await interaction.followup.send(
            f"Roles configured:\n"
            f"• Visitor: {visitor_role.mention}\n"
            f"• Fan: {fan_role.mention}\n"
            f"• Rejected: {rejected_role.mention}",
            ephemeral=True,
        )

    @configure_group.command(name="channels", description="Set mod-review, log, and welcome channels")
    @app_commands.describe(
        mod_review="Channel where review threads will be created",
        log_channel="Channel for decision logs",
        welcome_channel="Channel for welcome messages on acceptance",
    )
    async def configure_channels(
        self,
        interaction: discord.Interaction,
        mod_review: discord.TextChannel,
        log_channel: discord.TextChannel,
        welcome_channel: discord.TextChannel,
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        config = await self.bot.guild_config_repo.get(str(interaction.guild.id))
        config.mod_review_channel_id = str(mod_review.id)
        config.log_channel_id = str(log_channel.id)
        config.welcome_channel_id = str(welcome_channel.id)
        await self.bot.guild_config_repo.upsert(config)
        await interaction.followup.send(
            f"Channels configured:\n"
            f"• Mod Review: {mod_review.mention}\n"
            f"• Log: {log_channel.mention}\n"
            f"• Welcome: {welcome_channel.mention}",
            ephemeral=True,
        )

    @configure_group.command(
        name="wordlimits",
        description="Set min/max word count for verification answers",
    )
    @app_commands.describe(
        minimum="Minimum words per answer (default: 5)",
        maximum="Maximum words per answer (default: 60)",
    )
    async def configure_wordlimits(
        self,
        interaction: discord.Interaction,
        minimum: int,
        maximum: int,
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        if minimum < 1 or maximum < minimum:
            await interaction.followup.send(
                "Invalid limits: minimum must be >= 1 and maximum must be >= minimum.",
                ephemeral=True,
            )
            return
        config = await self.bot.guild_config_repo.get(str(interaction.guild.id))
        config.word_min = minimum
        config.word_max = maximum
        await self.bot.guild_config_repo.upsert(config)
        await interaction.followup.send(
            f"Word limits updated: min={minimum}, max={maximum}",
            ephemeral=True,
        )


async def setup(bot: VerificationBot) -> None:
    await bot.add_cog(SetupCog(bot))
