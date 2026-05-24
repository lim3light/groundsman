# Discord Verification Bot

A production-grade Discord verification bot with AI-assisted moderation. Users submit verification answers through Discord modals; moderators review via thread-based UI with optional LLM analysis and configurable full automation.

Built with **discord.py**, **Motor** (async MongoDB), and **OpenRouter** (any OpenAI-compatible LLM).

---

## Features

- **Two verification paths** — Visitor and RM Fan, each with independent question sets
- **Fan pre-check gate** — ephemeral "other club?" question before the fan modal, with a dedicated dual-team modal that injects a loyalty question and enforces the loyalty rule in the LLM prompt
- **Thread-based mod review** — private thread per submission with submission embed, answer history, and previous verification record
- **Manual review** — dropdown (Accept as Visitor / Accept as RM Fan / Reject) directly in the review thread
- **AI review** — one-click LLM analysis with recommendation, confidence score, reasoning, and red flags; mod confirms or overrides
- **Auto-moderation** — optional mode where the bot finalizes decisions autonomously when LLM confidence meets a configurable threshold
- **Per-guild API key rotation** — up to 5 OpenRouter keys per guild, round-robin rotated; falls back to the env key
- **Role management** — grant result roles on decision; strip configurable holding roles on any finalization
- **Verification history** — previous submission status shown in every review embed
- **Slash command fallback** — `/review` commands allow mods to accept/reject directly if the bot restarted and thread buttons are dead
- **Full per-guild config** — channels, roles, questions, word limits, auto-mode threshold — all configurable without touching code

---

## Requirements

