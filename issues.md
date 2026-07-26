# Known Issues

Tracking transient/observed errors from production logs that aren't yet fixed, along with root-cause analysis.

---

## 1. MongoDB `AutoReconnect` during interaction handling → cascading "Unknown interaction" errors

**Observed:** 2026-07-26 04:46

```
pymongo.errors.AutoReconnect: ac-yrshulo-shard-00-01.vyfqqdp.mongodb.net:27017: connection closed (configured timeouts: connectTimeoutMS: 20000.0ms)
```
at `guild_config_repo.get()` inside `VerificationView.fan_button` → `_handle_fan`, followed by:
```
discord.errors.NotFound: 404 Not Found (error code: 10062): Unknown interaction
```
in `VerificationView.on_error()`, then a separate unrelated `visitor_button` click a few minutes later hitting the same "Unknown interaction" pattern on `send_modal`.

**Root cause:**
- The Atlas connection pool dropped a socket mid-query (`connection closed`) — external network flakiness against the Atlas cluster, not something the bot controls directly.
- Because the failing `guild_config_repo.get()` call sits inside a Discord interaction handler, the retry/failure took long enough that Discord's 3-second ack window elapsed before any response was sent.
- By the time `on_error()` tried to send the generic "Something went wrong" fallback message, the interaction token was already dead, so that call *also* raised `NotFound` (10062).
- That secondary exception escapes `on_error()` uncaught, which discord.py logs as `Task exception was never retrieved` — pure noise on top of the real error, and it drowns out the original Mongo traceback in the log stream.

**Net effect:** during the outage window, affected users got no response and no visible error message at all (silent failure from their perspective).

**Not yet fixed:** the Mongo blip itself is infra-level and out of scope. The in-code amplification (on_error's own send attempt throwing unhandled) is fixable by wrapping the fallback response in try/except — not yet applied.

---

## 2. `defer()` itself raises `Unknown interaction` at the top of `VerificationModal.on_submit()`

**Observed:** 2026-07-26 14:52:41 (modal opened at 14:50:58, ~103s earlier)

```
File "bot/modals/verification_modal.py", line 85, in on_submit
    await interaction.response.defer(ephemeral=True, thinking=True)
discord.errors.NotFound: 404 Not Found (error code: 10062): Unknown interaction
```
followed immediately by the same `on_error()` amplification pattern as Issue 1 — `on_error`'s own `send_message` fallback also 404s, escapes uncaught, and logs as `Task exception was never retrieved`. The whole sequence appears twice back-to-back in the log for the same user/timestamp.

**Root cause:**
- `defer()` is the very first line of `on_submit` — no DB or network call happens before it. So the interaction token was already invalid *before the bot's own code got a chance to touch it*, meaning the delay happened either on Discord's side, or the bot's event loop was briefly stalled by something else entirely (nothing obviously blocking was found in this call path — Mongo access goes through Motor's async driver, OpenRouter calls go through `httpx.AsyncClient`, both non-blocking).
- Cause of the underlying 3-second-window miss is not conclusively identified from the available logs — could be a Discord-side gateway/API hiccup, or event-loop contention from some other concurrent task at that moment.
- The doubled log output is explained the same way as Issue 1: `on_error`'s unconditional response attempt fails a second time against the same dead interaction, throwing out uncaught.

**Not yet fixed:** underlying cause of the missed 3-second window is unconfirmed. The `on_error` amplification is the same fixable pattern as Issue 1.

---

## Common fix (not yet applied)

Both issues share the same amplifying bug: every `on_error()` handler unconditionally calls `interaction.response.send_message(...)` (or `.followup.send(...)`) without handling the case where the interaction is *already* dead by the time the error handler runs. Wrapping that fallback call in a try/except (swallowing `discord.NotFound`/`discord.HTTPException` and just logging at debug level) would stop the secondary unhandled exception and the `Task exception was never retrieved` noise, though it wouldn't fix the underlying Mongo/Discord-side delay that causes the user-facing silent failure in the first place.

Affected `on_error` implementations (same unguarded-response shape, not all confirmed to have fired yet):
- `bot/modals/verification_modal.py`
- `bot/views/verification_view.py`
- `bot/views/fan_pre_check_view.py` (×2)
- `bot/views/flag_log_view.py`
- `bot/modals/team_input_modal.py`
- `bot/views/review_view.py`
