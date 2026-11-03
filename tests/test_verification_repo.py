import pytest
from mongomock_motor import AsyncMongoMockClient

from db.models import (
    QuestionAnswer,
    ReviewMethod,
    Verification,
    VerificationStatus,
    VerificationType,
)
from db.verification_repo import VerificationRepository

pytestmark = pytest.mark.asyncio


def _verification(status=VerificationStatus.PENDING, thread_id=None) -> Verification:
    return Verification(
        user_id="u1",
        guild_id="g1",
        username="user#0001",
        verification_type=VerificationType.FAN,
        answers=[QuestionAnswer(question="Q1", answer="a b c d e", word_count=5)],
        status=status,
        thread_id=thread_id,
    )


@pytest.fixture
def repo() -> VerificationRepository:
    client = AsyncMongoMockClient()
    return VerificationRepository(client["test_db"])


async def test_get_pending_returns_pending_only(repo):
    await repo.create(_verification(status=VerificationStatus.PENDING))
    await repo.create(_verification(status=VerificationStatus.REJECTED))
    result = await repo.get_pending("u1", "g1")
    assert result is not None
    assert result.status == VerificationStatus.PENDING


async def test_get_pending_none_when_no_match(repo):
    await repo.create(_verification(status=VerificationStatus.REJECTED))
    assert await repo.get_pending("u1", "g1") is None


async def test_get_latest_verification_sorts_by_created_at(repo):
    from datetime import datetime, timedelta

    older = _verification(status=VerificationStatus.REJECTED)
    older.created_at = datetime.utcnow() - timedelta(minutes=5)
    newer = _verification(status=VerificationStatus.PENDING)
    newer.created_at = datetime.utcnow()

    await repo.create(older)
    await repo.create(newer)
    latest = await repo.get_latest_verification("u1", "g1")
    assert latest.status == VerificationStatus.PENDING


async def test_resolve_targets_pending_doc_not_stale_resubmission_doc(repo):
    """
    Regression test: after a resubmission, the old (already-actioned) doc and
    the new PENDING doc share the same thread_id. resolve() must only ever
    update the PENDING one, or accept/reject silently rewrites history and
    leaves the actual resubmission stuck PENDING forever.
    """
    old = _verification(status=VerificationStatus.RESUBMISSION_REQUESTED, thread_id="th1")
    await repo.create(old)
    new = _verification(status=VerificationStatus.PENDING, thread_id="th1")
    await repo.create(new)

    updated = await repo.resolve(
        thread_id="th1",
        status=VerificationStatus.ACCEPTED,
        reviewed_by="mod1",
        reviewed_by_username="mod#0001",
        method=ReviewMethod.MANUAL,
        final_role_type=VerificationType.FAN,
    )

    assert updated is not None
    assert updated.status == VerificationStatus.ACCEPTED

    all_docs = await repo.get_all_for_user("u1", "g1")
    statuses = {d.status for d in all_docs}
    assert VerificationStatus.ACCEPTED in statuses
    assert VerificationStatus.RESUBMISSION_REQUESTED in statuses  # old doc left untouched
    assert VerificationStatus.PENDING not in statuses  # nothing left dangling as pending


async def _resolve(repo, thread_id, status, role):
    return await repo.resolve(
        thread_id=thread_id,
        status=status,
        reviewed_by="mod1",
        reviewed_by_username="mod#0001",
        method=ReviewMethod.MANUAL,
        final_role_type=role,
    )


async def test_override_updates_final_role_type_so_fast_track_sees_it(repo):
    """Regression: fan → overridden to visitor must persist, or a rejoin fast-tracks to fan."""
    await repo.create(_verification(thread_id="th5"))
    await _resolve(repo, "th5", VerificationStatus.ACCEPTED, VerificationType.FAN)

    updated = await _resolve(repo, "th5", VerificationStatus.ACCEPTED, VerificationType.VISITOR)

    assert updated is not None
    latest = await repo.get_latest_verification("u1", "g1")
    assert latest.final_role_type == VerificationType.VISITOR


