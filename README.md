# Groundsman

A production-grade Discord verification bot for the Real Madrid fan server. Handles tiered user verification (Visitor and Fan paths) with AI-assisted moderation, automated fast-track decisions for returning users, and a full moderator review system.
See [CHANGELOG.md](CHANGELOG.md) for a full history of changes.
---

## Features

- **Two verification paths:** Visitor (general access) and Madridista (fan with full access)
- **Fan pre-check flow:** Asks if user supports another club; routes to a combined single-modal form to stay within Discord's API constraints
- **Content filter:** Blocks slurs, links, and leetspeak evasion before submission; flags username and display name too
- **Filter false-positive bypass:** Mods can push a flagged submission through from the flag-log embed ("Allow & Submit") without the user needing to resubmit
- **AI image analysis:** LLM review can also see the user's avatar/banner and Discord server tag, flagging rival club imagery (hard-reject for Barcelona/Atletico on the fan path)
- **Word count validation:** Per-answer min/max configurable per guild
- **Minimum account age gate:** Blocks new accounts from applying
- **Fast-track for returning users:** Auto-assigns previous role without mod queue
- **Auto-moderation:** LLM makes accept/reject decisions at a configurable confidence threshold; falls back to manual on low confidence or failure
- **Manual review:** Dropdown in mod thread + `/review` slash commands as fallback
- **AI analysis on demand:** Mods can trigger LLM analysis in any thread with a button
- **Role override:** Strip + reassign logic ensures clean overrides (mod `/review accept_fan` after an AI auto-accepted as visitor works correctly)
- **Rejection notice:** Rejected users get a mention in the public log channel
- **Per-guild config:** All settings (roles, channels, questions, keys, thresholds) stored in MongoDB per guild
- **OpenRouter key rotation:** Up to 5 API keys per guild, used round-robin
- **Debug commands:** Owner-only log viewing without SSH access

---

## Requirements

- Python 3.11+
- MongoDB (Atlas or self-hosted)
- Discord bot token with `members` and `message_content` intents
- OpenRouter API key

---

## Local Setup

```bash
git clone <repo>
cd groundsman

python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp env.example .env
# Edit .env — see Environment Variables below

python main.py
```

---

## Docker Setup

```bash
cp env.example .env
# Edit .env

docker compose up -d
```

The container uses `tini` as PID 1 and runs as a non-root user. Logs are written to `logs/bot.log` inside the container. Mount the `logs/` directory if you want persistent log access:

```yaml
volumes:
  - ./logs:/app/logs
```

---

## Environment Variables

| Variable | Required | Default | Notes |
|---|---|---|---|
| `DISCORD_TOKEN` | ✅ | — | Also accepted as `DISCORD_BOT_TOKEN` |
| `MONGO_URI` | ✅ | `mongodb://localhost:27017` | Atlas URI or local |
| `MONGO_DB_NAME` | | `verificationbot` | |
| `OPENROUTER_API_KEY` | ✅ | — | Fallback key; guild keys override per-request |
| `OPENROUTER_MODEL` | | `z-ai/glm-5.3:free` | Any OpenRouter model string |
| `OPENROUTER_VISION_MODEL` | | `qwen/qwen-2-vl-7b-instruct:free` | Used instead of `OPENROUTER_MODEL` when analyzing avatar/banner images |
| `OPENROUTER_BACKUP_MODEL` | | `nvidia/nemotron-3.5-super-vl:free` | Used for the remaining attempts after a 404, 429, 502 or 503; must accept images |
| `OPENROUTER_TIMEOUT` | | `30` | Seconds |
| `GUILD_ID` | | — | Set for instant guild-scoped slash command sync during dev |
| `OWNER_ID` | | — | Discord user ID for owner-only commands |

---

## First-Time Server Setup

After inviting the bot and starting it:

**1. Configure channels**
```
/configure channels
  mod_review: #mod-review
  log_channel: #bot-logs
  welcome_channel: #welcome
  public_logs_channel: #verification-updates
```

