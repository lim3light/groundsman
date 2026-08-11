"""
Owner-override permission system for the bot.

Allows a set of "owner" users (OWNER_IDS) to execute any admin command regardless of guild permissions.
Gracefully falls back to standard permission checks if no owner IDs are configured.
"""
from functools import wraps
from typing import Optional, Callable, Any

import discord
from discord import app_commands
from discord.ext import commands

from config import settings
from utils.logger import get_logger

log = get_logger(__name__)


def is_owner_or_admin() -> Callable:
    """
    Permission check: Owner ID (if set) OR guild administrator.
    
    Usage:
        @app_commands.check(is_owner_or_admin())
        async def some_command(self, interaction: discord.Interaction) -> None:
            ...
    
    Returns:
        An app_commands check function.
    """
    async def predicate(interaction: discord.Interaction) -> bool:
        # Owner overrides everything
        if interaction.user.id in settings.owner_ids:
            log.info("Owner %s executing command: %s", interaction.user, interaction.command.name)
            return True
        
        # Fall back to standard admin check
        if interaction.user.guild_permissions.administrator:
            return True

        # if interaction.user.guild_permissions.ban_members:
        #     return True
        
        # Neither owner nor admin
        await interaction.response.send_message(
            "You need **Administrator** permissions or be the bot owner to use this command.",
            ephemeral=True,
        )
        log.warning(
            "Permission denied for %s on command %s",
            interaction.user,
            interaction.command.name if interaction.command else "unknown",
        )
        return False
    
    return app_commands.check(predicate)


def is_owner() -> Callable:
    """
    Stricter check: only the owner (no fallback to admin).
    Useful for sensitive operations like bot configuration.
    
    Usage:
        @app_commands.check(is_owner())
        async def sensitive_command(self, interaction: discord.Interaction) -> None:
            ...
    """
    async def predicate(interaction: discord.Interaction) -> bool:
        if not settings.owner_ids:
            await interaction.response.send_message(
                "OWNER_IDS not configured.",
                ephemeral=True,
            )
            log.error("OWNER_IDS not set; owner-only command rejected")
            return False

        if interaction.user.id in settings.owner_ids:
            log.info("Owner %s executing owner-only command: %s", interaction.user, interaction.command.name)
            return True
        
        await interaction.response.send_message(
            "Only the bot owner can use this command.",
            ephemeral=True,
        )
        log.warning(
            "Non-owner %s attempted owner-only command: %s",
            interaction.user,
            interaction.command.name if interaction.command else "unknown",
        )
        return False
    
    return app_commands.check(predicate)


# ─── Decorator style (optional, for command functions outside of Cogs) ─────

def owner_or_admin_required(func: Callable) -> Callable:
    """Decorator style for standalone command functions (less common in discord.py)."""
    @wraps(func)
    async def wrapper(interaction: discord.Interaction, *args: Any, **kwargs: Any) -> Any:
        if interaction.user.id in settings.owner_ids:
            return await func(interaction, *args, **kwargs)
        if interaction.user.guild_permissions.administrator:
            return await func(interaction, *args, **kwargs)
        # if interaction.user.guild_permissions.ban_members:
        #     return await func(interaction, *args, **kwargs)
        await interaction.response.send_message(
            "You need **Administrator**, **ban_mermeber** permissions or be the bot owner.",
            ephemeral=True,
        )
        return None
    return wrapper