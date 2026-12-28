from datetime import datetime
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field


######### pre-modal

class QuestionType(str, Enum):
    TEXT = "text"
    SELECT = "select"          # shown as pre-modal ephemeral Select
    MULTI_SELECT = "multi"     # shown as pre-modal ephemeral Select (multi-values)

class QuestionOption(BaseModel):
    label: str
    value: str
    follow_up_question: Optional[str] = None   # injected into modal if selected

class Question(BaseModel):
    id: str
    type: QuestionType
    text: str
    options: List[QuestionOption] = []          # only for select/multi
    required: bool = True
    order: int


########### 
class VerificationType(str, Enum):
    VISITOR = "visitor"
    FAN = "fan"
    REJECTED = "rejected"


class VerificationStatus(str, Enum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    EXPIRED = "expired"
    RESUBMISSION_REQUESTED = "resubmission_requested"  


class ReviewMethod(str, Enum):
    MANUAL = "manual"
    LLM = "llm"
    FAST_TRACK = "fast_track"  ##### feature req -- adding for existing record
    PENA = "pena_invite"  ##### feature req -- peña invite link auto-accept


class QuestionAnswer(BaseModel):
    question: str
    answer: str
    word_count: int


class RejectionCategory(str, Enum):
    MISOGYNY = "misogyny"
    RACISM = "racism"
    VIOLENCE = "violence"  # death threats, violent hostility
    OTHER = "other"


class LLMAnalysis(BaseModel):
    recommendation: str          # "accept" | "reject"
    confidence: float             # 0.0 – 1.0
    reasoning: str
    suggested_role: Optional[str] = None   # "visitor" | "fan" | null
    rejection_category: Optional[RejectionCategory] = None  # set only on reject
    red_flags: List[str] = Field(default_factory=list)
    raw_response: str = ""        


class Verification(BaseModel):
    user_id: str
    guild_id: str
    username: str
    verification_type: VerificationType
    final_role_type: Optional[VerificationType] = None ### record ### comma at end make a tuple
    answers: List[QuestionAnswer]
    status: VerificationStatus = VerificationStatus.PENDING
    avatar_url: Optional[str] = None
    banner_url: Optional[str] = None
    clan_tag: Optional[str] = None
    resubmission_reason: Optional[str] = None
    thread_id: Optional[str] = None
    reviewed_by: Optional[str] = None
    reviewed_by_username: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    review_method: Optional[ReviewMethod] = None
    llm_analysis: Optional[LLMAnalysis] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class GuildConfig(BaseModel):
    guild_id: str
    mod_role_ids: List[str] = Field(default_factory=list) ### for notifs
    visitor_questions: List[str] = Field(default_factory=list)
    fan_questions: List[str] = Field(default_factory=list)
    openrouter_keys: List[str] = Field(default_factory=list) ### adding list to store guild wise open router keys
    openrouter_model: Optional[str] = None  # falls back to settings.OPENROUTER_MODEL when unset
    openrouter_vision_model: Optional[str] = None  # falls back to settings.OPENROUTER_VISION_MODEL when unset
    openrouter_backup_model: Optional[str] = None  # falls back to settings.OPENROUTER_BACKUP_MODEL when unset
    extra_context: Optional[str] = None  # appended to the LLM system prompt — fills knowledge-cutoff gaps
    roles_to_remove: List[str] = Field(default_factory=list) ### roles to be removed
    visitor_role_id: Optional[str] = None
    fan_role_id: Optional[str] = None
    rejected_role_id: Optional[str] = None
    pena_section_enabled: bool = False  ### feature req -- peña invite gate
    pena_links: List[str] = Field(default_factory=list)  ### presaved peña invite links to match against
    pena_role_ids: List[str] = Field(default_factory=list)  ### extra roles granted on top of fan_role
    fast_track_enabled: bool = True
    mod_ping_failures_only: bool = False
    severe_ping_categories: List[str] = Field(
        default_factory=lambda: ["misogyny", "racism", "violence"]
    )  # AI rejection categories that ping mods
    min_account_age_days: int = 0
    auto_mode: bool = False
    auto_confidence_threshold: float = 0.75
    verification_channel_id: Optional[str] = None
    mod_review_channel_id: Optional[str] = None
    public_log_channel_id: Optional[str] = None
    log_channel_id: Optional[str] = None
    welcome_channel_id: Optional[str] = None  # fan welcome channel
    welcome_visitor_channel_id: Optional[str] = None
    verification_message_id: Optional[str] = None
    word_min: int = 5
    word_max: int = 60
    beta_features: List[str] = Field(default_factory=list) ### unproven/experimental features, toggled via /debug beta
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
