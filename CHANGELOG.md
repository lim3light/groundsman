# Changelog

All notable changes to the Verification Bot will be documented here.

**Format:** `[version] YYYY-MM-DD` for releases; **`[Unreleased]`** holds day-to-day fixes and known issues until the next tag.

---

## [Unreleased]

Use this section for every merge or local change worth remembering; roll entries into a versioned block when you tag a release.

### 2026-12-31
- New owner-only `/debug dry_run`: fills in one of the three real forms with preset answers (should be accepted, rejected, or trip the content filter; `utils/dry_run_presets.py`) and submits it as the person running it. It is a real submission: record, review thread, pings, AI, roles, and welcome/rejection messages all follow the server's settings, including auto-mode. `skip_fast_track` (default True) ignores fast-track for that run, since it would reuse the previous result and skip the AI. The button click (and its account-age check) is also skipped.
- The backup model now also takes over on a 404, 502 or 503, not only a 429. `nvidia/nemotron-3.5-super-vl:free` started returning 404 when it went down at Nvidia, which sent submissions straight to manual review. The switch lasts for that submission only.
- OpenRouter's error text (which can include provider account and function IDs) no longer appears in Discord. Review threads and "AI Analyze" show a short generic message, and the full error, model and key label go to the server log.

### 2026-12-28
- When OpenRouter returns a 429, `OpenRouterClient.analyze_verification()` now switches to a backup model for the remaining attempts. The free GLM model was overloaded at its provider, so rotating keys couldn't help. Set it per guild with `/configure ai_models backup_model` (shown in `/configure view`), or bot-wide with `OPENROUTER_BACKUP_MODEL` (default `nvidia/nemotron-3.5-super-vl:free`).
- When OpenRouter returns an error, the review thread and "AI Analyze" now show the model and OpenRouter's own error text instead of a status code or "unreadable response". The log includes the 429 response body and which model answered.