**2. Configure roles**
```
/configure roles
  visitor_role: @Visitor
  fan_role: @Madridista
  rejected_role: @Rejected
```

**3. Configure roles to strip on completion** (e.g. an "Unverified" holding role)
```
/configure remove_roles role1: @Unverified
```

**4. Set mod roles to ping**
```
/configure ping_mod_roles role1: @Moderators role2: @Admins
```

**5. Post the verification message**
```
# Run this inside the channel you want the verify buttons in:
/setup_verification
```

Everything else has sensible defaults. Use `/configure view` to inspect the full current config.

---

## Configuration Commands

All `/configure` commands require administrator permission or bot owner.

### Roles

```
/configure roles visitor_role fan_role rejected_role
```
Sets which Discord roles are assigned on each verification outcome.

```
/configure remove_roles role1 [role2..role5]
```
Up to 5 roles stripped from the user on any finalization (accept or reject). Typically used for a holding "Unverified" role assigned on join.

```
/configure ping_mod_roles [role1..role5] [ping_on_failures_only] [misogyny] [racism] [violence] [other]
```
Roles pinged on new review thread creation and on content filter flags. The category toggles choose which AI rejection categories ping mods in auto-mode (default: misogyny, racism, violence); omitted options keep their current value.

### Channels

```
/configure channels mod_review log_channel welcome_channel public_logs_channel
```
- **mod_review:** Where private review threads are created
- **log_channel:** Private mod log (all decisions + filter alerts)
- **welcome_channel:** Acceptance announcement (with user mention)
- **public_logs_channel:** Rejection notices visible to the user

### Questions

```
/configure questions_fans q1 q2 q3 [q4] [q5]
/configure visitor_questions q1 q2 q3 [q4] [q5]
```
Minimum 3, maximum 5 questions per path. The DualTeamModal (dual-club fan path) uses only the first 3 fan questions to stay within Discord's 5-component modal limit.

### Word Limits

```
/configure wordlimits minimum maximum
```
Per-answer word count bounds applied to all answers. Defaults: min=5, max=60.

### Account Age

```
/configure min-account-age days
```
Blocks Discord accounts newer than `days` days. Set to `0` to disable. Range: 0–3650.

### Automation

```
/configure auto_mode enabled confidence_threshold
```
When enabled, the bot runs LLM analysis immediately after thread creation and acts if confidence ≥ threshold. If confidence is below threshold, the analysis is posted in the thread and mods decide. LLM failures always fall back to manual.

```
/configure fast_track enabled
```
Toggle returning-user fast-track. When enabled (default), users with a previous resolved verification bypass the mod queue and are auto-assigned their previous role. A fast-track thread is still created and archived for mod visibility.

### OpenRouter Keys

```
/configure openrouter_keys key1 [key2..key5]
```
Per-guild API keys rotated round-robin across LLM requests. Falls back to the env-level key if none are configured.

---

## Moderator Reference

### Review Thread Controls

Every new submission creates a private thread in the mod-review channel containing:
- User embed (avatar, account age, previous verification history if any)
- Answer fields (question + answer + word count)
- `@here` ping + mod role ping

The thread has two controls:

**Manual Decision dropdown:**
- Accept as Visitor
- Accept as Madridista
- Reject

**AI Analyze button:** Runs LLM analysis and posts the result with Confirm/Override buttons. Also sends the user's avatar/banner (if any) and Discord server tag to the LLM for image-based checks.

### Content Filter Flags

When a submission is blocked by the content filter, the flag-log embed includes an **Allow & Submit** button. Use it for false positives (e.g. a flagged substring inside an unrelated username) to submit on the user's behalf without them resubmitting — the filter is skipped for that one submission.

### `/review` Commands

Run these inside a review thread as a fallback or override:

```
/review accept_visitor   — Accept user in this thread as Visitor
/review accept_fan       — Accept user in this thread as Madridista
/review reject           — Reject user in this thread
/review lookup <user_id> [guild_id]   — View all verification records for a user
```

These commands can override a previously recorded decision (e.g. override an AI auto-accept).

