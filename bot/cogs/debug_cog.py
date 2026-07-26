from __future__ import annotations

import io
import re
from pathlib import Path
from typing import TYPE_CHECKING, List, Optional

import discord
from discord import app_commands
from discord.ext import commands

from owner_control import is_owner
from utils.features import AVATAR_BANNER_ANALYSIS
from utils.logger import get_logger

_BETA_FEATURES = {
    "avatar_banner_analysis": AVATAR_BANNER_ANALYSIS,
}

if TYPE_CHECKING:
    from bot.bot import VerificationBot

log = get_logger(__name__)

LOG_PATH = Path("logs/bot.log")
_RECORD_START = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} \| ")
_MSG_LIMIT = 1900            # under Discord's 2000-char message cap
_FILE_LIMIT = 9 * 1024 * 1024  # stay under the ~10MB attachment cap


_LEVEL_ORDER = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}

def _read_records() -> List[str]:
    """Split the current log into records, keeping traceback continuation lines."""
    if not LOG_PATH.exists():
        return []
    text = LOG_PATH.read_text(encoding="utf-8", errors="replace")
    records: List[str] = []
    current: List[str] = []
    for line in text.splitlines(keepends=True):
        if _RECORD_START.match(line):
            if current:
                records.append("".join(current))
            current = [line]
        else:
            current.append(line)  # traceback / wrapped line
    if current:
        records.append("".join(current))
    return records


def _level_of(record: str) -> str:
    parts = record.split(" | ", 3)
    return parts[1].strip() if len(parts) > 1 else ""


class DebugCog(commands.Cog, name="Debug"):
    def __init__(self, bot: VerificationBot) -> None:
        self.bot = bot

    debug_group = app_commands.Group(
        name="debug",
        description="Owner-only diagnostics",
        guild_only=True,
    )

    @debug_group.command(name="errors", description="Show the most recent ERROR/CRITICAL log records")
    @is_owner()
    @app_commands.describe(count="How many recent errors to show (default 10)")
    async def errors(self, interaction: discord.Interaction, count: int = 10) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        count = max(1, min(count, 200))

        records = [r for r in _read_records() if _level_of(r) in ("ERROR", "CRITICAL")]
        if not records:
            await interaction.followup.send("No ERROR/CRITICAL records in the current log.", ephemeral=True)
            return

        selected = records[-count:]
        body = "".join(selected).rstrip()

        if len(body) <= _MSG_LIMIT:
            await interaction.followup.send(f"```\n{body}\n```", ephemeral=True)
        else:
            buf = io.BytesIO(body.encode("utf-8"))
            await interaction.followup.send(
                f"Last {len(selected)} error record(s):",
                file=discord.File(buf, filename="recent_errors.log"),
                ephemeral=True,
            )

    @debug_group.command(name="logs", description="Show recent log records, optionally filtered by level")
    @is_owner()
    @app_commands.describe(
        count="How many recent records to show (default 20)",
        level="Minimum level to include (default: all)",
    )
    @app_commands.choices(
        level=[app_commands.Choice(name=lvl, value=lvl) for lvl in _LEVEL_ORDER]
    )
    async def logs(
        self,
        interaction: discord.Interaction,
        count: int = 20,
        level: Optional[app_commands.Choice[str]] = None,
    ) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        count = max(1, min(count, 500))

        records = _read_records()
        if level is not None:
            threshold = _LEVEL_ORDER[level.value]
            # exact-match instead? swap the line below for:
            #   if _level_of(r) == level.value
            records = [r for r in records if _LEVEL_ORDER.get(_level_of(r), 0) >= threshold]

        if not records:
            await interaction.followup.send(
                "No matching records in the current log.", ephemeral=True
            )
            return

        selected = records[-count:]
        body = "".join(selected).rstrip()
        label = f"{level.value}+" if level else "all levels"

        if len(body) <= _MSG_LIMIT:
            await interaction.followup.send(f"```\n{body}\n```", ephemeral=True)
        else:
            buf = io.BytesIO(body.encode("utf-8"))
            await interaction.followup.send(
                f"Last {len(selected)} record(s) ({label}):",
                file=discord.File(buf, filename="recent_logs.log"),
                ephemeral=True,
            )


    @debug_group.command(name="download", description="Download the tail of the current log file")
    @is_owner()
    @app_commands.describe(lines="How many trailing lines to include (default 500)")
    async def download(self, interaction: discord.Interaction, lines: int = 500) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        if not LOG_PATH.exists():
            await interaction.followup.send("Log file not found.", ephemeral=True)
            return

        lines = max(1, min(lines, 20000))
        tail = LOG_PATH.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]
        data = "\n".join(tail).encode("utf-8")[-_FILE_LIMIT:]  # hard cap for attachment limit

        await interaction.followup.send(
            f"Tail of `{LOG_PATH.name}` (last {lines} lines, capped at ~9MB):",
            file=discord.File(io.BytesIO(data), filename="bot.log"),
            ephemeral=True,
        )


    @debug_group.command(name="beta", description="Toggle an experimental/unproven feature for this server")
    @is_owner()
    @app_commands.describe(feature="Which beta feature to toggle", enabled="True to enable, False to disable")
    @app_commands.choices(
        feature=[app_commands.Choice(name=name, value=name) for name in _BETA_FEATURES]
    )
    async def beta(
        self,
        interaction: discord.Interaction,
        feature: app_commands.Choice[str],
        enabled: bool,
    ) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)

        guild_id = str(interaction.guild.id)
        config = await self.bot.guild_config_repo.get(guild_id)
        key = _BETA_FEATURES[feature.value]
        currently_on = key in config.beta_features

        if enabled and not currently_on:
            config.beta_features.append(key)
        elif not enabled and currently_on:
            config.beta_features.remove(key)

        await self.bot.guild_config_repo.upsert(config)

        status = "**ENABLED**" if enabled else "**DISABLED**"
        await interaction.followup.send(
            f"Beta feature `{feature.value}` is now {status} for this server.",
            ephemeral=True,
        )
        log.info("Beta feature '%s' set to %s for guild=%s", key, enabled, guild_id)


async def setup(bot: VerificationBot) -> None:
    await bot.add_cog(DebugCog(bot))