### 2026-12-27
- Fixed a crash in `OpenRouterClient._pick_key()` (`ai/openrouter_client.py`) when a guild's key list gets shorter. The round-robin counter lives in memory and could point past the end of the new list (5 keys cut to 3 while it pointed at the 5th), raising `IndexError` before the request was sent. The counter is now wrapped to the current list length when read.
- Auto-mode no longer fails silently. It runs as a background task nobody awaits, so the crash above never reached `bot.log` and mods weren't told. New `ReviewService._run_auto_mode()` wraps `_try_auto_finalize()`: any unexpected error is logged with a traceback, and the thread gets a "please review manually" message with the mod ping. The task is also held in `ReviewService._auto_tasks`, so it can't be garbage-collected midway (`post_flag_log`'s tasks still have that risk).
- Auto-mode and the "AI Analyze" button now read the guild config from MongoDB when they run (`ReviewService.current_config()`) instead of using the copy taken when the user clicked Verify. Previously, existing review threads kept calling the old model and keys after `/configure ai_models` / `/configure openrouter_keys`. If auto-mode was turned off while a form was open, that submission now goes to manual review. Considered a 60s TTL cache instead and decided against it: long-lived views would still hold their old copy, and `/configure` saves the whole config back, so a cached read could overwrite newer values.
- Changed the default text model (`OPENROUTER_MODEL` in `config.py`) from `meta-llama/llama-3.1-8b-instruct:free`, which is no longer listed on OpenRouter, to `z-ai/glm-5.3:free`. Updated `env.example`, the README and the `/configure ai_models` hint to match.

### 2026-11-04
- Removed `embed.set_author(name=member.mention)` from `_welcome_embed()` (`services/review_service.py`). Discord doesn't parse mentions in an embed's author field, so it rendered the raw `<@user_id>` above the title. The user is still pinged by the message `content` and named via the description's `member.mention` (descriptions do render mentions).

### 2026-11-03
- The Peña button is now hidden, not just inert, when `pena_section_enabled` is off. `VerificationView` takes `include_pena` (threaded through `VerificationBot.make_verification_view()`) and drops the button when false. `/setup_verification` builds the posted message's view from the flag, and the embed's path list only mentions Peña when it's on. The startup-registered persistent view (`bot.add_view` in `setup_hook`) still carries all three buttons, so clicks on any posted message keep routing. The click-time `pena_section_enabled` gate in `_handle_pena` stays as a backstop. `/setup_verification` now edits the saved verification message in place when it's re-run in the same channel, so toggling the flag and re-running it shows/hides the button without leaving a duplicate message behind. A missing (deleted) message, or running it in a different channel, posts a new one as before. `/configure pena_section` now reminds you to re-run `/setup_verification`. Custom IDs unchanged. Tests in `tests/test_pena_visibility.py`.
- Fixed overrides never reaching MongoDB. `VerificationRepository.resolve()` only matched `status: PENDING`, so overriding an already-decided record (e.g. `/review accept_visitor` on someone accepted as fan) matched nothing in the DB while `finalize()` still went on to swap their roles. The doc kept `final_role_type: fan`, and when the user left and rejoined, fast-track read that stale value and put them back as Madridista. `finalize()` also fell back to the stale in-memory record, so the decision log's "Granted As" was wrong on overrides too. `resolve()` now targets the **newest** doc in the thread (sorted by `created_at`, `_id` as a tiebreak because BSON datetimes are ms-precision) and updates it if it's `PENDING`, `ACCEPTED` or `REJECTED`. Older docs in a reused resubmission thread are still never touched, which keeps the existing `test_resolve_targets_pending_doc_not_stale_resubmission_doc` regression guard intact. Threads whose newest doc is `RESUBMISSION_REQUESTED` or `EXPIRED` still return `None` (unchanged). The update re-checks the status it read, so a concurrent resubmission isn't overwritten. Note this does **not** repair records already wrong in the DB from before this fix.
- Because decided records are now writable, `_try_auto_finalize()` re-reads the record right before finalizing and stands down if it's no longer `PENDING`. Otherwise, a mod deciding while the LLM call was in flight would now have their decision overwritten in the DB by the bot (previously the bot already overwrote their *roles* in that race, but not the DB). Added tests in `tests/test_verification_repo.py` (fan→visitor override is what `get_latest_verification` sees, accept→reject override, reused-thread override only touches the newest doc, awaiting-resubmission thread is skipped) and `tests/test_review_service.py` (auto-mode skips when a mod decided mid-call, acts when still pending).
- The AI now classifies *why* it rejects. New `RejectionCategory` enum (`misogyny`, `racism`, `violence` — death threats / violent hostility — and `other`) in `db/models.py`, carried as `LLMAnalysis.rejection_category` (`null` on accept). Added to the strict `json_schema` in `ai/openrouter_client.py` (and its `required` list, since strict mode needs every property listed), and a shared `_REJECTION_CATEGORY_RULES` block is appended to both `SYSTEM_PROMPT_FAN` and `SYSTEM_PROMPT_VISITOR` telling the model to only use the severe categories when the answers themselves contain it (not for rival-club support or low effort). `_parse_and_validate()` coerces a missing/unknown category on a reject to `other` rather than failing the call, and forces it to `None` on accept. Category is shown on the AI Analysis embed and in the decision log's AI Summary.
- Severe AI rejections now ping mods in auto-mode. New `GuildConfig.severe_ping_categories` (defaults to `misogyny`, `racism`, `violence`) set through the category toggles on `/configure ping_mod_roles` (renamed from `/configure mod_roles`; `role1`–`role5` and `ping_on_failures_only` unchanged, plus new optional `misogyny:`/`racism:`/`violence:`/`other:` bools — omitted toggles keep their current value, same partial-update behaviour as the role options) and shown in `/configure view` page 1. `ping_on_failures_only`'s description, the command's confirmation message and the `/configure view` ping-mode label now list severe AI rejections alongside filter flags and AI failures/low confidence. README and ARCHITECTURE command references updated to the new name. In `_try_auto_finalize()`, a rejection in one of those categories adds a `🚨 Flagged as …` line and pings `mod_role_ids` on the auto-finalized message; on the low-confidence path (which already pings), it just adds the alert line so mods aren't pinged twice. These pings ignore `mod_ping_failures_only`, same as the existing failure/low-confidence pings. The manual "AI Analyze" button doesn't ping, because a mod is already in the thread. Added parser tests to `tests/test_openrouter_client.py`.

### 2026-09-05
- `_post_welcome()` (`services/review_service.py`) now sends `member.mention` as the message `content` alongside the welcome embed, so the accepted user actually gets pinged in the welcome channel. `_welcome_embed()`'s `set_author(name=member.mention)` only renders `@Username` as plain text inside the embed — Discord never parses mentions out of embed fields/author/title, only out of real message content, so the embed-only version never pinged anyone.
- Added a "Peña Invite" verification path — a 3rd persistent button (`verify_pena_btn`) on the verification message. Gated entirely behind the new `/configure pena_section enabled:` toggle (`GuildConfig.pena_section_enabled`) — checked before anything else in `VerificationView._handle_pena`, so it's a no-op for everyone when disabled. When enabled, clicking it opens `PenaInviteModal` (`bot/modals/pena_modal.py`) asking for a peña invite link; the submitted link is matched (trimmed, trailing-slash-stripped, lowercased) against `/configure pena_links links:<comma-separated>` (`GuildConfig.pena_links`, full-list replace like `/configure roles`). On match, the user is submitted via the existing `VerificationService.submit()` (as `FAN`, `bypass_filter=True`, no questions asked — `raw_answers=[]` zips to zero validation errors regardless of configured `fan_questions`) and then run through a new `ReviewService.finalize_pena()`, which opens an audit-only thread (mirrors the fast-track thread pattern) and calls the existing `finalize()` — so `finalize()` remains the single place decisions are written. `finalize()` gained an `extra_role_ids` param (threaded into `_assign_role()`, additive-only, never stripped by the existing outcome-role-stripping logic) so peña users get `fan_role_id` **and** every role in the new `/configure pena_roles role1: role2: ...` (`GuildConfig.pena_role_ids`, up to 5, mirrors `/configure remove_roles`'s pattern) stacked on top. Non-matching links get a plain ephemeral rejection — nothing is written to the DB or posted to mods, so junk attempts don't clutter the review queue. Surfaced in `/configure view` page 1.
- Since `_assign_role()`'s stale-outcome-role stripping only knows about `visitor_role_id`/`fan_role_id`/`rejected_role_id`, a peña user later overridden to Visitor/Rejected would keep their peña role(s) forever with no cleanup path. Added `/review revoke_pena user_id:<optional>` (`bot/cogs/review_cog.py`) — strips `config.pena_role_ids` from the target member via new `ReviewService.revoke_pena_roles()`. If `user_id` isn't given, falls back to resolving it from the current channel's verification thread (same `get_by_thread` lookup `_get_thread_context` uses); if neither a `user_id` nor a thread context is available, it asks the mod to supply one instead of failing silently.
- Split the single `welcome_channel_id` into per-outcome welcome channels: `GuildConfig.welcome_channel_id` now specifically means the Fan welcome channel (kept the same field name/DB key to avoid silently dropping existing guilds' configured channel), and new `GuildConfig.welcome_visitor_channel_id` covers Visitor. `_post_welcome()` now picks the channel by `verification_type` and — per the ask — sends nothing at all if that role's channel isn't configured, rather than falling back to a shared channel. `/configure channels` renamed its `welcome_channel` param to `welcome_fan_channel` and added `welcome_visitor_channel`; both are now optional and, when omitted, leave the previously-configured value untouched rather than clearing it (the other three channel params stay required, unchanged from before). `/configure view` page 1 now lists Welcome (Fan) and Welcome (Visitor) separately.

### 2026-08-12
- Added auto-reclose for resolved verification threads (`bot/cogs/review_cog.py`). Discord auto-unarchives a thread the moment a message is posted in it, so a mod poking around in an already-`ACCEPTED`/`REJECTED` thread (leaving a note, running `/review lookup`) would pop it back open in the channel list with nothing to close it again. New `ReviewCog.on_message` listener triggers on any human message in a `discord.Thread` (ignores bot-authored messages, including the bot's own decision/log posts); if `VerificationRepository.get_by_thread()` shows the tied record is in a terminal status (`ACCEPTED`/`REJECTED`/`EXPIRED`), it schedules a 600s (`RECLOSE_DELAY_SECONDS`) delayed re-archive+re-lock rather than slamming shut instantly, giving the mod a window to type more before it re-closes. Not scoped to a hardcoded channel ID — it's global at the Discord-event level like all `on_message` listeners, but the DB lookup means it only ever acts on threads that actually have a linked `Verification` record, i.e. mod-review threads specifically, regardless of which channel they're created under. Tracked per-thread in `ReviewCog._reclose_tasks` (same tracked-task pattern as `_bulk_review_tasks`/`_slow_mode_tasks`) so repeated messages within the window debounce into one timer instead of stacking duplicates. Verified by construction (not just by status filtering) that this can't fight the two legitimate reopen flows — `create_review_thread()`'s resubmission-reuse path and `request_resubmission()` — because both already flip the DB record's status to `RESUBMISSION_REQUESTED` *before* they unarchive the thread and post into it, so by the time the listener queries the DB the status is already non-terminal and it skips scheduling a reclose.
- Added `/configure add_context` (`bot/cogs/setup_cog.py`) — opens a modal (paragraph `TextInput`, 4000-char cap, Discord's platform max for a single field) so mods can paste free-form background text for the AI reviewer, e.g. recent transfers or events the model's training cutoff predates. Saved as `GuildConfig.extra_context` (`db/models.py`), threaded through both call sites of `OpenRouterClient.analyze_verification()` — `ReviewService._try_auto_finalize()` and the manual "AI Analyze" button in `bot/views/review_view.py` — via a new `extra_context` param. `ai/openrouter_client.py`'s new `_apply_extra_context()` appends it to whichever system prompt is in play (`SYSTEM_PROMPT_FAN`/`SYSTEM_PROMPT_VISITOR`) inside a clearly delimited "SERVER-PROVIDED CONTEXT" block that's explicit about supplementing facts, not overriding the hard moderation rules above it — appended via plain string concatenation rather than `.format()`/`.replace()` on a `{placeholder}` token, since the existing prompts have no literal braces to worry about but do have a lot of free text that could coincidentally collide with a token. Submitting the modal empty clears it (no separate "clear" command needed). Surfaced as a new page 3 in `/configure view` (previously 2 pages) showing a truncated preview + character count, per this repo's documented convention for new `/configure` fields.
- Fixed a live startup crash: `Settings.OWNER_ID` was typed `Optional[int]`, but production `.env` already had a comma-separated list of IDs in it (apparently from an earlier attempt to add multiple owners under the old single-ID var). Any comma in `OWNER_ID` crashed `config.py` at import — meaning the bot could not start at all with that `.env`. `OWNER_ID` is now typed `str` and parsed the same comma-separated way as `OWNER_IDS`, with both fields merged and deduplicated in `settings.owner_ids`. Added `tests/test_config.py` covering both fields individually, combined, and with duplicates across them.
- Added `tests/test_openrouter_client.py` for the new `_apply_extra_context()` helper (no-op when unset, appended when set, and asserts the "does not override the hard rules" framing is present — that framing is the whole point, since this text is admin-supplied but still untrusted relative to the moderation rules above it).
- `owner_control.py` now supports multiple bot owners. `config.py`'s `Settings.OWNER_ID: Optional[int]` (single ID) is replaced as the primary interface by `OWNER_IDS: str` — a comma-separated `.env` value (e.g. `OWNER_IDS=123,456`) exposed as `settings.owner_ids: List[int]`. Went with a plain comma-separated string rather than typing the field as `List[int]` directly because pydantic-settings 2.1.0 (pinned in `requirements.txt`) auto-JSON-decodes env vars for complex-typed fields and has no `NoDecode` escape hatch (added in later pydantic-settings versions) — a bare comma list like `123,456` isn't valid JSON and would hard-fail at startup. `OWNER_ID` is kept as a legacy fallback and folded into `owner_ids` if set, so existing deployments don't need to touch their `.env` immediately. All three checks in `owner_control.py` (`is_owner_or_admin`, `is_owner`, `owner_or_admin_required`) now check membership in `settings.owner_ids` instead of equality against a single ID. `env.example` documents the new `OWNER_IDS` var (previously undocumented there entirely).
- Raised the `timeout` on all user-facing verification modals/views from 5/3 minutes to 10 minutes (600s), matching real usage from production logs showing a steady stream of `... timed out unsubmitted` warnings on both `VerificationModal` and `DualTeamModal`: `bot/modals/verification_modal.py:67` (`VerificationModal`, 300→600), `bot/views/fan_pre_check_view.py:80` (`DualTeamModal`, 300→600), `bot/views/fan_pre_check_view.py:245` (the ephemeral "other club?" yes/no prompt, 180→600), `bot/modals/team_input_modal.py:60` (the "which other team?" intermediate modal, 180→600), `bot/views/review_view.py:184` (`ResubmitReasonModal`, mod-facing, 180→600). Left `AIConfirmView` (`bot/views/review_view.py:76`, 3600s) untouched — it's mod-facing and already well above 10 minutes, so lowering it would've been a regression, not an increase. Note this only controls discord.py's own bookkeeping (when `on_timeout()` fires); Discord's client is separately understood to reject a stale modal submission on its own, independent of this value, so this doesn't raise any hard platform ceiling — it just stops us from giving up on the user before Discord itself would.
- Dropped the `members` and `message_content` privileged intents from `INTENTS` in `bot/bot.py` (now just `discord.Intents.default()`). Discord flagged the app for privileged-intent review at the 10k-user threshold; an audit found no code path actually depends on either — no `on_member_*`/`on_presence_update` listeners, no member-cache iteration, and the sole `on_message` listener (`review_cog.py`, re-archiving resolved threads) never reads `.content`. Removing them sidesteps the review requirement entirely. Since `guild.get_member()` calls elsewhere now rely on a thinner member cache (populated only from interactions, not backfilled via the Members intent), added a `guild.fetch_member()` fallback everywhere it was missing so lookups for non-cached members still work: `services/review_service.py` (`request_resubmission`) and `bot/views/flag_log_view.py` (`FlagBypassView.allow_btn`) — matching the fallback pattern `_finalize`/`finalize` already used. Also need to uncheck "Server Members Intent" and "Message Content Intent" in the Discord Developer Portal to match.

### 2026-08-09
- Added test coverage for both new features: `tests/test_review_service.py` gains `review_all_pending()` cases (processed/deferred counting, skip on missing/unfetchable thread, one bad record doesn't abort the batch, log-channel summary posted / skipped when unconfigured). New `tests/test_review_cog.py` drives `ReviewCog.review_all`/`slow_mode` via their `.callback` directly (bypassing discord.py's command dispatch) with mocked `bot`/`interaction`, covering: no-pending early return, background task creation + cleanup, the overlapping-run guard for both commands, `slow_mode` disabling `auto_mode` synchronously before the timer even starts, and the end-of-window re-fetch-then-reenable-then-sweep sequence. 41/41 passing.
- Added `/review slow_mode <minutes>` (`bot/cogs/review_cog.py`). Sets `config.auto_mode = False` immediately (new/existing pending verifications sit as normal manual-review threads, since `create_review_thread` only auto-analyzes `if config.auto_mode`), then runs a background `asyncio.sleep(minutes * 60)` task that re-enables `auto_mode` and calls `ReviewService.review_all_pending()` to sweep up the backlog once the window ends. Tracked in `ReviewCog._slow_mode_tasks` (guild-keyed) for the same reasons as `_bulk_review_tasks`: prevents GC of the sleeping task and guards against overlapping slow-mode windows for one guild. Deliberately in-memory, not persisted — a bot restart mid-window loses the timer and leaves `auto_mode` disabled until someone notices or reruns the command; a persisted `slow_mode_until` field + periodic loop check was considered and explicitly deferred as unnecessary complexity for v1. Re-fetches config fresh at the end rather than reusing the captured object, so a mod's unrelated `/configure` change during the window isn't clobbered — but if a mod manually flips `auto_mode` back on/off mid-window, this task's forced re-enable at the end will still override that, a known limitation.
- Added `ReviewService.review_all_pending()` (`services/review_service.py`) and `/review review_all` (`bot/cogs/review_cog.py`). Runs the existing `_try_auto_finalize` LLM-review engine against every currently-`PENDING` verification in the guild, sequentially, regardless of `config.auto_mode` (only `create_review_thread`'s caller gates on that flag, not `_try_auto_finalize` itself). Per-record failures (missing `thread_id`, deleted/inaccessible thread channel, unexpected exception) are caught individually so one bad record can't abort the batch. Accepted/rejected records are already logged to `log_channel_id` per-record via `finalize()`'s existing `_post_log` side effect; failures and skips were previously only visible in the bot's file log, so `review_all_pending()` now also posts a summary embed (counts + failed/skipped user IDs) to `log_channel_id`.
- `/review review_all` runs the batch as a tracked background task (`asyncio.create_task`, referenced in `ReviewCog._bulk_review_tasks` keyed by guild) instead of awaiting it in the command handler. A Discord interaction's followup webhook token is only valid for 15 minutes from creation and sending more followups doesn't reset that clock, so a batch large enough to run past that window would silently fail to reply. The command now acks instantly ("Started bulk review of N pending...") and the log-channel summary above is the actual result delivery, which has no time limit. The tracked task dict also prevents two overlapping bulk reviews from being kicked off for the same guild.
- Added a `pytest` test suite under `tests/` (`requirements-dev.txt`, `pytest.ini`) covering `utils/filter.py`, `utils/validators.py`, `VerificationService.submit()`, `VerificationRepository`, and `ReviewService` (role assignment/stripping, `finalize()`, resubmission thread reuse). Uses `mongomock-motor` for a Motor-compatible in-memory DB and mocked `discord.py` objects, so it runs standalone without a live bot/Mongo/Discord connection. Regression-tests both bugs fixed today (word-count-before-filter ordering, `resolve()`/`set_llm_analysis()` targeting the wrong doc on a reused resubmission thread). Also documented an existing, separate filter quirk found while writing these: `utils/filter.py`'s repeated-char collapse can defeat matching for any baseline term that itself contains a doubled letter (e.g. `faggot`, `nigger`) — not fixed here, just captured as `test_doubled_letter_terms_are_not_matched_after_evasion_collapse` in `tests/test_filter.py`. Run with `pip install -r requirements-dev.txt && pytest`.
- Fixed `VerificationRepository.resolve()` and `set_llm_analysis()` (`db/verification_repo.py`) matching on `thread_id` alone. Resubmission reuses the original thread (`ReviewService.create_review_thread()`), so after one resubmission a thread has multiple verification docs sharing the same `thread_id` — the old resolved one and the new `PENDING` one. `find_one_and_update`/`update_one` with no other filter landed on whichever doc Mongo's natural order returned first (in practice the original, older doc), so accepting/rejecting from the thread updated the stale record instead of the resubmission — the new submission was left permanently `PENDING` with no way to resolve it. Both queries now also filter on `status=PENDING`, which is unique per thread since only the latest submission is ever pending.
- `VerificationService.submit()` (`services/verification_service.py`) now runs word-count validation before the content filter, not after. Previously a too-short answer that also happened to trip the filter (or any short answer, since the filter ran first) got posted to mods as a flagged submission instead of being bounced back to the user with the word-count error — mods would see and have to reject/allow submissions that should never have left the modal.

### 2026-08-06
- `VerificationView._handle()`/`_handle_fan()` (`bot/views/verification_view.py`) now fetch `GuildConfig` and the user's pending-verification check via `asyncio.gather()` instead of two sequential `await`s, halving the round-trip time spent before `send_modal()` — the closer this gets to Discord's 3-second interaction-ack window, the more likely a `404 Unknown interaction` on a slow/cold Mongo connection.
- Added `on_timeout` to `VerificationModal` (`bot/modals/verification_modal.py`) and `DualTeamModal` (`bot/views/fan_pre_check_view.py`). Both modals default to discord.py's 5-minute local timeout with no override, so a user who left one open past that window and then submitted got Discord's client-side "This interaction failed" with zero trace in `logs/bot.log` — discord.py had already dropped the modal from its dispatch store, so `on_submit`/`on_error` never ran. Now logs a `WARNING` with the user id (and verification type for `VerificationModal`) when the timeout fires, so a reported "interaction failed" can be correlated to a specific user/time. Required threading an optional `user_id` through both modals' constructors and all call sites (`bot/views/verification_view.py`, `bot/views/fan_pre_check_view.py`, `bot/views/resubmit_view.py`) since neither modal previously tracked who opened it.

### 2026-07-27
- Added `/configure ai_models` — lets a guild override `OPENROUTER_MODEL`/`OPENROUTER_VISION_MODEL` per-server instead of only via the global env vars. New `GuildConfig.openrouter_model` / `openrouter_vision_model` fields (`db/models.py`, both `Optional[str] = None`, meaning "use the bot default") are threaded through `OpenRouterClient.analyze_verification()`'s new `model`/`vision_model` params and both call sites (`ReviewService._try_auto_finalize()`, `ReviewView.ai_analyze_btn()`). `reset=True` clears both overrides back to the bot default. Surfaced in `/configure view` page 1 alongside the existing OpenRouter key count.

### 2026-07-25
- Added a per-guild beta-feature flag system for gating unproven/experimental code paths without touching `GuildConfig` schema per feature: `GuildConfig.beta_features` (`db/models.py`) is a generic string list, checked via `utils/features.is_beta_enabled()`, toggled with the new owner-only `/debug beta <feature> <enabled>` command (`bot/cogs/debug_cog.py`) — kept separate from `/configure` since these are unstable, dev-facing switches rather than supported guild-admin settings. First feature gated: `avatar_banner_analysis` (the avatar/banner/clan-tag fetch + LLM image analysis added 2026-07-01) — when disabled (the default), `fetch_user_profile()` is never called in `bot/modals/verification_modal.py` / `bot/views/fan_pre_check_view.py`, so `Verification.avatar_url/banner_url/clan_tag` stay `None` and the entire downstream pipeline (review embed banner, `_try_auto_finalize` image analysis) is inert without modifying that code.
- Added `/review pending` — lists every `PENDING` verification in the guild (oldest first), paginated 10 per page via the existing `ConfigPagesView`. Each entry shows applicant type, username, a `<@user>` mention, a `<#thread_id>` channel mention (clickable — jumps straight to the review thread), and a relative submitted-at timestamp. Backed by new `VerificationRepository.get_pending_by_guild()` (`db/verification_repo.py`).
- Fixed the "Decision recorded" mod-thread message (`bot/views/review_view.py` — `AIConfirmView._finalize()` and `ReviewView.handle_manual_decision()`) only ever saying `ACCEPTED`/`REJECTED` on an accept, never which role was granted, even though `assigned_role_type` was already computed. Now reads `ACCEPTED as Visitor`/`ACCEPTED as Madridista` on accept, matching the phrasing `/review` slash commands already used.
- Fixed a crash in `ReviewService.create_review_thread()` (`services/review_service.py`) where `guild.get_member()` — a cache-only lookup — could return `None` for a user not currently in discord.py's member cache (common on larger/un-chunked guilds), causing `thread.send(content=member.mention, ...)` to raise `AttributeError` on the first message in a newly created mod thread. The thread ended up empty and the exception propagated out of the modal's `on_submit` uncaught, so the user's "submission received" followup may not have sent either. Now falls back to `guild.fetch_member()` on a cache miss (logging and leaving `member` as `None` if the user has since left), and the normal-flow thread ping falls back to a plain `<@id>` mention string when `member` is still `None`.

### 2026-07-18
- Added `on_error` overrides to `VerificationView` and `FanPreCheckView` so exceptions raised in their button callbacks are logged via `utils/logger.py` instead of only going to stderr (discord.py's default `View.on_error`). Previously these failures were invisible in `logs/bot.log` even though the user saw a UI error.
- Added an **Allow & Submit** button (`bot/views/flag_log_view.py` — `FlagBypassView`) to the "Content Filter — Submission Blocked" log embed, for false-positive content-filter hits (e.g. a slur substring inside an unrelated username). Clicking it re-runs `VerificationService.submit()` with a new `bypass_filter=True` flag (skips the filter check only — duplicate/word-count checks still apply), creates the review thread as normal, and pings the user in the public log channel that their submission is under review. Note: this view is non-persistent (holds raw answers in memory) and goes dead on a bot restart before it's clicked — no slash-command fallback for now since blocked submissions aren't persisted to DB. Once clicked, the resulting verification is a normal DB record covered by the existing `/review` commands like any other.
- Fixed a bug where a rejected user who was asked to resubmit got auto-fast-tracked straight back to REJECTED on their next submission, skipping mod review entirely. Root cause: `VerificationRepository.request_resubmission()` (`db/verification_repo.py`) updated `status` to `RESUBMISSION_REQUESTED` but never cleared `final_role_type`, so the stale `REJECTED` value on that same document made `create_review_thread()`'s fast-track check fire again. Now clears `final_role_type` to `None` on resubmission request, so the intended path (repost new answers into the existing thread for manual/AI review) is taken instead.

### 2026-07-01
- Profile image analysis: avatar and banner are now fetched at submission time and stored on the `Verification` document (`avatar_url`, `banner_url`, `clan_tag`). When images are present, the AI Analyze button and auto-mode use the vision model (`OPENROUTER_VISION_MODEL`, default `qwen/qwen-2-vl-7b-instruct:free`) instead of the text model. System prompts now include hard-reject rules for Barcelona/Atletico imagery on the fan path, and flag-only rules for the visitor path.
- Clan/server tag (`member.clan.tag`) is captured at submission, stored on the verification, shown as a field in the mod review embed, and included in the AI prompt as extra context.
- Banner URL (if the user has one set) is displayed as the image in the mod review embed.
- Added `OPENROUTER_VISION_MODEL` env var to `config.py`.
- New `utils/profile.py` with `UserProfile` dataclass and `fetch_user_profile()` async helper used by both `VerificationModal` and `DualTeamModal`.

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