- Python 3.10+
- MongoDB 5.0+ (or Atlas)
- A Discord bot application with **Server Members** and **Message Content** intents
- An [OpenRouter](https://openrouter.ai) API key (free tier works)

---

## Installation

```bash
git clone <repo-url>
cd <repo-dir>
pip install -r requirements.txt
cp env.example .env
# Edit .env with your credentials
python main.py
```

---

## Environment Variables

```env
# Discord (any of these names work)
DISCORD_TOKEN=your_bot_token_here

# MongoDB
MONGO_URI=mongodb://localhost:27017
MONGO_DB_NAME=verificationbot

# OpenRouter
OPENROUTER_API_KEY=your_openrouter_key_here
OPENROUTER_MODEL=meta-llama/llama-3.1-8b-instruct:free

# Optional — enables instant guild-scoped command sync during development
GUILD_ID=your_guild_id_here
```

---

## Discord Bot Setup

In the [Discord Developer Portal](https://discord.com/developers/applications):

1. Create an application → Bot
2. Enable **Server Members Intent** and **Message Content Intent**
3. OAuth2 → URL Generator: scopes `bot` + `applications.commands`, permissions:
   - Manage Roles
   - Send Messages
   - Create Public Threads
   - Send Messages in Threads
   - Read Message History
   - Embed Links

---

## First-Time Server Setup

Run these slash commands **in order** after inviting the bot:

### 1. Configure channels

```
/configure channels
  mod_review: #mod-review
  log_channel: #mod-log
  welcome_channel: #welcome
```

### 2. Configure roles

```
/configure roles
  visitor_role: @Visitor
  fan_role: @RM Fan
  rejected_role: @Rejected
```

### 3. (Optional) Configure holding roles to strip on finalization

```
/configure remove_roles
  role1: @Unverified
```

### 4. (Optional) Customize questions

```
/configure visitor_questions q1:"..." q2:"..." q3:"..."
/configure questions_fans    q1:"..." q2:"..." q3:"..."
```

### 5. (Optional) Set word limits

```
/configure wordlimits minimum:5 maximum:60
```

### 6. Post the verification message

```
/setup_verification
```
Run this in the channel where users should verify. Posts the persistent Visitor / Fan buttons.

---

## AI & Auto-Moderation

### Manual AI analysis

In any review thread, click **🤖 AI Analyze**. The bot calls the LLM and posts an embed with recommendation, confidence, reasoning, and red flags. The mod then confirms or overrides.

### Auto-moderation

```
/configure auto_mode enabled:True confidence_threshold:85
```

When enabled, the bot runs AI analysis immediately after thread creation. If confidence meets or exceeds the threshold, it finalizes the decision automatically (role assignment, log, welcome, archive) with `review_method=LLM`. If confidence falls short, the analysis is posted in the thread and mods decide manually.

| Parameter | Range | Default |
|---|---|---|
| `confidence_threshold` | 50–100 | 80 |

All auto-decisions are recorded with `reviewed_by=bot` and `review_method=LLM` in the database for full audit trail.

### Per-guild API keys

```
/configure openrouter_keys key1:"sk-or-..." key2:"sk-or-..." ...
```

Up to 5 keys. Requests rotate round-robin through guild keys. Falls back to the env `OPENROUTER_API_KEY` if none are configured. Key state resets to index 0 on bot restart (acceptable — rotation resumes immediately).

---

## Manual Review Fallback

`ReviewView` (the dropdown buttons in mod threads) is **not a persistent view** — it is created per-submission and lives in memory. If the bot restarts, those buttons become non-functional.

Use the `/review` slash commands as a fallback:

```
/review accept_visitor   # in the relevant review thread
/review accept_fan
/review reject
```

These commands look up the pending verification by thread ID and call the same `ReviewService.finalize()` path as the buttons. The idempotency guard prevents double-processing.

---

## Role Assignment Logic

On any finalization:

1. **ACCEPTED** → grant `visitor_role_id` or `fan_role_id` based on `final_role_type` (which reflects the mod's explicit decision, not the user's application type)
2. **REJECTED** → grant `rejected_role_id` (if configured)
3. **Always** → strip any roles listed in `roles_to_remove` (idempotent — roles the member doesn't hold are skipped silently)

`final_role_type` is stored separately from `verification_type`, so a user who applied as Fan but was accepted as Visitor is recorded correctly in both the database and the log embed.

---

## Logging

Structured log lines to **stdout** (INFO+) and **logs/bot.log** (DEBUG+).

Format: `YYYY-MM-DD HH:MM:SS | LEVEL    | module | message`

Key log events: submission accepted/rejected, thread created, LLM analysis result, verification finalized, role assigned/stripped, auto-mode decision.

---

## Project Structure

```
.
├── main.py                          # Entry point
├── config.py                        # Pydantic settings + question defaults
├── bot/
│   ├── bot.py                       # VerificationBot — wiring + lifecycle
│   ├── cogs/
│   │   ├── setup_cog.py             # /setup_verification + /configure
│   │   └── review_cog.py            # /review fallback commands
│   ├── views/
│   │   ├── verification_view.py     # Persistent Visitor / Fan buttons
│   │   ├── fan_pre_check_view.py    # Ephemeral pre-check + DualTeamModal
│   │   └── review_view.py           # ReviewView + AIConfirmView
│   └── modals/
│       ├── verification_modal.py    # Standard Q&A modal
│       └── team_input_modal.py      # Legacy single-field team modal
├── services/
│   ├── verification_service.py      # Submit orchestration
│   └── review_service.py            # Thread creation, finalization, side effects
├── ai/
│   └── openrouter_client.py         # LLM calls, prompt selection, JSON validation
├── db/
│   ├── models.py                    # Pydantic models
│   ├── mongo_client.py              # Motor init + index creation
│   ├── verification_repo.py         # Verification CRUD
│   └── guild_config_repo.py         # GuildConfig CRUD
└── utils/
    ├── logger.py                    # Dual-handler logger
    └── validators.py                # Word-count validation
```

---

## Architecture Summary

The bot follows a strict layered architecture:

```
Discord Layer (views, modals, cogs)
        ↓
Service Layer (VerificationService, ReviewService)
        ↓
Repository Layer (VerificationRepo, GuildConfigRepo)
        ↓
MongoDB via Motor (async)
```

The AI client (`OpenRouterClient`) is called from the service layer only. It never directly writes to Discord or the database — it returns a validated `LLMAnalysis` object or raises `RuntimeError`. All finalization side effects (role assign, log post, welcome post, thread archive) run concurrently via `asyncio.gather` with `return_exceptions=True` so a failure in one does not block the others.

See [ARCHITECTURE.md](ARCHITECTURE.md) for full component diagrams, data flow, and failure-handling tables.

---

## Known Limitations

- `ReviewView` buttons die on bot restart — use `/review` commands as fallback
- No TTL / auto-expiry for stale `PENDING` verifications
- No per-user rate limiting on submission attempts
- OpenRouter key rotation index is in-memory (resets to 0 on restart)
- `team_input_modal.py` is superseded by `DualTeamModal` inside `fan_pre_check_view.py` and can be removed

---

## Roadmap (v0.2)

- Persistent `ReviewView` (register with stable `custom_id` set)
- MongoDB TTL index for auto-expiry of pending verifications
- Per-user submission rate limiting
- Verification statistics dashboard (`/stats`)
- Webhook / external notifications on decisions
- Mutual server check for fan verification (Discord OAuth2)