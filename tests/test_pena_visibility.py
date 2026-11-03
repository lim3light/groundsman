from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from bot.cogs.setup_cog import SetupCog
from bot.views.verification_view import PENA_BTN_ID, VerificationView

pytestmark = pytest.mark.asyncio


def _view(include_pena: bool) -> VerificationView:
    return VerificationView(
        guild_config_repo=MagicMock(),
        verification_repo=MagicMock(),
        verification_service=MagicMock(),
        review_service=MagicMock(),
        openrouter_client=MagicMock(),
        include_pena=include_pena,
    )


def _custom_ids(view: discord.ui.View) -> set:
    return {item.custom_id for item in view.children}


async def test_view_hides_pena_button_when_disabled():
    assert PENA_BTN_ID not in _custom_ids(_view(include_pena=False))
    assert len(_view(include_pena=False).children) == 2


async def test_view_shows_pena_button_when_enabled():
    assert PENA_BTN_ID in _custom_ids(_view(include_pena=True))
    assert len(_view(include_pena=True).children) == 3


def _setup(guild_config, existing_message=None, channel_id=500):
    bot = MagicMock()
    bot.guild_config_repo.get = AsyncMock(return_value=guild_config)
    bot.guild_config_repo.upsert = AsyncMock()
    bot.make_verification_view = MagicMock(
        side_effect=lambda include_pena=True: f"view(pena={include_pena})"
    )

    channel = MagicMock(spec=discord.TextChannel)
    channel.id = channel_id
    channel.mention = "#verify"
    posted = MagicMock(id=777)
    channel.send = AsyncMock(return_value=posted)
    if existing_message is None:
        channel.fetch_message = AsyncMock(side_effect=discord.NotFound(MagicMock(status=404), "gone"))
    else:
        channel.fetch_message = AsyncMock(return_value=existing_message)

    interaction = MagicMock(spec=discord.Interaction)
    interaction.guild = MagicMock(id=1000)
    interaction.channel = channel
    interaction.response.defer = AsyncMock()
    interaction.followup.send = AsyncMock()
    return SetupCog(bot), bot, interaction, channel


async def test_setup_verification_edits_existing_message_in_same_channel(guild_config):
    guild_config.pena_section_enabled = False
    guild_config.verification_channel_id = "500"
    guild_config.verification_message_id = "321"
    existing = MagicMock(id=321)
    existing.edit = AsyncMock()
    cog, bot, interaction, channel = _setup(guild_config, existing_message=existing)

    await SetupCog.setup_verification.callback(cog, interaction)

    existing.edit.assert_awaited_once()
    assert existing.edit.await_args.kwargs["view"] == "view(pena=False)"
    channel.send.assert_not_awaited()
    assert guild_config.verification_message_id == "321"


async def test_setup_verification_posts_new_when_old_message_deleted(guild_config):
    guild_config.pena_section_enabled = True
    guild_config.verification_channel_id = "500"
    guild_config.verification_message_id = "321"
    cog, bot, interaction, channel = _setup(guild_config, existing_message=None)

    await SetupCog.setup_verification.callback(cog, interaction)

    channel.send.assert_awaited_once()
    assert channel.send.await_args.kwargs["view"] == "view(pena=True)"
    assert guild_config.verification_message_id == "777"


async def test_setup_verification_posts_new_in_a_different_channel(guild_config):
    guild_config.verification_channel_id = "999"
    guild_config.verification_message_id = "321"
    cog, bot, interaction, channel = _setup(guild_config, channel_id=500)

    await SetupCog.setup_verification.callback(cog, interaction)

    channel.fetch_message.assert_not_awaited()
    channel.send.assert_awaited_once()
    assert guild_config.verification_channel_id == "500"
