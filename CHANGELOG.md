# Changelog

All notable changes to the Verification Bot will be documented here.

**Format:** `[version] YYYY-MM-DD` for releases; **`[Unreleased]`** holds day-to-day fixes and known issues until the next tag.

---

## [Unreleased]

Use this section for every merge or local change worth remembering; roll entries into a versioned block when you tag a release.

### 2026-06-26
- Visitor accepted log embeds now use blue instead of green; fan accepted remains green; rejected remains red.
- Added `mod_ping_failures_only` bool to `GuildConfig` (default `False`). When enabled, mod role pings are suppressed on normal and fast-track review threads, and are sent only when the content filter fires, the AI fails, or AI confidence falls below the threshold. Enabled via new `ping_on_failures_only` parameter on `/configure mod_roles`. The low-confidence and LLM-failure messages in `_try_auto_finalize` now always include the mod ping string regardless of this setting. `/configure view` page 1 shows the current ping mode next to mod roles.
- Resubmission notice in the public log channel now includes a **Verify Again** button (user-locked — only the target user can interact). Clicking it opens the same verification path (visitor modal or fan pre-check) as their original submission, skipping the need to find the verify channel.
- Resubmission answers now post to the **same mod thread** instead of creating a new one. The old thread is unarchived, a "Resubmission Received" separator embed is posted, then the new answers embed + review controls follow. Mod ping respects `mod_ping_failures_only`.
- AI auto-moderation is skipped for resubmissions — mods always review manually.
- `VerificationRepository.get_by_thread` now sorts by `created_at` descending so `/review` commands always operate on the most recent submission when a thread has multiple (resubmission case).

### 2026-06-12 
- Fixed parsing issue finally this time, (I think) added OPENROUTER_MAX_ATTEMPTS to retry, in case something breaks.
- Added `request resubmission` button and command for pending status users. Mods can enter a reason for requesting resubmission. User gets asked to fill verification again. 
- `/review resubmit` (and the Request Resubmit button) now also work on REJECTED
  verifications, not just PENDING. The original record's `final_role_type` is cleared
  to RESUBMISSION_REQUESTED so fast-track doesn't re-apply the stale rejection on the
  user's next submission.
- Fixed: stale outcome roles (visitor/fan/rejected) are now stripped on every
  finalize(), independent of whether `roles_to_remove` is configured. Previously a
  rejected→accepted user could end up holding both roles if no holding roles were set.

### 2026-06-11
- Now username and display name go through filter as well. Updated check_answers in filter.py and calls in review_service.
- Enforced json schema with openrouter call, to fix the parsing issue that were leading to "⚠️ Auto-moderation: AI analysis failed — please review manually."
- Also added condition to instantly reject applications with gibberish.
- Now `review accept_fan/accept_visitor/reject` can override the latest decisions.
- Added `/review lookup` that fetches all the records for a user
- Added `debug_cog.py` to help with debugging

### 2026 - 06 - 09
- Now roles are stripped first and then assigned. So manually overriding the AIs commands works. 

### 2026-06-07
- Now users are mentioned in welcome message
- Added separate public logs channel, which can be set up using `/configure channels`
- If the application gets rejected, user gets mentioned with a message in the public log channel

### 2026-06-06
- Added `/configure min-account-age days:<number>` for per-guild Discord account age requirements.
- Verification buttons now block accounts below the configured age before opening a modal or fan pre-check.
- Ineligible users receive an ephemeral message showing how many days remain; `0` disables the check.

### 2026-06-01
- Added per-guild `fast_track_enabled` config, defaulting to enabled to preserve existing behavior.
- Added `/configure fast_track enabled:<bool>` to toggle returning-user fast-track without deleting old verification data.
- `/configure view` now shows whether fast-track is enabled.
- Pagination for configure view, now the 2nd page shows current set of questions

### 2026-05-30
- Added fast-track verification for returning users.
- If a user has a previous verified record (`final_role_type` is set), they skip the mod review queue entirely — role is assigned automatically based on their last outcome (fan, visitor, or rejected).
- Fast-track thread is still created in the mod channel with a notice embed and mod ping, then immediately archived. Mods retain full visibility and can manually override if needed.
- Falls back to normal review if the role configured for their previous `final_role_type` has been removed from guild config.
- Added `VerificationType.REJECTED` sentinel so rejected users are also fast-tracked correctly on return (previously `final_role_type` was always `None` on rejection, blocking fast-track).
- Added `ReviewMethod.FAST_TRACK` to distinguish bot-automated fast-track decisions from LLM and manual decisions in the DB and log channel.
- Fixed `assigned_role_type = None` on rejection paths in `AIConfirmView._finalize()`, `ReviewView.handle_manual_decision()`, and `ReviewCog.reject` — all now pass `VerificationType.REJECTED` so `final_role_type` is always populated after resolution.
- added `/configure view` in `setup_cog.py` to fetch current config for the server

