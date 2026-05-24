# Architecture — Discord Verification Bot

## Overview

A production Discord bot for community verification with two review paths: **manual** (mod dropdown / slash commands) and **AI-assisted** (OpenRouter LLM) with optional **fully-automatic** finalization. All state lives in MongoDB; Discord interactions are fully async.

---

## Component Map

```
┌─────────────────────────────────────────────────────────────────┐
│                        Discord Gateway                          │
└──────────────────────────┬──────────────────────────────────────┘
                           │ interactions (buttons, modals, slash)
          ┌────────────────▼────────────────┐
          │         Discord Layer            │
          │                                  │
          │  VerificationView (persistent)   │  ← Visitor / Fan buttons
          │  FanPreCheckView  (ephemeral)    │  ← "Other club?" gate
          │  DualTeamModal                  │  ← 5-field fan modal
          │  VerificationModal              │  ← Standard modal
          │  ReviewView       (per-thread)  │  ← Mod dropdown + AI btn
          │  AIConfirmView    (per-thread)  │  ← Confirm / override
          │  ReviewCog        (slash cmds)  │  ← /review fallback
          │  SetupCog         (slash cmds)  │  ← /setup + /configure
          └─────┬──────────────────┬────────┘
                │                  │
   ┌────────────▼──────┐  ┌────────▼──────────────┐
   │ VerificationService│  │    ReviewService        │
   │                    │  │                         │
   │ • Duplicate guard  │  │ • Thread creation       │
   │ • Word validation  │  │ • LLM result posting    │
   │ • Doc construction │  │ • Auto-finalization     │
   │ • History lookup   │  │ • Role assign           │
   └────────┬───────────┘  │ • Log + welcome post    │
            │              │ • Thread archive         │
            │              └──────┬──────────────────┘
            │                     │
   ┌────────▼─────────────────────▼────────┐
   │            Persistence Layer           │
   │                                        │
   │  VerificationRepository                │
   │  GuildConfigRepository                 │
   │  Motor (async MongoDB driver)          │
   └────────────────────────────────────────┘
                           │
              ┌────────────▼────────────────┐
              │       OpenRouterClient       │
              │                              │
              │ • Round-robin key rotation   │
              │ • Prompt selection (fan/vis) │
              │ • JSON schema validation     │
              │ • RuntimeError on failure    │
              └──────────────────────────────┘
```

---

## Data Flow

### Submission — Visitor Path

```
User clicks "Verify as Visitor"
  → VerificationView._handle()
      → pending check (DB read)
      → GuildConfig load
      → VerificationModal opened (5 questions max)
          → on_submit → VerificationService.submit()
              → duplicate guard
              → word-count validation
              → Verification document created (status=PENDING)
              → previous verification fetched
          → ReviewService.create_review_thread()
              → mod-review thread created
              → submission embed posted (with history if any)
              → ReviewView (dropdown + AI button) attached
              → thread_id persisted to DB
              → if auto_mode → _try_auto_finalize() [background task]
```

### Submission — Fan Path

```
User clicks "Verify as RM Fan"
  → VerificationView._handle_fan()
      → pending check (DB read)
      → FanPreCheckView sent (ephemeral)
          → "Yes, I also support another club"
              → DualTeamModal (5 fields: team + 3 base Qs + loyalty Q)
                  → on_submit → VerificationService.submit()
                      [team name stored as pre_answer, bypasses word-count]
          → "No, Real Madrid only"
              → standard VerificationModal (all fan questions)
      [both paths] → ReviewService.create_review_thread()
```

### Manual Review

```
Mod selects from dropdown (ReviewView) or runs /review <action>
  → ReviewService.finalize()
      ├── VerificationRepository.resolve()   [DB update, status+final_role_type]
      ├── _assign_role()                     [grant result role + strip holding roles]
      ├── _post_log()                        [log channel embed]
      ├── _post_welcome()                    [welcome channel embed on ACCEPTED]
      └── _archive_thread()                  [thread locked + archived]
      [all four run concurrently via asyncio.gather — one failure doesn't block others]
```

### AI Review

```
Mod clicks "AI Analyze" (ReviewView)
  → OpenRouterClient.analyze_verification()
      → _pick_key() [round-robin guild keys or env fallback]
      → POST /chat/completions (fan or visitor system prompt)
      → _parse_and_validate() [strict JSON schema check]
      → LLMAnalysis stored to DB
  → AIConfirmView posted in thread
      → "Confirm AI Decision" → finalize() with method=LLM
      → "Override — Accept/Reject" → finalize() with method=MANUAL
```

