from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from db.models import VerificationType
from services.verification_service import VerificationService

pytestmark = pytest.mark.asyncio


def make_user(name="normaluser", display_name="Normal Nick", user_id=42):
    user = MagicMock(spec=discord.Member)
    user.id = user_id
    user.name = name
    user.display_name = display_name
    user.__str__.return_value = f"{name}#0001"
    return user


def make_guild(guild_id=1000):
    guild = MagicMock(spec=discord.Guild)
    guild.id = guild_id
    return guild


@pytest.fixture
def repo():
    repo = MagicMock()
    repo.get_pending = AsyncMock(return_value=None)
    repo.get_latest_verification = AsyncMock(return_value=None)
    repo.create = AsyncMock(return_value="new-id")
    return repo


@pytest.fixture
def service(repo):
    return VerificationService(repo)


async def test_duplicate_pending_blocks_submission(service, repo, guild_config, good_fan_answers):
    repo.get_pending = AsyncMock(return_value=MagicMock())
    success, error, verification, previous, filter_result = await service.submit(
        guild=make_guild(),
        user=make_user(),
        verification_type=VerificationType.FAN,
        raw_answers=good_fan_answers,
        config=guild_config,
    )
    assert success is False
    assert "already have a pending" in error
    repo.create.assert_not_called()


async def test_short_answers_rejected_before_filter_runs(service, repo, guild_config, monkeypatch):
    """
    Regression test: word-count validation must run before the content filter.
    A too-short answer should bounce back as a word-count error, never reach
    the filter (and therefore never get logged as "flagged" to mods).
    """
    filter_spy = MagicMock(wraps=None)

    def fail_if_called(*args, **kwargs):
        filter_spy()
        raise AssertionError("content filter should not run before word-count validation")

    monkeypatch.setattr("services.verification_service.check_answers", fail_if_called)

    short_answers = ["too short"] * len(guild_config.fan_questions)
    success, error, verification, previous, filter_result = await service.submit(
        guild=make_guild(),
        user=make_user(),
        verification_type=VerificationType.FAN,
        raw_answers=short_answers,
        config=guild_config,
    )

    assert success is False
    assert "too short" in error
    filter_spy.assert_not_called()
    repo.create.assert_not_called()


async def test_filtered_content_blocks_submission(service, repo, guild_config, good_fan_answers):
    dirty_answers = list(good_fan_answers)
    dirty_answers[0] = "heil to the leader, we salute the regime here"
    success, error, verification, previous, filter_result = await service.submit(
        guild=make_guild(),
        user=make_user(),
        verification_type=VerificationType.FAN,
        raw_answers=dirty_answers,
        config=guild_config,
    )
    assert success is False
    assert filter_result is not None
    assert filter_result.flagged is True
    repo.create.assert_not_called()


async def test_bypass_filter_skips_content_filter(service, repo, guild_config, good_fan_answers):
    dirty_answers = list(good_fan_answers)
    dirty_answers[0] = "heil to the leader, we salute the regime here"
    success, error, verification, previous, filter_result = await service.submit(
        guild=make_guild(),
        user=make_user(),
        verification_type=VerificationType.FAN,
        raw_answers=dirty_answers,
        config=guild_config,
        bypass_filter=True,
    )
    assert success is True
    assert filter_result is None
    repo.create.assert_awaited_once()


async def test_successful_submission_persists_verification(service, repo, guild_config, good_fan_answers):
    success, error, verification, previous, filter_result = await service.submit(
        guild=make_guild(),
        user=make_user(),
        verification_type=VerificationType.FAN,
        raw_answers=good_fan_answers,
        config=guild_config,
    )
    assert success is True
    assert error == ""
    assert verification is not None
    assert len(verification.answers) == len(good_fan_answers)
    repo.create.assert_awaited_once()
