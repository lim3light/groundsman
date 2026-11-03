# Groundsman — Architecture

## Overview

Groundsman is a Discord verification bot for a Real Madrid fan server. It provides tiered verification paths (Visitor and Fan), AI-assisted decision making via an LLM, and a full human moderator review system. The bot is designed for production use: async-first, fault-tolerant side effects, and structured AI output validation.

**Stack:** Python 3.11 · discord.py · Motor (async MongoDB) · OpenRouter (LLM) · httpx · Docker · MongoDB Atlas

---

## High-Level Component Map

```
Discord Gateway
      │
      ▼
┌─────────────────────────────────────────────────────────┐
│                     Discord Layer                        │
│                                                          │
│  VerificationView (persistent)                           │
│    ├── visitor_button → VerificationModal                │
│    └── fan_button    → FanPreCheckView                   │
│                            ├── no  → VerificationModal   │
│                            └── yes → DualTeamModal       │
│                                                          │
│  ReviewView (per-thread)                                 │
│    ├── ManualDecisionSelect (dropdown)                   │
│    └── AI Analyze → AIConfirmView                        │
│                                                          │
│  FlagBypassView (on flag-log embed)                       │
│    └── Allow & Submit → submit(bypass_filter=True)        │
│                                                          │
│  Cogs: SetupCog · ReviewCog · DebugCog                   │
└──────────────┬──────────────────────────────────────────┘
               │
               ▼
┌─────────────────────────────────────────────────────────┐
│                    Service Layer                          │
│                                                          │
│  VerificationService          ReviewService              │
│    ├── duplicate check          ├── create_review_thread │
│    ├── content filter           ├── fast_track logic     │
│    ├── word-count validation    ├── _try_auto_finalize   │
│    ├── QuestionAnswer build     ├── finalize()           │
│    └── Verification.create      └── side effects:       │
│                                     _assign_role         │
│                                     _post_log            │
│                                     _post_welcome        │
│                                     _post_rejection_notice│
│                                     _archive_thread      │
└───────────┬──────────────────────────────┬──────────────┘
            │                              │
            ▼                              ▼
┌─────────────────────┐      ┌────────────────────────────┐
│   Persistence Layer │      │        AI Layer             │
│                     │      │                             │
│  VerificationRepo   │      │  OpenRouterClient           │
│  GuildConfigRepo    │      │    ├── round-robin keys     │
│  Motor / Atlas      │      │    ├── structured schema    │
│  Indexes:           │      │    ├── _parse_and_validate  │
│   user_guild_status │      │    └── LLMAnalysis model    │
│   thread_id (sparse)│      │                             │
│   guild_id (unique) │      │  SYSTEM_PROMPT_FAN          │
└─────────────────────┘      │  SYSTEM_PROMPT_VISITOR      │
                             └────────────────────────────┘

┌─────────────────────────────────────────────────────────┐
│                     Utility Layer                        │
│  filter.py   — slur detection, link detection,          │
│                leetspeak normalization, unidecode        │
│  validators.py — word-count validation                  │
│  logger.py   — RotatingFileHandler + stdout             │
│  profile.py  — fetch avatar/banner/clan_tag for AI       │
│                image analysis + Verification record      │
└─────────────────────────────────────────────────────────┘
```

---

## Verification Flows

### 1. Visitor Flow

```
User clicks "Verify as Visitor"
  │
  ├── Account age check (config.min_account_age_days)
  │     └── FAIL → ephemeral, blocked
  │
  ├── Pending check (verification_repo.get_pending)
  │     └── EXISTS → ephemeral, blocked
  │
  └── VerificationModal (5 questions from config.visitor_questions)
          │
          └── on_submit → fetch_user_profile() (avatar/banner/clan_tag)
                        → VerificationService.submit()
                │
                ├── Duplicate guard (re-check)
                ├── Content filter (answers + username + display_name)
                │     └── FLAGGED → post_flag_log (async task, w/ FlagBypassView)
                │                   + block submission
                │                   → mod "Allow & Submit" → submit(bypass_filter=True)
                ├── Word count validation (word_min / word_max)
                └── Persist Verification document
                        │
                        └── ReviewService.create_review_thread()
                                │
                                ├── [fast_track] → fast-track path (see §3)
                                └── [normal] → thread + embed + @here + mod ping
                                                  └── [auto_mode] → _try_auto_finalize()
```

### 2. Fan Flow

