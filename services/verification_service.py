"""
VerificationService — orchestrates submission logic.

Sits between the modal (Discord layer) and VerificationRepository (DB).
Owns: duplicate checking, word-count validation, document creation.
Post-submission side effects (threads, roles, logs) belong to ReviewService.
"""
from typing import List, Optional, Tuple

import discord

from db.models import (
    GuildConfig,
    QuestionAnswer,
    Verification,
    VerificationType,
)
from db.verification_repo import VerificationRepository
from utils.validators import validate_answers
from utils.logger import get_logger

log = get_logger(__name__)


class VerificationService:
    def __init__(self, repo: VerificationRepository) -> None:
        self._repo = repo

    async def submit(
        self,
        guild: discord.Guild,
        user: discord.Member,
        verification_type: VerificationType,
        raw_answers: List[str],
        config: GuildConfig,
        pre_answers: Optional[List[QuestionAnswer]] = None,
        modal_questions: Optional[List[str]] = None,
        ) -> Tuple[bool, str, Optional[Verification], Optional[Verification]]: ### adding additional for fetching previous record if they exist


        """
        Validate and persist a new verification submission.

        Returns:
            (success: bool, error_message: str, verification: Optional[Verification])
        """
        user_id = str(user.id)
        guild_id = str(guild.id)

        # 1. Duplicate guard
        existing = await self._repo.get_pending(user_id, guild_id)
        if existing:
            log.info(f"Submission dismissed: {user_id} already has a pending verification.")
            return (
                False,
                "You already have a pending verification. "
                "Please wait for the mod team to review it.",
                None,
                None, ##### 
            )



        ## check previous verificatoin 

        previous_verification = await self._repo.get_latest_verification(user_id, guild_id)
        
        if previous_verification: 
            log.info(f"Old record found: Previous verification document found for {user_id}")


        # 2. Select the correct question set
        questions = (
            config.visitor_questions
            if verification_type == VerificationType.VISITOR
            else config.fan_questions
        )

        # 3. Word-count validation
        result = validate_answers(
            answers=raw_answers,
            questions=questions,
            word_min=config.word_min,
            word_max=config.word_max,
        )
        if not result.valid:
            error_text = "\n".join(f"• {e}" for e in result.errors)
            return False, error_text, None, None ### 


        # 4. Build QuestionAnswer objects
        label_questions = modal_questions or questions #### questions
        qa_list: List[QuestionAnswer] = [
            QuestionAnswer(
                question=q,
                answer=a,
                word_count=len(a.strip().split()),
            )
            for q, a in zip(label_questions, raw_answers)
        ]

        # 5. Persist
        all_qa = (pre_answers or []) + qa_list
        verification = Verification(
            user_id=user_id,
            guild_id=guild_id,
            username=str(user),
            verification_type=verification_type,
            answers=all_qa,
        )
        await self._repo.create(verification)

        log.info(
            "Submission accepted: user=%s guild=%s type=%s",
            user_id, guild_id, verification_type.value,
        )

        ### returning previous_verification if it exists
        return True, "", verification, previous_verification
