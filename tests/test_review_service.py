from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from db.models import (
    QuestionAnswer,
    ReviewMethod,
    Verification,
    VerificationStatus,
    VerificationType,
)
from services.review_service import ReviewService

pytestmark = pytest.mark.asyncio


def make_verification(status=VerificationStatus.PENDING, thread_id=None, final_role_type=None) -> Verification:
    return Verification(
        user_id="42",
        guild_id="1000",
        username="user#0001",
        verification_type=VerificationType.FAN,
        final_role_type=final_role_type,
        answers=[QuestionAnswer(question="Q1", answer="a b c d e", word_count=5)],
        status=status,
        thread_id=thread_id,
    )


def make_role(role_id: str):
    role = MagicMock(spec=discord.Role)
    role.id = int(role_id)
    return role


def make_member(member_id="42", roles=None):
    member = MagicMock(spec=discord.Member)
    member.id = int(member_id)
    member.roles = roles or []
    member.remove_roles = AsyncMock()
    member.add_roles = AsyncMock()
    member.display_avatar = MagicMock(url="https://example.com/avatar.png")
    member.created_at = __import__("datetime").datetime.utcnow()
    return member


def make_guild(roles_by_id=None, member=None):
    guild = MagicMock(spec=discord.Guild)
    guild.id = 1000
    roles_by_id = roles_by_id or {}
    guild.get_role = MagicMock(side_effect=lambda rid: roles_by_id.get(int(rid)))
    guild.get_member = MagicMock(return_value=member)
    guild.fetch_member = AsyncMock(return_value=member)
    bot_member = MagicMock(spec=discord.Member)
    bot_member.id = 999999
    guild.me = bot_member
    return guild


@pytest.fixture
def repo():
    repo = MagicMock()
    repo.resolve = AsyncMock()
    repo.set_thread_id = AsyncMock()
    return repo


@pytest.fixture
def review_service(repo):
    return ReviewService(
        verification_repo=repo,
        guild_config_repo=MagicMock(),
        openrouter_client=MagicMock(),
    )


async def test_assign_role_grants_new_role_and_strips_stale_and_holding_roles(review_service, guild_config):
    fan_role = make_role(guild_config.fan_role_id)
    visitor_role = make_role(guild_config.visitor_role_id)
    holding_role = make_role(guild_config.roles_to_remove[0])
    member = make_member(roles=[visitor_role, holding_role])  # stale outcome role + holding role present
    guild = make_guild(
        roles_by_id={
            int(guild_config.fan_role_id): fan_role,
            int(guild_config.visitor_role_id): visitor_role,
            int(guild_config.rejected_role_id): make_role(guild_config.rejected_role_id),
            int(guild_config.roles_to_remove[0]): holding_role,
        }
    )

    await review_service._assign_role(
        guild, member, VerificationStatus.ACCEPTED, VerificationType.FAN, guild_config
    )

    member.remove_roles.assert_any_call(
        holding_role, reason="Verification completed (accepted) — holding roles stripped"
    )
    member.remove_roles.assert_any_call(visitor_role, reason="Verification override → accepted")
    member.add_roles.assert_awaited_once_with(fan_role, reason="Verification accepted")


async def test_assign_role_no_action_when_member_missing(review_service, guild_config):
    await review_service._assign_role(
        make_guild(), None, VerificationStatus.ACCEPTED, VerificationType.FAN, guild_config
    )
    # no exception raised is the assertion here


async def test_finalize_accepted_runs_all_side_effects(review_service, repo, guild_config, monkeypatch):
    verification = make_verification(status=VerificationStatus.PENDING)
    updated = make_verification(status=VerificationStatus.ACCEPTED, thread_id="th1", final_role_type=VerificationType.FAN)
    repo.resolve = AsyncMock(return_value=updated)

    fan_role = make_role(guild_config.fan_role_id)
    member = make_member()
    guild = make_guild(roles_by_id={int(guild_config.fan_role_id): fan_role}, member=member)

    thread = MagicMock(spec=discord.Thread)
    thread.id = 12345
    thread.edit = AsyncMock()

    log_channel = MagicMock(spec=discord.TextChannel)
    log_channel.send = AsyncMock()
    welcome_channel = MagicMock(spec=discord.TextChannel)
    welcome_channel.send = AsyncMock()
    channels = {
        int(guild_config.log_channel_id): log_channel,
        int(guild_config.welcome_channel_id): welcome_channel,
    }
    guild.get_channel = MagicMock(side_effect=lambda cid: channels.get(int(cid)))

    reviewed_by = make_member(member_id="1")

    await review_service.finalize(
        guild=guild,
        thread=thread,
        verification=verification,
        status=VerificationStatus.ACCEPTED,
        reviewed_by=reviewed_by,
        method=ReviewMethod.MANUAL,
        config=guild_config,
    )

    repo.resolve.assert_awaited_once()
    member.add_roles.assert_awaited_once_with(fan_role, reason="Verification accepted")
    thread.edit.assert_awaited_once_with(archived=True, locked=True)
    log_channel.send.assert_awaited_once()
    welcome_channel.send.assert_awaited_once()