async def test_override_accepted_to_rejected(repo):
    await repo.create(_verification(thread_id="th6"))
    await _resolve(repo, "th6", VerificationStatus.ACCEPTED, VerificationType.FAN)

    updated = await _resolve(repo, "th6", VerificationStatus.REJECTED, VerificationType.REJECTED)

    assert updated.status == VerificationStatus.REJECTED
    assert updated.final_role_type == VerificationType.REJECTED


async def test_override_in_reused_thread_only_touches_newest_doc(repo):
    from datetime import datetime, timedelta

    old = _verification(status=VerificationStatus.RESUBMISSION_REQUESTED, thread_id="th7")
    old.created_at = datetime.utcnow() - timedelta(minutes=5)
    await repo.create(old)
    new = _verification(thread_id="th7")
    new.created_at = datetime.utcnow()
    await repo.create(new)
    await _resolve(repo, "th7", VerificationStatus.ACCEPTED, VerificationType.FAN)

    await _resolve(repo, "th7", VerificationStatus.ACCEPTED, VerificationType.VISITOR)

    docs = await repo.get_all_for_user("u1", "g1")  # newest first
    assert docs[0].final_role_type == VerificationType.VISITOR
    assert docs[1].status == VerificationStatus.RESUBMISSION_REQUESTED
    assert docs[1].final_role_type is None


async def test_resolve_skips_thread_awaiting_resubmission(repo):
    v = _verification(status=VerificationStatus.RESUBMISSION_REQUESTED, thread_id="th8")
    await repo.create(v)
    assert await _resolve(repo, "th8", VerificationStatus.ACCEPTED, VerificationType.FAN) is None


async def test_resolve_no_match_returns_none(repo):
    result = await repo.resolve(
        thread_id="does-not-exist",
        status=VerificationStatus.ACCEPTED,
        reviewed_by="mod1",
        reviewed_by_username="mod#0001",
        method=ReviewMethod.MANUAL,
        final_role_type=VerificationType.FAN,
    )
    assert result is None


async def test_set_llm_analysis_targets_pending_doc(repo):
    from db.models import LLMAnalysis

    old = _verification(status=VerificationStatus.REJECTED, thread_id="th2")
    await repo.create(old)
    new = _verification(status=VerificationStatus.PENDING, thread_id="th2")
    await repo.create(new)

    analysis = LLMAnalysis(recommendation="accept", confidence=0.9, reasoning="looks good")
    await repo.set_llm_analysis("th2", analysis)

    all_docs = await repo.get_all_for_user("u1", "g1")
    pending_doc = next(d for d in all_docs if d.status == VerificationStatus.PENDING)
    rejected_doc = next(d for d in all_docs if d.status == VerificationStatus.REJECTED)
    assert pending_doc.llm_analysis is not None
    assert rejected_doc.llm_analysis is None


async def test_request_resubmission_clears_final_role_type(repo):
    v = _verification(status=VerificationStatus.REJECTED, thread_id="th3")
    v.final_role_type = VerificationType.REJECTED
    await repo.create(v)

    updated = await repo.request_resubmission(
        thread_id="th3", mod_id="mod1", mod_username="mod#0001", reason="be more specific"
    )
    assert updated is not None
    assert updated.status == VerificationStatus.RESUBMISSION_REQUESTED
    assert updated.final_role_type is None
    assert updated.resubmission_reason == "be more specific"


async def test_request_resubmission_rejects_already_resolved_doc(repo):
    v = _verification(status=VerificationStatus.ACCEPTED, thread_id="th4")
    await repo.create(v)
    updated = await repo.request_resubmission(
        thread_id="th4", mod_id="mod1", mod_username="mod#0001", reason="x"
    )
    assert updated is None