```
User clicks "Verify as Madridista"
  │
  ├── Account age check
  ├── Pending check
  └── FanPreCheckView (ephemeral, 180s timeout)
        │
        ├── "No, Real Madrid only"
        │     └── VerificationModal (all fan_questions)
        │
        └── "Yes, I also support another club"
              └── DualTeamModal (single 5-field modal)
                    Layout:
                      [0] Other club name (short, no word validation)
                      [1] fan_questions[0]
                      [2] fan_questions[1]
                      [3] fan_questions[2]
                      [4] Fixed loyalty question
                    │
                    └── on_submit → VerificationService.submit()
                          └── team name stored as pre_answer (QuestionAnswer,
                                bypasses word count — proper noun)
```

**Discord constraint:** Modal → Modal chaining is not allowed by Discord's API.
`DualTeamModal` was introduced to avoid this: all 5 fields are captured in one
modal rather than chaining `TeamInputModal → VerificationModal`.

### 3. Fast-Track Flow (Returning Users)

Triggered when: `config.fast_track_enabled` is `True` AND a previous resolved
verification exists with `final_role_type` set.

```
create_review_thread() detects previous_verification.final_role_type is set
  │
  ├── Determine fast_status:
  │     FAN | VISITOR → ACCEPTED
  │     REJECTED      → REJECTED
  │
  ├── Create thread named "[FAST] username-xxxx"
  ├── DB resolve immediately (ReviewMethod.FAST_TRACK, bot as reviewer)
  ├── Post _fast_track_embed + @here + mod ping
  │
  └── asyncio.gather():
        _assign_role()
        _post_log()
        _post_welcome()
        _archive_thread()
        [if REJECTED] _post_rejection_notice()
```

**Fallback:** If the role configured for the previous `final_role_type` has been
deleted from guild config, fast-track is skipped and normal review proceeds.

### 4. Auto-Moderation Flow

```
create_review_thread() → normal thread created
  │
  └── [config.auto_mode = True]
        asyncio.create_task(_try_auto_finalize())  ← fire-and-forget

_try_auto_finalize():
  │
  ├── OpenRouterClient.analyze_verification()
  │     └── FAIL → post warning in thread, mods retain control
  │
  ├── set_llm_analysis() → persist to DB
  │
  ├── confidence < auto_confidence_threshold
  │     └── post low-confidence embed, mods decide manually
  │
  └── confidence ≥ threshold
        ├── determine status (accept/reject)
        ├── determine assigned_role_type from suggested_role
        └── ReviewService.finalize() → full side-effect pipeline
```

### 5. Manual Review Flow

```
ReviewView (posted in mod thread on submission):
  │
  ├── ManualDecisionSelect dropdown
  │     accept_visitor → finalize(VISITOR)
  │     accept_fan     → finalize(FAN)
  │     reject         → finalize(REJECTED)
  │
  └── AI Analyze button
        ├── OpenRouterClient.analyze_verification()
        ├── set_llm_analysis() → persist
        └── Post AIConfirmView:
              Confirm AI Decision  → finalize(LLM method)
              Override — Accept    → finalize(MANUAL method)
              Override — Reject    → finalize(MANUAL method)

/review slash commands (ReviewCog):
  accept_visitor / accept_fan / reject
  └── _get_thread_context() → fetches verification by thread_id
        └── ReviewService.finalize()

Note: /review commands do NOT block on already-resolved verifications —
      they can be used to override the latest decision.
```

### 6. Finalization Pipeline

`ReviewService.finalize()` is the single path for all decision types.

```
finalize(guild, thread, verification, status, reviewed_by, method, config, assigned_role_type):
  │
  ├── effective_role_type:
  │     ACCEPTED → assigned_role_type or verification_type
  │     REJECTED → VerificationType.REJECTED (always explicit, never None)
  │
  ├── verification_repo.resolve()  ← DB write first
  │
  ├── guild.get_member() / fetch_member()
  │
  └── asyncio.gather(return_exceptions=True):
        _assign_role()        ← strip holding + stale outcome roles, then add
        _post_log()           ← private log channel embed
        _post_welcome()       ← welcome channel (accepted only)
        _archive_thread()     ← lock + archive mod thread
        [if REJECTED]
        _post_rejection_notice() ← mention in public_log_channel
```

Side effects are independent and concurrent. A failure in `_post_welcome` does
not block role assignment. All exceptions are logged per-label.

---

## Content Filter

