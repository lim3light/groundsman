# Verification Bot — System Architecture

## Overview

A production-grade Discord verification bot with AI-assisted moderation. Users verify through a persistent channel message, answer questions via modal popups, and submissions are reviewed manually or via LLM in private mod threads.

---

## Component Map

```
┌──────────────────────────────────────────────────────────────────┐
│                        DISCORD LAYER                             │
│                                                                  │
│  VerificationView (persistent)                                   │
│  ┌────────────────┐  ┌────────────────┐                         │
│  │ Visitor Button │  │   Fan Button   │  → triggers Modal        │
│  └────────────────┘  └────────────────┘                         │
│                                                                  │
│  Modals                                                          │
│  ┌───────────────────┐  ┌───────────────────┐                   │
│  │   VisitorModal    │  │     FanModal       │  5 questions each │
│  └───────────────────┘  └───────────────────┘                   │
│                                                                  │
│  ReviewView (per thread)                                         │
│  ┌──────────────┐  ┌──────────────┐                             │
│  │ Manual Review│  │  AI Analyze  │                             │
│  └──────────────┘  └──────────────┘                             │
└──────────────────────────────────────────────────────────────────┘
          │                              │
          ▼                              ▼
┌─────────────────────┐    ┌─────────────────────────┐
│  BUSINESS LOGIC     │    │     AI LAYER            │
│                     │    │                         │
│ VerificationService │    │  OpenRouterClient       │
│ ReviewService       │    │  (meta-llama/free)      │
│ RoleService         │    │  Structured JSON output │
│                     │    │  Schema validation      │
│ Word count validate │    │  Fallback on failure    │
└─────────┬───────────┘    └────────────┬────────────┘
          │                             │
          ▼                             │
┌─────────────────────┐                │
│  PERSISTENCE        │◄───────────────┘
│  (MongoDB / Motor)  │
│                     │
│  verifications      │
│  guild_config       │
└─────────────────────┘
```

---

## Data Flow

### Submission Path
```
User clicks button
  → Check pending verification in DB
  → If pending: send ephemeral "already pending" message
  → If clear: show Modal (5 questions)
User submits modal
  → Validate word counts (min 5, max 60 per answer)
  → If invalid: ephemeral error, user retries
  → If valid:
      → Save verification doc to MongoDB (status=pending)
      → Create thread in #mod-review
      → Post embed with answers + ReviewView
      → Send ephemeral "submitted" to user
```

### Review Path (Manual)
```
Mod clicks "Manual Review"
  → Dropdown: Accept as Visitor / Accept as Fan / Reject
  → Mod selects option
  → RoleService assigns role
  → Log embed posted to #log-channel
  → Welcome message posted to #welcome-channel
  → Verification doc updated (status, reviewed_by, timestamp)
  → Thread archived
```

### Review Path (AI)
```
Mod clicks "AI Analyze"
  → OpenRouterClient called with answers + system prompt
  → Response validated against JSON schema
  → If invalid JSON: fallback error shown, manual review required
  → If valid: AI result embed shown (recommendation + confidence + reasoning)
  → Confirm buttons: [Confirm Decision] [Override]
  → Mod confirms or overrides
  → Same role/log/welcome flow as manual
```

---

## Database Schemas

### `verifications`
```json
{
  "user_id": "string",
  "guild_id": "string",
  "username": "string",
  "verification_type": "visitor | fan",
  "answers": [
    { "question": "string", "answer": "string", "word_count": 12 }
  ],
  "status": "pending | accepted | rejected | expired",
  "thread_id": "string | null",
  "reviewed_by": "string | null",
  "reviewed_by_username": "string | null",
  "reviewed_at": "datetime | null",
  "review_method": "manual | llm | null",
  "llm_analysis": {
    "recommendation": "accept | reject",
    "confidence": 0.87,
    "reasoning": "string",
    "suggested_role": "visitor | fan | null",
    "red_flags": []
  },
  "created_at": "datetime",
  "updated_at": "datetime"
}
```

### `guild_config`
```json
{
  "guild_id": "string",
  "visitor_questions": ["q1", "q2", "q3", "q4", "q5"],
  "fan_questions": ["q1", "q2", "q3", "q4", "q5"],
  "visitor_role_id": "string",
  "fan_role_id": "string",
  "rejected_role_id": "string",
  "verification_channel_id": "string",
  "mod_review_channel_id": "string",
  "log_channel_id": "string",
  "welcome_channel_id": "string",
  "verification_message_id": "string | null",
  "word_min": 5,
  "word_max": 60
}
```

---

## Key Design Decisions

| Decision | Rationale |
|----------|-----------|
| Persistent Views | Bot restart doesn't break existing buttons — custom_id routing |
| Modal for input | Native Discord UX, no DM complexity |
| Thread per user | Clean isolation, full audit trail, easy archiving |
| Motor (async MongoDB) | Non-blocking DB ops, compatible with asyncio event loop |
| OpenRouter free tier | Zero cost for MVP, swappable to paid model via config |
| Structured JSON output | LLM output always validated before any action is taken |
| Service layer | Discord layer never touches DB or LLM directly |

---

## Scaling Risks & Mitigations

| Risk | Mitigation |
|------|-----------|
| LLM timeout (free tier is slow) | `asyncio.wait_for` with 30s timeout, fallback to manual |
| Duplicate submissions | DB check before showing modal, index on user_id+status |
| Bot restart losing state | Persistent views re-registered in `setup_hook` |
| MongoDB connection pool | Motor handles pooling; configure `maxPoolSize` for load |
| Rate limits (Discord API) | Exponential backoff in role assignment + channel posts |

---

## Configuration Flow

```
Admin runs /setup_verification   → posts persistent message, saves message_id
Admin runs /configure roles      → sets role IDs in guild_config
Admin runs /configure channels   → sets channel IDs in guild_config
Admin runs /configure questions  → sets question sets per type
```

All guild config stored in MongoDB — no hardcoded server-specific values.
