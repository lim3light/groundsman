# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

---

## Running the Bot

```bash
# Local
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp env.example .env  # fill in DISCORD_TOKEN, MONGO_URI, OPENROUTER_API_KEY
python main.py

# Docker
docker compose up -d
```

Set `GUILD_ID` in `.env` during development — slash command syncing is instant for guild scope; global sync can take hours.

There is no test suite. Manual testing against a real Discord server is the primary verification method.

---

## Architecture

The bot is layered: **Discord layer → Services → AI / DB**. All layers are wired together in `bot/bot.py:VerificationBot.setup_hook()`, which instantiates repos → services → registers the persistent view → loads cogs.

### Discord Layer (`bot/`)

- **`bot/views/verification_view.py` — `VerificationView`** (persistent, `timeout=None`): the two buttons in the verification channel. Registered with `bot.add_view()` on startup so interactions survive restarts. The `custom_id` strings (`verify_visitor_btn`, `verify_fan_btn`) must never change.
- **`bot/views/fan_pre_check_view.py` — `FanPreCheckView` / `DualTeamModal`**: Fan button opens an ephemeral "other club?" prompt first. "No" → `VerificationModal`. "Yes" → `DualTeamModal` (single 5-field modal capturing club name + 3 fan questions + loyalty question). Discord does not allow modal-to-modal chaining, which is why `DualTeamModal` exists.
- **`bot/views/review_view.py` — `ReviewView` / `AIConfirmView`**: posted in each mod thread. `ReviewView` is not persistent — it's built per-thread with the `Verification` object injected via `_make_review_view()` factory on `VerificationView`.
- **`bot/views/flag_log_view.py` — `FlagBypassView`**: attached to the content-filter flag-log embed. Lets a mod push a false-positive submission through (`bypass_filter=True`) as if the filter never fired, without the user resubmitting. Non-persistent — holds the user's raw answers in memory (same restart tradeoff as `ReviewView`).
- **`bot/modals/verification_modal.py`**: Discord modal for Visitor and standard Fan paths.
- **Cogs**: `SetupCog` (`/configure`, `/setup_verification`), `ReviewCog` (`/review` commands), `DebugCog` (`/debug` owner commands).
- `VerificationView` and `FanPreCheckView` both define `on_error()` to log the failure and send a generic ephemeral error instead of letting interactions fail silently.

### Service Layer (`services/`)

