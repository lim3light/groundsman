import asyncio
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from bot.cogs.review_cog import ReviewCog
from db.models import GuildConfig, Verification

pytestmark = pytest.mark.asyncio


def make_interaction(guild_id=1000):
    interaction = MagicMock(spec=discord.Interaction)
    interaction.guild_id = guild_id
    interaction.guild = MagicMock(spec=discord.Guild)
    interaction.guild.id = guild_id
    interaction.user = MagicMock(spec=discord.Member)
    interaction.user.id = 1
    interaction.response = MagicMock()
    interaction.response.defer = AsyncMock()
    interaction.followup = MagicMock()
    interaction.followup.send = AsyncMock()
    return interaction


def make_bot(guild_config: GuildConfig, pending_records=None):
    bot = MagicMock()
    bot.guild_config_repo = MagicMock()
    bot.guild_config_repo.get = AsyncMock(return_value=guild_config)
    bot.guild_config_repo.upsert = AsyncMock()
    bot.verification_repo = MagicMock()
    bot.verification_repo.get_pending_by_guild = AsyncMock(return_value=pending_records or [])
    bot.verification_repo.get_by_thread = AsyncMock(return_value=None)
    bot.review_service = MagicMock()
    bot.review_service.review_all_pending = AsyncMock(return_value={
        "processed": 0, "deferred": 0, "failed": 0, "skipped": 0
    })
    return bot


def make_pending_record() -> Verification:
    from db.models import QuestionAnswer, VerificationStatus, VerificationType
    return Verification(
        user_id="42",
        guild_id="1000",
        username="user#0001",
        verification_type=VerificationType.FAN,
        answers=[QuestionAnswer(question="Q1", answer="a b c d e", word_count=5)],
        status=VerificationStatus.PENDING,
        thread_id="555",
    )


# ── review_all ──────────────────────────────────────────────────────────────

async def test_review_all_no_pending_sends_message_and_starts_no_task(guild_config):
    bot = make_bot(guild_config, pending_records=[])
    cog = ReviewCog(bot)
    interaction = make_interaction()

    await ReviewCog.review_all.callback(cog, interaction)

    interaction.followup.send.assert_awaited_once_with("No pending verifications.")
    assert interaction.guild_id not in cog._bulk_review_tasks


async def test_review_all_starts_background_task(guild_config):
    record = make_pending_record()
    bot = make_bot(guild_config, pending_records=[record])
    cog = ReviewCog(bot)
    interaction = make_interaction()

    await ReviewCog.review_all.callback(cog, interaction)

    assert interaction.guild_id in cog._bulk_review_tasks
    task = cog._bulk_review_tasks[interaction.guild_id]
    await task  # let the background task run to completion

    bot.review_service.review_all_pending.assert_awaited_once_with(interaction.guild, guild_config)
    # task cleans itself up from the tracking dict once done
    assert interaction.guild_id not in cog._bulk_review_tasks
    assert "Started bulk review" in interaction.followup.send.call_args[0][0]


async def test_review_all_rejects_overlapping_runs(guild_config):
    record = make_pending_record()
    bot = make_bot(guild_config, pending_records=[record])
    cog = ReviewCog(bot)
    interaction = make_interaction()

    # Pretend a run is already in flight for this guild
    async def _never_ends():
        await asyncio.sleep(3600)

    cog._bulk_review_tasks[interaction.guild_id] = asyncio.create_task(_never_ends())

    await ReviewCog.review_all.callback(cog, interaction)

    interaction.followup.send.assert_awaited_once_with(
        "A bulk review is already running for this server — wait for it to finish."
    )
    bot.verification_repo.get_pending_by_guild.assert_not_awaited()

    cog._bulk_review_tasks[interaction.guild_id].cancel()


# ── slow_mode ────────────────────────────────────────────────────────────────

async def test_slow_mode_rejects_when_auto_mode_already_disabled(guild_config):
    guild_config.auto_mode = False
    bot = make_bot(guild_config)
    cog = ReviewCog(bot)
    interaction = make_interaction()

    await ReviewCog.slow_mode.callback(cog, interaction, 5)

    interaction.followup.send.assert_awaited_once_with(
        "Auto-moderation is already disabled for this server — nothing to slow down."
    )
    bot.guild_config_repo.upsert.assert_not_awaited()
    assert interaction.guild_id not in cog._slow_mode_tasks


async def test_slow_mode_rejects_overlapping_windows(guild_config):
    guild_config.auto_mode = True
    bot = make_bot(guild_config)
    cog = ReviewCog(bot)
    interaction = make_interaction()

    async def _never_ends():
        await asyncio.sleep(3600)

    cog._slow_mode_tasks[interaction.guild_id] = asyncio.create_task(_never_ends())

    await ReviewCog.slow_mode.callback(cog, interaction, 5)

    interaction.followup.send.assert_awaited_once_with(
        "Slow mode is already active for this server."
    )
    bot.guild_config_repo.upsert.assert_not_awaited()

    cog._slow_mode_tasks[interaction.guild_id].cancel()


async def test_slow_mode_disables_auto_mode_immediately(guild_config, monkeypatch):
    guild_config.auto_mode = True
    bot = make_bot(guild_config)
    cog = ReviewCog(bot)
    interaction = make_interaction()

    sleep_calls = []

    async def fake_sleep(seconds):
        sleep_calls.append(seconds)

    monkeypatch.setattr("bot.cogs.review_cog.asyncio.sleep", fake_sleep)

    await ReviewCog.slow_mode.callback(cog, interaction, 5)

    # auto_mode flipped off synchronously, before the background timer even starts
    assert guild_config.auto_mode is False
    bot.guild_config_repo.upsert.assert_awaited_once_with(guild_config)
    assert sleep_calls == []  # background task hasn't run yet — only scheduled

    task = cog._slow_mode_tasks[interaction.guild_id]
    await task

    assert sleep_calls == [5 * 60]
    bot.review_service.review_all_pending.assert_awaited_once()


