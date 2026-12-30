from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from bot.cogs.debug_cog import DebugCog
from services.verification_service import VerificationService
from tests.test_review_service import make_guild, make_member

pytestmark = pytest.mark.asyncio


@pytest.fixture
def env(guild_config):
    config = guild_config.model_copy(update={
        "visitor_questions": ["a", "b", "c"], "fan_questions": ["a", "b", "c", "d"]})
    member = make_member()
    member.name = member.display_name = "owner"
    repo = MagicMock(get_pending=AsyncMock(return_value=None),
                     get_latest_verification=AsyncMock(return_value=None), create=AsyncMock())
    review = MagicMock(create_review_thread=AsyncMock(return_value=MagicMock(id=5)), post_flag_log=AsyncMock())
    bot = MagicMock(guild_config_repo=MagicMock(get=AsyncMock(return_value=config)),
                    verification_service=VerificationService(repo=repo), review_service=review)
    interaction = MagicMock(guild=make_guild(member=member), user=member)
    interaction.response.defer = interaction.followup.send = AsyncMock()
    return SimpleNamespace(cog=DebugCog(bot), interaction=interaction, config=config, repo=repo, review=review)


async def run(env, flow, answers, **options):
    await DebugCog.dry_run.callback(
        env.cog, env.interaction, SimpleNamespace(value=flow), SimpleNamespace(value=answers), **options)


@pytest.mark.parametrize("flow, count", [("fan", 4), ("other_club", 5), ("visitor", 3)])
@pytest.mark.parametrize("answers", ["accept", "reject"])
async def test_preset_goes_through_the_real_submission(env, flow, count, answers):
    await run(env, flow, answers)

    saved = env.repo.create.call_args.args[0]
    assert saved.user_id == "42" and len(saved.answers) == count
    assert all(a.answer for a in saved.answers)
    env.review.create_review_thread.assert_awaited_once()
    env.review.post_flag_log.assert_not_called()


@pytest.mark.parametrize("flow", ["fan", "other_club", "visitor"])
async def test_filter_preset_is_blocked_and_logged(env, flow):
    await run(env, flow, "filter")

    env.repo.create.assert_not_called()
    env.review.post_flag_log.assert_called_once()


async def test_works_when_server_has_more_questions_than_presets(env):
    env.config.fan_questions = ["a", "b", "c", "d", "e"]
    await run(env, "fan", "accept")

    assert len(env.repo.create.call_args.args[0].answers) == 5


@pytest.mark.parametrize("options, fast_track", [({}, False), ({"skip_fast_track": False}, True)])
async def test_skip_fast_track_option(env, options, fast_track):
    await run(env, "fan", "accept", **options)

    assert env.review.create_review_thread.call_args.kwargs["config"].fast_track_enabled is fast_track
    assert env.config.fast_track_enabled  # server setting untouched