- **`VerificationService.submit()`** — duplicate check → content filter → word-count validation → DB insert. Returns `(success, error, verification, previous_verification, filter_result)`. The `pre_answers` param lets `DualTeamModal` inject the club-name field (bypasses word-count validation since it's a proper noun). The `profile` param (a `utils.profile.UserProfile`) carries avatar/banner/clan-tag onto the `Verification` record. `bypass_filter=True` (used only by `FlagBypassView`) skips the content filter entirely, since a mod already reviewed the raw answers.
- **`ReviewService`** — everything after submission:
  - `create_review_thread()` — detects fast-track path or normal path; creates the mod thread.
  - `_try_auto_finalize()` — fire-and-forget `asyncio.create_task` when `auto_mode` is enabled; calls LLM and finalizes if confidence ≥ threshold. Passes the verification's `avatar_url`/`banner_url` as `image_urls` and `clan_tag` to the LLM call.
  - `finalize()` — **the single path for all decision types** (manual, LLM, fast-track). DB resolve first, then `asyncio.gather` for all side effects: `_assign_role`, `_post_log`, `_post_welcome`, `_archive_thread`, `_post_rejection_notice`. Side effects are independent — a failure in one doesn't block others.
  - `request_resubmission()` — unlocks archived/locked threads, posts notice, DMs user via public log channel.
  - `post_flag_log()` — posts the flag embed to the log channel, optionally attaching a `discord.ui.View` (the `FlagBypassView`).
  - `post_bypass_notice()` — posts a generic "under review" notice to the public log channel after a mod bypasses a flagged submission, so the user isn't shown the flag reason.

### AI Layer (`ai/openrouter_client.py`)

`OpenRouterClient.analyze_verification()` enforces a JSON schema via `response_format.json_schema` at the API level (no markdown stripping needed). Retries up to `OPENROUTER_MAX_ATTEMPTS` on 404/429/502/503 or parse failure, rotating guild keys round-robin; after a 404/429/502/503 the remaining attempts use the guild's `openrouter_backup_model` (else `settings.OPENROUTER_BACKUP_MODEL`). Raises `RuntimeError` on exhaustion — callers always fall back to manual review.

Two system prompts: `SYSTEM_PROMPT_FAN` (Barcelona/Atletico hard-reject, dual-club loyalty rule, gibberish rule, image rules) and `SYSTEM_PROMPT_VISITOR` (gibberish only, no loyalty rule, image rules). Optional `image_urls` (avatar/banner) switch the request to multimodal content and `settings.OPENROUTER_VISION_MODEL` instead of `settings.OPENROUTER_MODEL`. Optional `clan_tag` is appended to the user prompt. Rival-club imagery rules differ by path: FAN hard-rejects on Barcelona/Atletico imagery, VISITOR only flags and lowers confidence.

### DB Layer (`db/`)

- **`db/models.py`** — Pydantic models for everything: `Verification`, `GuildConfig`, `LLMAnalysis`, enums (`VerificationType`, `VerificationStatus`, `ReviewMethod`). `Verification` also carries `avatar_url`, `banner_url`, `clan_tag` (populated from `utils.profile.fetch_user_profile` at submission time).
- **`db/verification_repo.py`** — Motor async collection wrapper for `verifications`.
- **`db/guild_config_repo.py`** — `GuildConfigRepository.set_field()` uses `$setOnInsert` so partial patches are safe before the guild document exists.
- **`db/mongo_client.py`** — `init_db()` / `close_db()`.

### Utilities (`utils/`)

- **`filter.py`** — `check_answers(answers, id_inputs)`: normalize (unidecode → NFKC → lowercase → leetspeak map → repeated-char collapse → strip non-alnum) → substring match against `_BASELINE_TERMS` → link regex. Applied synchronously in `VerificationService.submit()` **before** any DB write, unless `bypass_filter=True`.
- **`validators.py`** — `validate_answers()`: word-count bounds per answer.
- **`logger.py`** — `get_logger(name)`: stdout at INFO, rotating file at DEBUG (`logs/bot.log`).
- **`profile.py`** — `fetch_user_profile(member, client)`: builds a `UserProfile` (avatar URL, banner URL via `client.fetch_user()`, `clan.tag`) at submission time, feeding the AI layer's image analysis and the `Verification` record.

---

## Key Data Flow

```
Button click
  → account age check (VerificationView)
  → pending check (VerificationRepository)
  → Modal / FanPreCheckView / DualTeamModal
  → fetch_user_profile() (avatar/banner/clan_tag)
  → VerificationService.submit()
      filter (skipped if bypass_filter) → word count → DB insert → fetch previous_verification
      flagged? → post_flag_log() with FlagBypassView → mod "Allow & Submit" re-runs submit(bypass_filter=True)
  → ReviewService.create_review_thread()
      fast-track? → immediate finalize + archive
      normal?     → thread + embed + ReviewView
                    auto_mode? → create_task(_try_auto_finalize) [LLM sees avatar/banner images + clan_tag]
  → finalize() [from manual/LLM/fast-track]
      DB resolve → asyncio.gather(role assign, log, welcome, archive, rejection notice)
```

---

## Important Invariants

- **`finalize()` is the only place decisions are written.** Never call `verification_repo.resolve()` directly from views or cogs — go through `ReviewService.finalize()`.
- **`VerificationView` custom_ids are stable.** Changing `verify_visitor_btn` or `verify_fan_btn` breaks all existing persistent buttons in Discord.
- **Role assignment order matters.** `_assign_role` strips holding roles first, then strips stale outcome roles (visitor/fan/rejected that aren't the one being granted), then adds the new role. This enables clean overrides (e.g. AI accepted as visitor, mod overrides to fan).
- **`final_role_type` must always be set after resolution.** On rejection it is `VerificationType.REJECTED`. Fast-track relies on `final_role_type` being non-`None` to trigger.
- **`RESUBMISSION_REQUESTED` status clears `final_role_type`** to prevent fast-track from reapplying a stale rejection on the user's next submission.
- **`asyncio.create_task` without retention** (used for `post_flag_log`) is a GC cancellation risk under load — known issue, not yet fixed.

---

## Adding a New `/configure` Subcommand

1. Add the field to `GuildConfig` in `db/models.py`.
2. Add a `@configure.command` in `bot/cogs/setup_cog.py` that calls `guild_config_repo.set_field(guild_id, field_name, value)`.
3. Surface it in the `/configure view` paginated embed if it's user-visible.
4. Update `CHANGELOG.md` under `[Unreleased]`.

---

## Changelog

After completing any change, add an entry to `CHANGELOG.md` under `## [Unreleased]` with today's date as a subsection header (e.g. `### 2026-06-26`). If a subsection for today exists, append to it.