async def test_finalize_rejected_sends_rejection_notice_not_welcome(review_service, repo, guild_config):
    verification = make_verification(status=VerificationStatus.PENDING)
    updated = make_verification(status=VerificationStatus.REJECTED, thread_id="th2", final_role_type=VerificationType.REJECTED)
    repo.resolve = AsyncMock(return_value=updated)

    rejected_role = make_role(guild_config.rejected_role_id)
    member = make_member()
    guild = make_guild(roles_by_id={int(guild_config.rejected_role_id): rejected_role}, member=member)

    thread = MagicMock(spec=discord.Thread)
    thread.id = 12346
    thread.edit = AsyncMock()

    log_channel = MagicMock(spec=discord.TextChannel)
    log_channel.send = AsyncMock()
    public_log_channel = MagicMock(spec=discord.TextChannel)
    public_log_channel.send = AsyncMock()
    welcome_channel = MagicMock(spec=discord.TextChannel)
    welcome_channel.send = AsyncMock()
    channels = {
        int(guild_config.log_channel_id): log_channel,
        int(guild_config.public_log_channel_id): public_log_channel,
        int(guild_config.welcome_channel_id): welcome_channel,
    }
    guild.get_channel = MagicMock(side_effect=lambda cid: channels.get(int(cid)))

    reviewed_by = make_member(member_id="1")

    await review_service.finalize(
        guild=guild,
        thread=thread,
        verification=verification,
        status=VerificationStatus.REJECTED,
        reviewed_by=reviewed_by,
        method=ReviewMethod.MANUAL,
        config=guild_config,
    )

    member.add_roles.assert_awaited_once_with(rejected_role, reason="Verification rejected")
    public_log_channel.send.assert_awaited_once()  # rejection notice
    welcome_channel.send.assert_not_awaited()


async def test_create_review_thread_resubmission_reuses_old_thread(review_service, repo, guild_config):
    old_thread = MagicMock(spec=discord.Thread)
    old_thread.id = 555
    old_thread.archived = True
    old_thread.locked = True
    old_thread.edit = AsyncMock()
    old_thread.send = AsyncMock()

    guild = make_guild(member=make_member())
    guild.fetch_channel = AsyncMock(return_value=old_thread)
    guild.get_member = MagicMock(return_value=make_member())

    review_channel = MagicMock(spec=discord.TextChannel)
    guild.get_channel = MagicMock(return_value=review_channel)

    previous_verification = make_verification(
        status=VerificationStatus.RESUBMISSION_REQUESTED, thread_id="555"
    )
    new_verification = make_verification(status=VerificationStatus.PENDING)

    result_thread = await review_service.create_review_thread(
        guild=guild,
        verification=new_verification,
        previous_verification=previous_verification,
        config=guild_config,
        review_view=MagicMock(),
    )

    assert result_thread is old_thread
    old_thread.edit.assert_awaited_once_with(archived=False, locked=False)
    repo.set_thread_id.assert_awaited_once_with(
        new_verification.user_id, new_verification.guild_id, "555"
    )
    # separator embed + answers embed + mod ping (mod_ping_failures_only defaults to False)
    assert old_thread.send.await_count == 3


# ── review_all_pending ────────────────────────────────────────────────────────

async def make_thread(thread_id: int) -> discord.Thread:
    thread = MagicMock(spec=discord.Thread)
    thread.id = thread_id
    return thread