### Fast-Track Threads

Threads prefixed with `[FAST]` were auto-resolved for returning users. No action is needed unless you want to override the decision. Use `/review accept_visitor` / `/review accept_fan` / `/review reject` to override.

### View Current Config

```
/configure view
```
Two-page paginated embed: page 1 shows all settings, page 2 shows current question sets.

---

## Owner-Only Commands

Requires `OWNER_ID` to be set in `.env`.

```
/debug errors [count]     — Last N ERROR/CRITICAL log records (inline or as file)
/debug download [lines]   — Download tail of bot.log as attachment
/debug dry_run            — Submit preset answers as yourself through the real flow (roles, messages and pings are real)
```

---

## Verification Flows (User-Facing)

### Visitor

1. Click **Verify as Visitor** in the verification channel
2. Fill in the visitor questions modal (5 questions, word limits enforced)
3. Submit → "Your verification has been submitted and is under review"
4. Mod reviews and accepts or rejects
5. On acceptance: visitor role assigned, welcome message posted
6. On rejection: rejection notice posted in public log channel

### Madridista (Fan)

1. Click **Verify as Madridista**
2. Pre-check: "Do you support any other football club besides Real Madrid?"
   - **No, Real Madrid only** → standard 5-question fan modal
   - **Yes, I also support another club** → combined modal:
     - Field 1: Which other club?
     - Fields 2–4: First 3 fan questions
     - Field 5: "If your other club played Real Madrid, who would you support?"
3. Submit → mod review queue (or fast-track if returning user)
4. On acceptance: fan role assigned, welcome message posted

**Note for dual-club fans:** Users who state they would support a European club over Real Madrid are hard-rejected by the AI (confidence 1.0) and by the LLM prompt's loyalty rule. Barcelona and Atletico Madrid supporters are always rejected regardless of other answers. Non-European clubs (MLS, J-League, Saudi Pro League, etc.) are evaluated normally.

### Returning Users (Fast-Track)

If fast-track is enabled and you have a previous resolved verification:
- Role is assigned automatically based on your previous outcome
- A `[FAST]` thread is created and immediately archived for mod records
- Mods can override using `/review` commands in that thread

---

## Project Structure

```
groundsman/
├── main.py
├── config.py
├── bot/
│   ├── bot.py
│   ├── cogs/
│   │   ├── setup_cog.py        /configure + /setup_verification
│   │   ├── review_cog.py       /review commands
│   │   └── debug_cog.py        /debug commands
│   ├── views/
│   │   ├── verification_view.py   persistent Visitor/Fan buttons
│   │   ├── fan_pre_check_view.py  FanPreCheckView + DualTeamModal
│   │   ├── review_view.py         ReviewView + AIConfirmView
│   │   └── flag_log_view.py       FlagBypassView (false-positive filter bypass)
│   └── modals/
│       └── verification_modal.py
├── services/
│   ├── verification_service.py    submission logic
│   └── review_service.py          thread + finalization pipeline
├── db/
│   ├── models.py
│   ├── mongo_client.py
│   ├── verification_repo.py
│   └── guild_config_repo.py
├── ai/
│   └── openrouter_client.py
├── utils/
│   ├── filter.py
│   ├── validators.py
│   ├── logger.py
│   └── profile.py                 avatar/banner/clan-tag fetch
├── owner_control.py
├── ARCHITECTURE.md
├── CHANGELOG.md
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── env.example
```

---

## Default Questions

Used when a guild has not configured custom questions.

**Visitor:**
1. How did you find this server?
2. What brings you here today?
3. Tell us a bit about yourself.
4. Have you read and agreed to the server rules? (yes/no + brief reason)
5. What are your expectations from this community?

**Fan:**
1. How long have you been a fan and what got you into it?
2. What is your favourite memory or moment related to your fandom?
3. How did you find this server?
4. What do you hope to contribute to this community?
5. Is there anything else you'd like the mods to know about you?

---

## Changelog

See [CHANGELOG.md](CHANGELOG.md) for a full history of changes.