async def test_slow_mode_reenables_auto_mode_and_sweeps_backlog_after_window(guild_config, monkeypatch):
    guild_config.auto_mode = True
    bot = make_bot(guild_config)
    cog = ReviewCog(bot)
    interaction = make_interaction()

    async def fake_sleep(seconds):
        return None

    monkeypatch.setattr("bot.cogs.review_cog.asyncio.sleep", fake_sleep)

    await ReviewCog.slow_mode.callback(cog, interaction, 1)
    task = cog._slow_mode_tasks[interaction.guild_id]
    await task

    # re-fetches config fresh (second .get call) rather than reusing the captured object
    assert bot.guild_config_repo.get.await_count == 2
    final_config = bot.guild_config_repo.upsert.call_args[0][0]
    assert final_config.auto_mode is True
    bot.review_service.review_all_pending.assert_awaited_once_with(interaction.guild, final_config)
    assert interaction.guild_id not in cog._slow_mode_tasks


# ── on_message (auto-reclose resolved threads) ────────────────────────────────

def make_thread(thread_id: int) -> discord.Thread:
    thread = MagicMock(spec=discord.Thread)
    thread.id = thread_id
    thread.edit = AsyncMock()
    return thread


def make_message(channel, author_is_bot: bool = False):
    message = MagicMock(spec=discord.Message)
    message.channel = channel
    message.author = MagicMock(spec=discord.Member)
    message.author.bot = author_is_bot
    return message


async def test_on_message_schedules_reclose_for_resolved_thread(guild_config, monkeypatch):
    from db.models import QuestionAnswer, VerificationStatus, VerificationType

    bot = make_bot(guild_config)
    resolved = Verification(
        user_id="42", guild_id="1000", username="user#0001",
        verification_type=VerificationType.FAN,
        answers=[QuestionAnswer(question="Q1", answer="a b c d e", word_count=5)],
        status=VerificationStatus.ACCEPTED, thread_id="555",
    )
    bot.verification_repo.get_by_thread = AsyncMock(return_value=resolved)
    cog = ReviewCog(bot)

    async def fake_sleep(seconds):
        return None

    monkeypatch.setattr("bot.cogs.review_cog.asyncio.sleep", fake_sleep)

    thread = make_thread(555)
    message = make_message(thread)

    await cog.on_message(message)

    assert thread.id in cog._reclose_tasks
    await cog._reclose_tasks[thread.id]

    thread.edit.assert_awaited_once_with(archived=True, locked=True)
    assert thread.id not in cog._reclose_tasks


async def test_on_message_ignores_pending_verification(guild_config):
    from db.models import QuestionAnswer, VerificationStatus, VerificationType

    bot = make_bot(guild_config)
    pending = Verification(
        user_id="42", guild_id="1000", username="user#0001",
        verification_type=VerificationType.FAN,
        answers=[QuestionAnswer(question="Q1", answer="a b c d e", word_count=5)],
        status=VerificationStatus.RESUBMISSION_REQUESTED, thread_id="555",
    )
    bot.verification_repo.get_by_thread = AsyncMock(return_value=pending)
    cog = ReviewCog(bot)

    thread = make_thread(555)
    message = make_message(thread)

    await cog.on_message(message)

    assert thread.id not in cog._reclose_tasks
    thread.edit.assert_not_awaited()


async def test_on_message_ignores_non_thread_channels(guild_config):
    bot = make_bot(guild_config)
    cog = ReviewCog(bot)

    channel = MagicMock(spec=discord.TextChannel)
    message = make_message(channel)

    await cog.on_message(message)

    bot.verification_repo.get_by_thread.assert_not_awaited()


async def test_on_message_ignores_bot_authored_messages(guild_config):
    bot = make_bot(guild_config)
    cog = ReviewCog(bot)

    thread = make_thread(555)
    message = make_message(thread, author_is_bot=True)

    await cog.on_message(message)

    bot.verification_repo.get_by_thread.assert_not_awaited()
    assert thread.id not in cog._reclose_tasks


async def test_on_message_debounces_repeated_pokes(guild_config, monkeypatch):
    from db.models import QuestionAnswer, VerificationStatus, VerificationType

    bot = make_bot(guild_config)
    resolved = Verification(
        user_id="42", guild_id="1000", username="user#0001",
        verification_type=VerificationType.FAN,
        answers=[QuestionAnswer(question="Q1", answer="a b c d e", word_count=5)],
        status=VerificationStatus.REJECTED, thread_id="555",
    )
    bot.verification_repo.get_by_thread = AsyncMock(return_value=resolved)
    cog = ReviewCog(bot)

    async def slow_sleep(seconds):
        await asyncio.sleep(3600)

    monkeypatch.setattr("bot.cogs.review_cog.asyncio.sleep", slow_sleep)

    thread = make_thread(555)
    message = make_message(thread)

    await cog.on_message(message)
    first_task = cog._reclose_tasks[thread.id]

    await cog.on_message(message)
    second_task = cog._reclose_tasks[thread.id]

    assert first_task is second_task
    assert bot.verification_repo.get_by_thread.await_count == 1

    first_task.cancel()