async def test_review_all_pending_counts_processed_and_deferred(review_service, repo, guild_config, monkeypatch):
    accepted_record = make_verification(status=VerificationStatus.PENDING, thread_id="1")
    deferred_record = make_verification(status=VerificationStatus.PENDING, thread_id="2")
    repo.get_pending_by_guild = AsyncMock(return_value=[accepted_record, deferred_record])

    thread_1 = await make_thread(1)
    thread_2 = await make_thread(2)
    guild = make_guild()
    guild.fetch_channel = AsyncMock(side_effect=[thread_1, thread_2])

    log_channel = MagicMock(spec=discord.TextChannel)
    log_channel.send = AsyncMock()
    guild.get_channel = MagicMock(return_value=log_channel)

    review_service._try_auto_finalize = AsyncMock()

    async def fake_get_by_thread(thread_id):
        if thread_id == "1":
            return make_verification(status=VerificationStatus.ACCEPTED, thread_id="1")
        return make_verification(status=VerificationStatus.PENDING, thread_id="2")

    repo.get_by_thread = AsyncMock(side_effect=fake_get_by_thread)

    counts = await review_service.review_all_pending(guild, guild_config)

    assert counts == {"processed": 1, "deferred": 1, "failed": 0, "skipped": 0}
    assert review_service._try_auto_finalize.await_count == 2
    log_channel.send.assert_awaited_once()


async def test_review_all_pending_skips_record_with_no_thread_id(review_service, repo, guild_config):
    record = make_verification(status=VerificationStatus.PENDING, thread_id=None)
    repo.get_pending_by_guild = AsyncMock(return_value=[record])

    guild = make_guild()
    guild.fetch_channel = AsyncMock()
    guild.get_channel = MagicMock(return_value=None)

    review_service._try_auto_finalize = AsyncMock()

    counts = await review_service.review_all_pending(guild, guild_config)

    assert counts == {"processed": 0, "deferred": 0, "failed": 0, "skipped": 1}
    guild.fetch_channel.assert_not_called()
    review_service._try_auto_finalize.assert_not_awaited()


async def test_review_all_pending_skips_when_thread_fetch_fails(review_service, repo, guild_config):
    record = make_verification(status=VerificationStatus.PENDING, thread_id="404")
    repo.get_pending_by_guild = AsyncMock(return_value=[record])

    guild = make_guild()
    guild.fetch_channel = AsyncMock(side_effect=discord.NotFound(MagicMock(status=404), "unknown channel"))
    guild.get_channel = MagicMock(return_value=None)

    review_service._try_auto_finalize = AsyncMock()

    counts = await review_service.review_all_pending(guild, guild_config)

    assert counts == {"processed": 0, "deferred": 0, "failed": 0, "skipped": 1}
    review_service._try_auto_finalize.assert_not_awaited()


async def test_review_all_pending_counts_failure_without_aborting_batch(review_service, repo, guild_config):
    broken_record = make_verification(status=VerificationStatus.PENDING, thread_id="1")
    ok_record = make_verification(status=VerificationStatus.PENDING, thread_id="2")
    repo.get_pending_by_guild = AsyncMock(return_value=[broken_record, ok_record])

    thread_1 = await make_thread(1)
    thread_2 = await make_thread(2)
    guild = make_guild()
    guild.fetch_channel = AsyncMock(side_effect=[thread_1, thread_2])
    guild.get_channel = MagicMock(return_value=None)

    async def fake_finalize(guild_, thread, verification, config, client):
        if verification.thread_id == "1":
            raise RuntimeError("LLM exploded")

    review_service._try_auto_finalize = AsyncMock(side_effect=fake_finalize)
    repo.get_by_thread = AsyncMock(
        return_value=make_verification(status=VerificationStatus.ACCEPTED, thread_id="2")
    )

    counts = await review_service.review_all_pending(guild, guild_config)

    assert counts == {"processed": 1, "deferred": 0, "failed": 1, "skipped": 0}


async def test_review_all_pending_no_log_channel_configured_does_not_error(review_service, repo, guild_config):
    guild_config.log_channel_id = None
    repo.get_pending_by_guild = AsyncMock(return_value=[])

    guild = make_guild()
    guild.get_channel = MagicMock(side_effect=AssertionError("should not be called"))

    counts = await review_service.review_all_pending(guild, guild_config)

    assert counts == {"processed": 0, "deferred": 0, "failed": 0, "skipped": 0}