### Auto-Moderation

```
[Background asyncio.Task spawned after thread creation when auto_mode=True]
  → OpenRouterClient.analyze_verification()
      → on failure: warning posted, mods retain control
  → LLMAnalysis stored to DB
  → if confidence < threshold:
      → analysis embed posted, manual review required
  → if confidence >= threshold:
      → finalize() called with reviewed_by=bot_member, method=LLM
      → label posted in thread (ACCEPTED / REJECTED + reasoning snippet)
```

---

## Persistence

### Collections

#### `verifications`

| Field | Type | Notes |
|---|---|---|
| `user_id` | str | Discord snowflake |
| `guild_id` | str | Discord snowflake |
| `username` | str | At time of submission |
| `verification_type` | enum | `visitor` / `fan` |
| `final_role_type` | enum? | What was actually granted (may differ from applied type) |
| `answers` | `[{question, answer, word_count}]` | All Q&A pairs |
| `status` | enum | `pending` / `accepted` / `rejected` / `expired` |
| `thread_id` | str? | Discord thread snowflake |
| `reviewed_by` | str? | Mod user ID or bot ID |
| `reviewed_by_username` | str? | Human-readable for logs |
| `review_method` | enum? | `manual` / `llm` |
| `llm_analysis` | object? | Full LLMAnalysis if AI was run |
| `reviewed_at` | datetime? | |
| `created_at` | datetime | |
| `updated_at` | datetime | |

**Indexes:**
- `(user_id, guild_id, status)` — duplicate pending check
- `(thread_id)` sparse — review interaction lookups

#### `guild_config`

| Field | Type | Notes |
|---|---|---|
| `guild_id` | str | Unique |
| `visitor_questions` | `[str]` | 3–5 questions |
| `fan_questions` | `[str]` | 3–5 questions |
| `openrouter_keys` | `[str]` | Guild-specific API keys (round-robin) |
| `roles_to_remove` | `[str]` | Holding role IDs stripped on any finalization |
| `visitor_role_id` | str? | |
| `fan_role_id` | str? | |
| `rejected_role_id` | str? | |
| `auto_mode` | bool | Default: `false` |
| `auto_confidence_threshold` | float | Default: `0.75` |
| `verification_channel_id` | str? | |
| `mod_review_channel_id` | str? | |
| `log_channel_id` | str? | |
| `welcome_channel_id` | str? | |
| `verification_message_id` | str? | |
| `word_min` | int | Default: 5 |
| `word_max` | int | Default: 60 |

**Index:** `(guild_id)` unique

---

## AI Layer

### Prompt Design

Two distinct system prompts:

- **SYSTEM_PROMPT_VISITOR** — evaluates coherence, genuine intent, spam signals
- **SYSTEM_PROMPT_FAN** — same as visitor plus **LOYALTY RULE**: if user declares support for a rival European club over Real Madrid → hard reject (confidence=1.0)

### Output Schema

```json
{
  "recommendation": "accept | reject",
  "confidence": 0.0–1.0,
  "reasoning": "2-4 sentences",
  "suggested_role": "visitor | fan | null",
  "red_flags": ["..."]
}
```

All fields validated before any action. Unknown or out-of-range values are coerced or raise `RuntimeError`, which falls back to manual review.

### Key Rotation

`OpenRouterClient._pick_key(guild_id, guild_keys)` — round-robin counter per guild, falls back to env `OPENROUTER_API_KEY` if no guild keys configured.

---

## View Lifecycle

| View | Persistence | Timeout | Notes |
|---|---|---|---|
| `VerificationView` | Persistent (`timeout=None`) | Never | Registered in `setup_hook`, survives restarts |
| `FanPreCheckView` | Ephemeral | 180s | Per-interaction, not registered |
| `DualTeamModal` | N/A (modal) | 300s | Submitted or timed out |
| `VerificationModal` | N/A (modal) | 300s | Submitted or timed out |
| `ReviewView` | In-memory per thread | Never | Created on submission; **not persistent** — lost on restart |
| `AIConfirmView` | In-memory per thread | 3600s | Created after AI analyze |

> **Known limitation:** `ReviewView` is not a registered persistent view. If the bot restarts, the mod-thread buttons become non-functional. The `/review` slash commands (`ReviewCog`) exist as a fallback for this case.