### 2026-05-28
- Added `/configure mod_roles`, the roles to be pinged in a case an answer triggers filters and in review threads with initial view
- Added `utils/filter.py` that looks for slurs, links, etc in answers and flags selected roles with found matches

### 2026-05-26
- Added docker files for containerization
- Added owner_control.py allowing me to bypass admin perms requirement

### 2026-05-25

- Added dual-team pre-check flow for RM Fan verification.
- After clicking "Verify as RM Fan", users are shown an ephemeral yes/no prompt:
  "Do you support any other football club besides Real Madrid?"
- No → standard fan modal opens unchanged.
- Yes → `DualTeamModal` opens: a single 5-field modal capturing the other club name,
  3 base fan questions, and a fixed loyalty question ("If your other club played Real
  Madrid, who would you support?"). Modal chaining (modal → modal) is not supported
  by Discord's API and was avoided by design.
- Team name answer bypasses word-count validation (proper noun); loyalty answer is
  word-count validated normally.
- Added `LOYALTY RULE` to fan verification LLM prompt: users who state they would
  support a European club over Real Madrid are hard-rejected with confidence 1.0,
  overriding all other signals.
- Split LLM system prompt into `SYSTEM_PROMPT_FAN` and `SYSTEM_PROMPT_VISITOR`.
  Visitor prompt has no loyalty rule — visitors may support any club.
  Prompt is selected by `verification_type` at analysis time.
- `VerificationService.submit()` now accepts `pre_answers` (injected QA that bypasses
  word validation) and `modal_questions` (correct question labels for injected fields).
- `VerificationModal` accepts `pre_answers` passed through to the service.

### 2026-05-24
- Added fully automatic LLM-driven verification via `/configure auto_moderation`.
- When enabled, the bot runs AI analysis immediately after thread creation and
  finalizes the decision (role assignment, log, welcome, thread archive) without
  any mod input.
- Configurable confidence threshold (50–100%): if LLM confidence meets or exceeds
  the threshold the bot acts; if below, analysis is posted in the thread and mods
  decide manually.
- `GuildConfig` gains two new fields: `auto_mode` (bool, default False) and
  `auto_confidence_threshold` (float, default 0.80). Existing guild configs default
  to auto_mode=False — no behaviour change unless explicitly enabled.
- Auto-decisions are recorded with `review_method=LLM` and `reviewed_by=bot` in
  the DB and log channel for full audit trail.
- LLM failures in auto-mode fall back gracefully: a warning is posted in the
  review thread and mods retain full manual control.
- `ReviewService.__init__` now accepts `openrouter_client` directly; no longer
  needs to be passed through the modal or verification view call chain.


### 2026-05-23
- Added `/configure remove_roles` command — up to 5 holding roles (e.g. "Unverified") 
  that are stripped from a member on any verification finalization (accept or reject).
- `GuildConfig.roles_to_remove` persisted per guild in MongoDB.
- Removal is idempotent: roles the member doesn't currently hold are skipped silently

- Added per-guild OpenRouter API key rotation via `/configure openrouter_keys` (1–5 keys).
- Requests rotate round-robin through guild keys; falls back to env key if none configured.

- Made all setup cog commands followup messages non-ephemeral


### 2026-05-20 
- Added commands for manual review of user verification (fallback in case bot goes down) view buttons are in memory and need bot running with registered view. ReviewView is not a persistent view - created per thread with specific verification data injected via submit. 
- UI changes: Review View now shows `applied as :: Status -> Role give`
- Making button persistent is for later. 


### 2026-05-18
- Fixed role assignment bug where moderator-selected review outcome
  (`Accept as Visitor` / `Accept as RM Fan`) was ignored and users
  always received the role matching their original application type.
- Added `final_role_type` to verification records to separately track:
  - what the user applied as
  - what role moderators ultimately granted
- Improved moderation logs:
  - Added `Applied As`
  - Added `Granted As`

 
### 2026-05-17
- Added user verifcation histroy. If a previous verification record of that user exists, in the review thread their verification type (fan/visitor) and verification status will be visible.
Next commit : 
- Added display avatar in review embed, user account creation date

### 2026-05-15 

## Added
- Added `/configure fan_questions` command to configure RM fan verification questions per guild.
- Added `/configure visitor_questions` command to configure visitor verification questions per guild.
- Guild question configuration now supports a minimum of **3 questions** and up to **5 questions** per verification type.
- Added `GUILD_ID` environment configuration for faster guild-specific slash command syncing during development.
- Added dynamic placeholder support for modal question inputs so long questions remain fully readable inside Discord components.

## Changed
- Verification modal question inputs now use the question text as the `placeholder` instead of the `label`.
- Text input labels are now shortened to respect Discord's **45 character label limit**.
- Placeholder text now supports Discord's **100 character limit**, allowing longer verification questions to display properly.
- Slash command syncing now prioritizes guild sync when `GUILD_ID` is configured, avoiding slow global propagation delays.

## Improved
- Improved readability of verification forms for longer custom questions.
- Improved development workflow with significantly faster slash command updates and testing.
- Improved guild customization flexibility for visitor and fan onboarding flows.

### Fixed — 2026-05-05

- **Settings / `.env`:** `DISCORD_TOKEN` can be read from `DISCORD_TOKEN`, `DISCORD_BOT_TOKEN`, or `discord_bot_token` (fixes Pydantic `ValidationError` when the token used a legacy key name). `OPENROUTER_API_KEY` also accepts `openrouter_api_key`.
- **Settings:** `model_config` with `extra="ignore"` so unrelated `.env` keys do not fail validation.
- **Python 3.8–3.9:** Replaced PEP 604 union types (`X | None`) with `Optional[...]` in `config`, `db/mongo_client`, and `services/review_service` (avoids `TypeError: unsupported operand type(s) for |`).
- **Python 3.8:** Pydantic v2 re-evaluates model field annotations (`eval_type_lenient`), so `list[str]` / `tuple[...]` still crash under 3.8 even with `from __future__ import annotations`. Replaced those with `typing.List` / `typing.Tuple` in `db/models.py`, `config.py`, `utils/validators.py`, `services/verification_service.py`, `ai/openrouter_client.py`, and `bot/modals/verification_modal.py`.
- **`config.py`:** `from __future__ import annotations` for forward-safe module-level annotations on older interpreters.
- **Bot startup / setup:** Added `VerificationBot.make_verification_view()` and reused it in `setup_hook` so `/setup_verification` no longer hits a missing method.
- **Verification modal:** Review view factory is synchronous and receives `GuildConfig` (not `await` on a `View`, not a guild-id string), matching `VerificationView._make_review_view`.

### Documentation

- **`readme_claude.txt`:** Codebase orientation and correctness notes for contributors.

### Ops / environment

- **`ModuleNotFoundError: httpx`:** Run `pip install -r requirements.txt` in the same environment you use for `python main.py`.
- **`ImportError: cannot import name '_QUERY_OPTIONS' from 'pymongo.cursor'`:** Conda/pip often installs PyMongo ≥4.9 while `motor==3.3.2` expects older internals. `requirements.txt` now pins `motor>=3.6,<4` and `pymongo>=4.9,<5`; reinstall deps (`pip install -r requirements.txt` or `pip install --upgrade 'motor>=3.6' 'pymongo>=4.9,<5'`).

### Known issues (not yet fixed)

- **Manual review:** “Accept as Visitor” vs “Accept as RM Fan” does not update `verification.verification_type` before role assignment; roles follow the path the user originally chose.
- **README vs code:** `/configure questions` is described in the main README but not implemented in the setup cog (questions default from `GuildConfigRepository` / `config.py`).

---

## [0.1.0] 2025-04-30 — Initial implementation

### Added

- Persistent verification channel message with Visitor and Fan buttons
- Discord modal popups (5 questions per path, different sets)
- Word count validation per answer (min 5, max 60 words)
- MongoDB persistence layer via Motor (async driver)
- Thread creation in mod-review channel per submission
- Manual review via dropdown (Accept as Visitor / Accept as Fan / Reject)
- AI review via OpenRouter (meta-llama/llama-3.1-8b-instruct:free)
- Structured JSON validation of LLM output before any action
- Role assignment on decision (visitor role / fan role / rejected role)
- Log channel embed on every decision
- Welcome message in welcome channel on acceptance
- Duplicate submission prevention (pending check before modal)
- Admin slash commands: `/setup_verification`, `/configure`
- Guild config stored per-server in MongoDB (no hardcoded IDs)
- Structured logging (JSON format, file + stdout)

### Architecture

- Clean separation: Discord layer → Services → AI → DB
- Persistent views survive bot restarts
- All LLM outputs validated against schema; fallback to manual on failure

---

## Planned — v0.2.0

- Mutual server check for fan verification (Discord OAuth2 flow)
- Question configurator via modal UI (`/configure questions`)
- Verification statistics dashboard (`/stats`)
- Auto-expiry of pending verifications (TTL index + scheduler)
- Rate limiting per user (prevent spam submissions)
- Webhook notifications to external systems on decisions
- Align manual mod decisions with role assignment (visitor vs fan override)