async def _run_auto_finalize(review_service, repo, guild_config, status_when_llm_returns):
    from db.models import LLMAnalysis

    guild_config.auto_confidence_threshold = 0.75
    repo.set_llm_analysis = AsyncMock()
    repo.get_by_thread = AsyncMock(return_value=make_verification(status=status_when_llm_returns))
    review_service.finalize = AsyncMock()

    llm = MagicMock()
    llm.analyze_verification = AsyncMock(
        return_value=LLMAnalysis(recommendation="accept", confidence=0.95, reasoning="ok")
    )
    thread = MagicMock(spec=discord.Thread)
    thread.id = 999
    thread.send = AsyncMock()

    await review_service._try_auto_finalize(
        make_guild(), thread, make_verification(), guild_config, llm
    )
    return review_service.finalize


async def test_auto_finalize_skips_when_mod_decided_during_llm_call(review_service, repo, guild_config):
    finalize = await _run_auto_finalize(review_service, repo, guild_config, VerificationStatus.ACCEPTED)
    finalize.assert_not_awaited()


async def test_auto_finalize_acts_when_still_pending(review_service, repo, guild_config):
    finalize = await _run_auto_finalize(review_service, repo, guild_config, VerificationStatus.PENDING)
    finalize.assert_awaited_once()


def _auto_thread():
    thread = MagicMock(spec=discord.Thread)
    thread.id = 999
    thread.send = AsyncMock()
    return thread


async def test_auto_mode_crash_alerts_mods(review_service, guild_config):
    guild_config.auto_mode = True
    guild_config.mod_role_ids = ["55"]
    review_service._configs.get = AsyncMock(return_value=guild_config)
    review_service._try_auto_finalize = AsyncMock(side_effect=IndexError("boom"))
    thread = _auto_thread()

    await review_service._run_auto_mode(make_guild(), thread, make_verification(), guild_config)

    message = thread.send.await_args.args[0]
    assert "review manually" in message
    assert "<@&55>" in message


async def test_auto_mode_uses_fresh_config(review_service, guild_config):
    guild_config.auto_mode = True
    fresh = guild_config.model_copy(update={"openrouter_model": "new/model"})
    review_service._configs.get = AsyncMock(return_value=fresh)
    review_service._try_auto_finalize = AsyncMock()

    await review_service._run_auto_mode(
        make_guild(), _auto_thread(), make_verification(), guild_config
    )

    assert review_service._try_auto_finalize.await_args.args[3] is fresh


async def test_auto_mode_skips_when_turned_off_since_form_opened(review_service, guild_config):
    guild_config.auto_mode = True
    fresh = guild_config.model_copy(update={"auto_mode": False})
    review_service._configs.get = AsyncMock(return_value=fresh)
    review_service._try_auto_finalize = AsyncMock()

    await review_service._run_auto_mode(
        make_guild(), _auto_thread(), make_verification(), guild_config
    )

    review_service._try_auto_finalize.assert_not_awaited()


async def test_ai_analyze_button_uses_fresh_config(guild_config):
    from bot.views.review_view import ReviewView
    from db.models import LLMAnalysis

    fresh = guild_config.model_copy(
        update={"openrouter_model": "new/model", "openrouter_keys": ["new-key"]}
    )
    service = MagicMock()
    service.current_config = AsyncMock(return_value=fresh)
    service.post_llm_result = AsyncMock()
    llm = MagicMock()
    llm.analyze_verification = AsyncMock(
        return_value=LLMAnalysis(recommendation="accept", confidence=0.9, reasoning="ok")
    )
    repo = MagicMock()
    repo.set_llm_analysis = AsyncMock()
    view = ReviewView(
        verification=make_verification(),
        review_service=service,
        openrouter_client=llm,
        verification_repo=repo,
        config=guild_config,
        verification_service=MagicMock(),
    )
    interaction = MagicMock()
    interaction.response.defer = AsyncMock()
    interaction.followup.send = AsyncMock()

    await view.ai_analyze_btn.callback(interaction)

    kwargs = llm.analyze_verification.await_args.kwargs
    assert kwargs["model"] == "new/model"
    assert kwargs["guild_keys"] == ["new-key"]