`utils/filter.py` runs synchronously inside `VerificationService.submit()` before
any DB write.

**Pipeline:**
1. `unidecode()` for Unicode normalization (transliteration)
2. NFKC normalization
3. Lowercase
4. Leetspeak substitution via `str.maketrans` (`0→o`, `1→i`, `3→e`, etc.)
5. Repeated character collapse (`aaaa → a`)
6. Strip all non-alphanumeric characters
7. Substring match against `_BASELINE_TERMS`
8. Link detection via TLD-aware regex on the pre-transliteration text

**Scope:** Applied to all answer text + `user.name` + `user.display_name`.

**On flag:**
- Submission is blocked immediately (user sees generic rejection)
- `post_flag_log()` is fired as an `asyncio.create_task` — async, does not
  hold up the interaction response
- The flag-log embed carries a `FlagBypassView` (`bot/views/flag_log_view.py`).
  If a mod judges the flag a false positive (e.g. a slur substring inside an
  unrelated username), clicking **Allow & Submit** re-runs
  `VerificationService.submit()` with `bypass_filter=True` — the filter step
  is skipped entirely and the original raw answers are submitted on the
  user's behalf, then `post_bypass_notice()` posts a generic "under review"
  notice to the public log channel (no flag details are shown to the user).

**⚠ Known risk:** `asyncio.create_task` without task retention is a GC
cancellation risk. The flag log task should be moved into a retained task set
(centralized `_spawn()` helper) to guarantee delivery under load.

---

## AI Layer

**Client:** `ai/openrouter_client.py` → `OpenRouterClient`

**Key design decisions:**

| Decision | Implementation |
|---|---|
| Structured output | `response_format.json_schema` enforced at API level |
| Output validation | `_parse_and_validate()` validates recommendation, confidence range, schema |
| Key rotation | Per-guild round-robin via `_counters: dict[str, int]` |
| Fallback | `RuntimeError` on any failure → mods retain full manual control |
| Prompt split | `SYSTEM_PROMPT_FAN` vs `SYSTEM_PROMPT_VISITOR` — different loyalty rules |
| Image analysis | Optional `image_urls` (avatar/banner) switch the request to multimodal content and `settings.OPENROUTER_VISION_MODEL` instead of the text-only `settings.OPENROUTER_MODEL` |
| Clan tag context | Optional `clan_tag` (Discord server tag) appended to the user prompt |

**Fan prompt hard rules (in priority order):**
1. Barcelona / Atletico Madrid supporter → always reject (confidence 1.0)
2. Dual-club loyalty to European club → always reject (confidence 1.0)
3. Gibberish filler words → always reject (confidence 1.0)
4. Barcelona / Atletico imagery in avatar or banner → always reject (confidence 1.0)
5. Other rival club imagery → flagged in `red_flags`, confidence lowered below 0.75

**Visitor prompt:** No loyalty rule. Visitors may support any club. Rival
imagery is flagged (not auto-rejected) and lowers confidence.

Both `ReviewView.ai_analyze_btn()` and `ReviewService._try_auto_finalize()`
pass `image_urls=[verification.avatar_url, verification.banner_url]` and
`clan_tag=verification.clan_tag` — these are populated at submission time by
`utils/profile.py::fetch_user_profile()`.

**`LLMAnalysis` schema:**
```python
recommendation: str    # "accept" | "reject"
confidence: float      # 0.0 – 1.0
reasoning: str         # 2-4 sentences
suggested_role: Optional[str]  # "visitor" | "fan" | None
red_flags: List[str]
raw_response: str      # stored for audit
```

---

## Database Schema

### Collection: `verifications`

```
user_id: str
guild_id: str
username: str
verification_type: "visitor" | "fan"
final_role_type: "visitor" | "fan" | "rejected" | null
answers: [{ question, answer, word_count }]
status: "pending" | "accepted" | "rejected" | "expired"
avatar_url: str | null           # populated by utils/profile.py at submission
banner_url: str | null
clan_tag: str | null
thread_id: str | null
reviewed_by: str | null          # Discord user ID
reviewed_by_username: str | null
reviewed_at: datetime | null
review_method: "manual" | "llm" | "fast_track" | null
llm_analysis: { recommendation, confidence, reasoning,
                suggested_role, red_flags, raw_response } | null
created_at: datetime
updated_at: datetime
```

