# Changelog

All notable changes to the Verification Bot will be documented here.
Format: `[version] YYYY-MM-DD — description`

---

## [0.1.0] 2025-04-30 — Initial Implementation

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
- Admin slash commands: /setup_verification, /configure
- Guild config stored per-server in MongoDB (no hardcoded IDs)
- Structured logging (JSON format, file + stdout)

### Architecture
- Clean separation: Discord layer → Services → AI → DB
- Persistent views survive bot restarts
- All LLM outputs validated against schema; fallback to manual on failure

---

## Planned — v0.2.0

- Mutual server check for fan verification (Discord OAuth2 flow)
- Question configurator via modal UI (/configure questions)
- Verification statistics dashboard (/stats)
- Auto-expiry of pending verifications (TTL index + scheduler)
- Rate limiting per user (prevent spam submissions)
- Webhook notifications to external systems on decisions