---

## Concurrency Model

- All DB and Discord operations are `async` via Motor + discord.py
- `asyncio.gather(..., return_exceptions=True)` used in `finalize()` — side effects run concurrently; individual failures are logged without blocking others
- Auto-moderation runs as `asyncio.create_task()` — fire-and-forget background task after thread creation, so it doesn't block the user's interaction response
- Bot startup uses sequential `await` for DB init → service wiring → cog loading → command sync

---

## Failure Handling

| Failure | Behaviour |
|---|---|
| LLM timeout / HTTP error | `RuntimeError` raised → `ReviewView` shows ephemeral error, manual review remains available |
| LLM invalid JSON | Same — caught in `_parse_and_validate()` |
| Auto-mode LLM failure | Warning posted in thread, mods retain full control |
| Auto-mode below threshold | Analysis embed posted, flagged as requiring manual review |
| Member left server | `guild.fetch_member()` attempted; on failure, role assignment skipped, log still posted |
| Missing role config | Logged as warning, role step skipped; other side effects continue |
| Thread creation failure | Logged as error; user instructed to contact mods directly |
| Role/channel not found | Logged as error, step skipped silently |

---

## Slash Commands

### `/setup_verification`
Posts the persistent verification embed + buttons in the current channel. Persists `verification_channel_id` and `verification_message_id` to guild config.

### `/configure` group
| Subcommand | Purpose |
|---|---|
| `roles` | visitor / fan / rejected role IDs |
| `remove_roles` | up to 5 holding roles stripped on any finalization |
| `channels` | mod-review / log / welcome channels |
| `openrouter_keys` | 1–5 guild API keys for round-robin rotation |
| `auto_mode` | enable/disable LLM auto-finalization + confidence threshold |
| `questions_fans` | 3–5 fan verification questions |
| `visitor_questions` | 3–5 visitor verification questions |
| `wordlimits` | per-answer word count min/max |

### `/review` group *(fallback — requires `manage_roles`)*
| Subcommand | Purpose |
|---|---|
| `accept_visitor` | Manually accept pending verification in current thread as Visitor |
| `accept_fan` | Manually accept as RM Fan |
| `reject` | Reject pending verification in current thread |

---

## Module Structure

```
.
├── main.py                          # Entry point
├── config.py                        # Pydantic settings + defaults
├── bot/
│   ├── bot.py                       # VerificationBot — wiring + setup_hook
│   ├── cogs/
│   │   ├── setup_cog.py             # /setup_verification + /configure
│   │   └── review_cog.py            # /review fallback commands
│   ├── views/
│   │   ├── verification_view.py     # Persistent Visitor/Fan buttons
│   │   ├── fan_pre_check_view.py    # Ephemeral pre-check + DualTeamModal
│   │   └── review_view.py           # ReviewView + AIConfirmView
│   └── modals/
│       ├── verification_modal.py    # Standard Q&A modal
│       └── team_input_modal.py      # (legacy) single team input modal
├── services/
│   ├── verification_service.py      # Submit orchestration
│   └── review_service.py            # Thread + finalization + side effects
├── ai/
│   └── openrouter_client.py         # LLM calls, prompt selection, validation
├── db/
│   ├── models.py                    # Pydantic models (Verification, GuildConfig, …)
│   ├── mongo_client.py              # Motor init + index creation
│   ├── verification_repo.py         # Verification CRUD
│   └── guild_config_repo.py         # GuildConfig CRUD
└── utils/
    ├── logger.py                    # stdout (INFO) + file (DEBUG) logging
    └── validators.py                # Word-count validation
```

---

## Known Limitations & Planned Work

| Item | Status |
|---|---|
| `ReviewView` is not a persistent view — buttons die on restart | Mitigated by `/review` slash fallback |
| No TTL / auto-expiry on stale PENDING verifications | Planned (MongoDB TTL index) |
| No per-user rate limiting on submissions | Planned |
| `/review` commands have no idempotency check in cog (only via `_get_thread_context` status guard) | Acceptable for now |
| `team_input_modal.py` is superseded by `DualTeamModal` in `fan_pre_check_view.py` | Can be removed |
| OpenRouter key rotation state is in-memory — lost on restart | Acceptable; rotation resumes from index 0 |
| No webhook / external notification on decisions | Planned v0.2 |
| No verification statistics dashboard | Planned v0.2 |