**Indexes:**
- `(user_id, guild_id, status)` → `user_guild_status` — pending check
- `thread_id` sparse → `thread_id` — review interaction lookup
- No partial unique index yet; duplicate guard is read-then-write (TOCTOU risk
  under high concurrency — see Known Issues)

### Collection: `guild_config`

```
guild_id: str                      (unique index)
mod_role_ids: [str]
visitor_questions: [str]
fan_questions: [str]
openrouter_keys: [str]
roles_to_remove: [str]
visitor_role_id: str | null
fan_role_id: str | null
rejected_role_id: str | null
fast_track_enabled: bool           default: true
min_account_age_days: int          default: 0
auto_mode: bool                    default: false
auto_confidence_threshold: float   default: 0.75
verification_channel_id: str | null
mod_review_channel_id: str | null
public_log_channel_id: str | null
log_channel_id: str | null
welcome_channel_id: str | null
verification_message_id: str | null
word_min: int                      default: 5
word_max: int                      default: 60
created_at: datetime
updated_at: datetime
```

`GuildConfigRepository.set_field()` uses `$setOnInsert` so partial patches are
safe even before the guild document exists.

---

## Bot Initialization (`bot/bot.py`)

```
VerificationBot.setup_hook():
  1. init_db()               → Motor client + ensure indexes
  2. Instantiate repos       → GuildConfigRepository, VerificationRepository
  3. Instantiate OpenRouterClient
  4. Instantiate services    → VerificationService, ReviewService
  5. add_view(VerificationView)   ← persistent view registration (survives restarts)
  6. load_extension() × 3   → SetupCog, ReviewCog, DebugCog
  7. tree.sync()             → guild sync (if GUILD_ID set) or global
```

**Persistent view:** `VerificationView` is registered with dummy deps at startup
so its `custom_id`s (`verify_visitor_btn`, `verify_fan_btn`) are recognised
after a restart. Real deps (repos, services) are injected via the bot's
attributes when an interaction fires.

---

## Slash Command Surface

### `/configure` (SetupCog, admin-gated)

| Command | Purpose |
|---|---|
| `roles` | Set visitor / fan / rejected role IDs |
| `remove_roles` | Roles stripped from user on any finalization |
| `ping_mod_roles` | Roles pinged on new review threads, filter flags and severe AI rejections (misogyny/racism/violence/other toggles) |
| `channels` | Set mod-review, log, welcome, public-log channels |
| `openrouter_keys` | 1–5 API keys, round-robin rotation |
| `auto_mode` | Enable LLM auto-finalization + confidence threshold |
| `fast_track` | Toggle returning-user fast-track |
| `min-account-age` | Minimum Discord account age in days |
| `questions_fans` | 3–5 fan verification questions |
| `visitor_questions` | 3–5 visitor verification questions |
| `wordlimits` | Per-answer word count min/max |
| `view` | Paginated embed of full guild config (2 pages) |

### `/review` (ReviewCog, mod-gated)

| Command | Purpose |
|---|---|
| `accept_visitor` | Accept user in current thread as Visitor |
| `accept_fan` | Accept user in current thread as Fan |
| `reject` | Reject user in current thread |
| `lookup <user_id>` | All verification records for a user, paginated |

### `/setup_verification`

Posts persistent verification embed + registers `VerificationView` in channel.
Persists `verification_channel_id` and `verification_message_id` to guild config.

### `/debug` (DebugCog, owner-only)

| Command | Purpose |
|---|---|
| `errors [count]` | Show last N ERROR/CRITICAL log records (inline or as file) |
| `download [lines]` | Download tail of `bot.log` as attachment |

---

## Role Assignment Logic

```
_assign_role(guild, member, status, verification_type, config):
  1. Strip roles_to_remove (holding roles — e.g. "Unverified")
  2. Strip stale outcome roles (visitor/fan/rejected except the one being granted)
     → enables clean override when /review overrides a previous decision
  3. Add the new outcome role
```

This order (strip → assign) ensures mods can override AI decisions cleanly via
`/review accept_fan` even if the user was previously auto-accepted as visitor.

---

## Logging

`utils/logger.py` configures each named logger with:
- **stdout:** `INFO` and above, formatted with timestamp + level + module
- **File:** `DEBUG` and above, `RotatingFileHandler` (10MB per file, 5 backups)

Log path: `logs/bot.log`

`/debug errors` and `/debug download` expose these logs to the bot owner in Discord
without requiring SSH access to the droplet.

---