from datetime import datetime
from typing import Optional, final, List

from motor.motor_asyncio import AsyncIOMotorDatabase

from db.models import (
    LLMAnalysis,
    ReviewMethod,
    Verification,
    VerificationStatus,
    VerificationType,
)
from utils.logger import get_logger

log = get_logger(__name__)

# PENDING = first decision; ACCEPTED/REJECTED = mod override of an earlier decision
_RESOLVABLE_STATUSES = (
    VerificationStatus.PENDING.value,
    VerificationStatus.ACCEPTED.value,
    VerificationStatus.REJECTED.value,
)




class VerificationRepository:
    def __init__(self, db: AsyncIOMotorDatabase) -> None:
        self._col = db.verifications

    async def create(self, verification: Verification) -> str:
        """Insert a new verification document. Returns inserted_id as str."""
        payload = verification.model_dump()
        result = await self._col.insert_one(payload)
        log.info(
            "Verification created: user=%s guild=%s type=%s",
            verification.user_id,
            verification.guild_id,
            verification.verification_type,
        )
        return str(result.inserted_id)


    async def get_pending(
        self, user_id: str, guild_id: str
    ) -> Optional[Verification]:
        """Returns an existing pending verification for this user, if any."""
        doc = await self._col.find_one(
            {
                "user_id": user_id,
                "guild_id": guild_id,
                "status": VerificationStatus.PENDING.value,
            }
        )
        if doc is None:
            return None
        doc.pop("_id", None)
        return Verification(**doc)

    #### fetching previous answers if they exist
    async def get_latest_verification(
        self, user_id: str, guild_id: str,
    ) -> Optional[Verification]:
        """find the latest previous submission of the user"""

        doc = await self._col.find_one(
            {
                "user_id": user_id,
                "guild_id": guild_id
            },
            sort = [("created_at", -1)] ### indexed queries 
        )
        if doc is None:
            return None

        doc.pop("_id", None)

        return Verification(**doc)


    async def get_pending_by_guild(self, guild_id: str) -> List[Verification]:
        """All PENDING verifications for a guild, oldest first."""
        cursor = self._col.find(
            {"guild_id": guild_id, "status": VerificationStatus.PENDING.value}
        ).sort("created_at", 1)

        out: List[Verification] = []
        async for doc in cursor:
            doc.pop("_id", None)
            out.append(Verification(**doc))
        return out

    async def get_all_for_user(
        self, user_id: str, guild_id: str
    ) -> List[Verification]:
        """All verification records for a user in a guild, newest first."""
        cursor = self._col.find(
            {"user_id": user_id, "guild_id": guild_id}
        ).sort("created_at", -1)
    
        out: List[Verification] = []
        async for doc in cursor:
            doc.pop("_id", None)
            out.append(Verification(**doc))
        return out
    



    async def get_by_thread(self, thread_id: str) -> Optional[Verification]:
        """Fetch the most recent verification for a thread (resubmissions reuse the same thread)."""
        cursor = self._col.find({"thread_id": thread_id}).sort("created_at", -1).limit(1)
        doc = await cursor.to_list(length=1)
        if not doc:
            return None
        doc[0].pop("_id", None)
        return Verification(**doc[0])

    async def set_thread_id(self, user_id: str, guild_id: str, thread_id: str) -> None:
        await self._col.update_one(
            {
                "user_id": user_id,
                "guild_id": guild_id,
                "status": VerificationStatus.PENDING.value,
            },
            {"$set": {"thread_id": thread_id, "updated_at": datetime.utcnow()}},
        )

    async def set_llm_analysis(
        self, thread_id: str, analysis: LLMAnalysis
    ) -> None:
        await self._col.update_one(
            {"thread_id": thread_id, "status": VerificationStatus.PENDING.value},
            {
                "$set": {
                    "llm_analysis": analysis.model_dump(),
                    "updated_at": datetime.utcnow(),
                }
            },
        )
    async def resolve(
        self,
        thread_id: str,
        status: VerificationStatus,
        reviewed_by: str,
        reviewed_by_username: str,
        method: ReviewMethod,
        final_role_type: Optional[VerificationType] = None,

    ) -> Optional[Verification]:
        """
        Mark a verification as accepted/rejected, or override a previous decision.
        Only ever touches the newest doc in the thread — resubmissions reuse the
        thread, so older docs there are history and must stay untouched.
        Returns the updated verification document.
        """
        # _id tiebreak: created_at is stored at ms precision, ObjectIds increase per insert
        latest = await self._col.find_one(
            {"thread_id": thread_id}, sort=[("created_at", -1), ("_id", -1)]
        )
        if latest is None or latest["status"] not in _RESOLVABLE_STATUSES:
            return None

        now = datetime.utcnow()
        result = await self._col.find_one_and_update(
            # status re-checked so a concurrent resubmission/expiry isn't overwritten
            {"_id": latest["_id"], "status": latest["status"]},
            {
                "$set": {
                    "status": status.value,
                    "reviewed_by": reviewed_by,
                    "reviewed_by_username": reviewed_by_username,
                    "review_method": method.value,
                    "reviewed_at": now,
                    "updated_at": now,
                    "final_role_type": final_role_type.value if final_role_type else None,
                }
            },
            return_document=True,
        )
        if result is None:
            return None
        result.pop("_id", None)
        log.info(
            "Verification resolved: thread=%s status=%s by=%s method=%s",
            thread_id,
            status.value,
            reviewed_by_username,
            method.value,
        )
        return Verification(**result)


##################### resubmission request function

    async def request_resubmission(
        self,
        thread_id: str,
        mod_id: str,
        mod_username: str,
        reason: str,
    ) -> Optional[Verification]:
        now = datetime.utcnow()
        result = await self._col.find_one_and_update(
            {
                "thread_id": thread_id,
                "status": {"$in": [
                    VerificationStatus.PENDING.value,
                    VerificationStatus.REJECTED.value,
                ]},
            },
            {
                "$set": {
                    "status": VerificationStatus.RESUBMISSION_REQUESTED.value,
                    "final_role_type": None,
                    "reviewed_by": mod_id,
                    "reviewed_by_username": mod_username,
                    "reviewed_at": now,
                    "updated_at": now,
                    "resubmission_reason": reason,
                }
            },
            return_document=True,
        )
        if result is None:
            return None
        result.pop("_id", None)
        log.info("Resubmission requested: thread=%s by=%s", thread_id, mod_username)
        return Verification(**result)
