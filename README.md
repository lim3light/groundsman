# Discord Verification Bot

A production-grade Discord verification bot with AI-assisted moderation. Users verify through a persistent channel message, answer questions via modal popups, and submissions are reviewed by moderators — manually or via an LLM — in private threads.

---

# For tracking updates check --- [`CHANGELOG.md`](./CHANGELOG.md).


## Table of Contents

- [Features](#features)
- [How It Works](#how-it-works)
- [Project Structure](#project-structure)
- [Prerequisites](#prerequisites)
- [Installation](#installation)
- [Configuration](#configuration)
- [Running the Bot](#running-the-bot)
- [Discord Server Setup](#discord-server-setup)
- [Admin Commands](#admin-commands)
- [Environment Variables](#environment-variables)
- [Tech Stack](#tech-stack)
- [Architecture](#architecture)

---

## Features

- **Two verification paths** — Visitor and RM Fan, each with their own distinct set of questions
- **Discord modal popups** — users answer 5 questions directly inside Discord, no DMs or external forms
- **Word count enforcement** — each answer is validated for a minimum of 5 and maximum of 60 words before submission is accepted
- **Duplicate submission prevention** — if a user already has a pending verification, they cannot submit again until it is resolved
- **Private mod-review threads** — every submission automatically creates a private thread in your mod channel, one thread per user
- **Manual review** — moderators pick Accept as Visitor, Accept as Fan, or Reject from a dropdown
- **AI-assisted review** — moderators can trigger an LLM analysis of the user's answers; the AI returns a structured recommendation with confidence score, reasoning, and red flags
- **AI output validation** — LLM responses are always validated against a strict JSON schema before any action is taken; if the AI returns garbage, the bot falls back gracefully and asks the mod to review manually
- **Automatic role assignment** — on decision, the correct role is assigned (visitor role, fan role, or rejected role)
- **Log channel** — every decision is posted as a rich embed to a dedicated log channel
- **Welcome message** — accepted users receive a welcome embed in the welcome channel
- **Thread archiving** — review threads are automatically locked and archived after a decision
- **Persistent buttons** — the verification message buttons survive bot restarts
- **Per-guild configuration** — all settings (roles, channels, questions, word limits) are stored in MongoDB per server; nothing is hardcoded
- **Admin slash commands** — full setup and configuration via `/setup_verification` and `/configure`
- **Structured logging** — all events logged to both stdout and a `logs/bot.log` file

---

## How It Works

### From the User's Perspective

1. User joins the server and lands in the onboarding/verification channel
2. They see a persistent message with two buttons: **Verify as Visitor** and **Verify as RM Fan**
3. They click a button — a popup (modal) immediately appears with 5 questions
4. They fill in their answers (min 5 words, max 60 words each) and submit
5. They receive an ephemeral confirmation: *"Your verification is under review"*
6. A moderator reviews their submission and makes a decision
7. If accepted: they receive the appropriate role and a welcome message appears in the welcome channel
8. If rejected: they receive the rejected role

### From the Moderator's Perspective

1. A new private thread appears in the mod-review channel for every submission
2. The thread contains a full embed with the user's answers, username, user ID, and verification type
3. Moderator has two options:
   - **Manual Review** — a dropdown with Accept as Visitor / Accept as Fan / Reject
   - **AI Analyze** — sends the answers to the LLM and posts a recommendation embed with confidence score, reasoning, and any red flags. The mod then confirms or overrides the AI's decision
4. Once a decision is made, roles are assigned, the log is updated, a welcome message is posted (if accepted), and the thread is archived

---

## Project Structure

```
verificationbot/
│
├── main.py                          # Entrypoint — starts the bot
├── config.py                        # All settings, default questions, word limits
├── requirements.txt                 # Python dependencies
├── .env.example                     # Template for your .env file
├── README.md                        # This file
├── ARCHITECTURE.md                  # Full system architecture, data flow, DB schemas
├── CHANGELOG.md                     # Version history and planned features
│
├── ai/                              # AI layer — isolated from everything else
│   └── openrouter_client.py         # Calls OpenRouter API, validates JSON output,
│                                    # handles timeouts and parse failures
│
├── bot/                             # Discord layer — all discord.py code lives here
│   ├── bot.py                       # VerificationBot class — wires all components
│   │                                # together, manages lifecycle (startup/shutdown)
│   │
│   ├── cogs/                        # Slash command groups
│   │   └── setup_cog.py             # /setup_verification and /configure commands
│   │                                # for admins to configure the bot
│   │
│   ├── modals/                      # Discord modal (popup) definitions
│   │   └── verification_modal.py    # The 5-question modal shown when user clicks
│   │                                # a verify button. Dynamically built from
│   │                                # guild config questions at runtime
│   │
│   └── views/                       # Discord UI views (buttons, dropdowns)
│       ├── verification_view.py     # Persistent view with Visitor and Fan buttons
│       │                            # Posted once in the verify channel.
│       │                            # Survives bot restarts via stable custom_ids
│       │
│       └── review_view.py           # View posted in each mod-review thread.
│                                    # Contains manual review dropdown,
│                                    # AI Analyze button, and AI confirm/override buttons
│
├── db/                              # Persistence layer — all MongoDB operations
│   ├── models.py                    # Pydantic models for all DB documents:
│   │                                # Verification, GuildConfig, LLMAnalysis,
│   │                                # QuestionAnswer and all enums
│   │
│   ├── mongo_client.py              # Initialises the Motor async client,
│   │                                # creates indexes on startup
│   │
│   ├── guild_config_repo.py         # All DB operations for guild configuration:
│   │                                # get, upsert, set individual fields
│   │
│   └── verification_repo.py         # All DB operations for verification documents:
│                                    # create, get_pending, get_by_thread,
│                                    # set_thread_id, set_llm_analysis, resolve
│
├── services/                        # Business logic layer
│   ├── verification_service.py      # Submission pipeline: validates answers,
│   │                                # checks for duplicates, persists to DB
│   │
│   └── review_service.py            # Review pipeline: creates mod threads,
│                                    # posts embeds, finalizes decisions,
│                                    # assigns roles, posts logs and welcome messages
│                                    # All side effects run via asyncio.gather
│
└── utils/                           # Shared utilities
    ├── logger.py                    # Configures logging to stdout + logs/bot.log
    └── validators.py                # Word count validation logic for answers
```

### Why This Structure

The project is split into four strict layers, and they only communicate downward — Discord layer never touches the database directly, and the AI layer never touches Discord:

```
Discord Layer  (bot/, modals, views)
      ↓
Business Logic (services/)
      ↓
AI Layer       (ai/)      ←── only called from services
      ↓
Persistence    (db/)
```

This means you can swap out the AI provider, change the database, or rework the Discord UI without touching the other layers.

---

## Prerequisites

- Python 3.11 or higher
- MongoDB instance (local or cloud — MongoDB Atlas free tier works fine)
- A Discord application and bot token ([Discord Developer Portal](https://discord.com/developers/applications))
- An OpenRouter account and API key ([openrouter.ai](https://openrouter.ai)) — free tier is sufficient to start

---

## Installation

**1. Clone the repository**
```bash
git clone <your-repo-url>
cd verificationbot
```

**2. Create a virtual environment**
```bash
python -m venv venv

# On Linux/macOS
source venv/bin/activate

# On Windows
venv\Scripts\activate
```

**3. Install dependencies**
```bash
pip install -r requirements.txt
```

**4. Set up your environment file**
```bash
cp .env.example .env
```
Open `.env` and fill in your values (see [Environment Variables](#environment-variables) below).

---

## Configuration

### Discord Bot Settings

In the [Discord Developer Portal](https://discord.com/developers/applications), make sure your bot has the following enabled:

Under **Bot → Privileged Gateway Intents**:
- ✅ Server Members Intent
- ✅ Message Content Intent

Under **OAuth2 → URL Generator**, your bot needs these scopes and permissions:

Scopes:
- `bot`
- `applications.commands`

Bot Permissions:
- Manage Roles
- Send Messages
- Create Private Threads
- Send Messages in Threads
- Manage Threads
- Read Message History
- View Channels

### MongoDB

The bot works with any MongoDB instance. The free tier of [MongoDB Atlas](https://www.mongodb.com/atlas) is sufficient for most servers. Set your connection string in `MONGO_URI` in your `.env` file.

The bot automatically creates all required collections and indexes on first startup — you do not need to create anything manually.

### OpenRouter

Sign up at [openrouter.ai](https://openrouter.ai) and create an API key. The default model is `meta-llama/llama-3.1-8b-instruct:free` which is free with no cost. You can change the model in your `.env` file — any OpenRouter-compatible model works.

---

## Running the Bot

```bash
python main.py
```

On first run you will see logs confirming:
- MongoDB connected
- Indexes verified
- Cogs loaded
- Slash commands synced
- Bot ready

---

## Discord Server Setup

After the bot is running and has joined your server, run these commands **in order** — each one is a slash command available to server administrators:

**Step 1 — Post the verification message**

Go to your verification channel and run:
```
/setup_verification
```
This posts the persistent Visitor / Fan buttons message in that channel and saves the channel and message IDs to the database.

**Step 2 — Set the roles**
```
/configure roles visitor_role:@Visitor fan_role:@RMFan rejected_role:@Rejected
```
These are the roles that get assigned on each outcome. Create them in your server first if they don't exist.

**Step 3 — Set the channels**
```
/configure channels mod_review:#mod-review log_channel:#mod-log welcome_channel:#welcome
```
- `mod_review` — where private review threads are created (moderators only)
- `log_channel` — where every decision is logged as an embed
- `welcome_channel` — where accepted users receive a welcome message

**Step 4 — (Optional) Adjust word limits**
```
/configure wordlimits minimum:5 maximum:60
```
Default is 5–60 words per answer. Adjust to suit your community.

That's it. The bot is fully operational.

---

## Admin Commands

| Command | Description |
|---|---|
| `/setup_verification` | Posts the persistent verification message in the current channel |
| `/configure roles` | Sets visitor, fan, and rejected roles |
| `/configure channels` | Sets mod-review, log, and welcome channels |
| `/configure wordlimits` | Sets minimum and maximum word count per answer |

All commands require Administrator permission in the server.

---

## Environment Variables

| Variable | Required | Default | Description |
|---|---|---|---|
| `DISCORD_TOKEN` | ✅ | — | Your Discord bot token |
| `MONGO_URI` | ✅ | `mongodb://localhost:27017` | MongoDB connection string |
| `MONGO_DB_NAME` | ❌ | `verificationbot` | Name of the MongoDB database |
| `OPENROUTER_API_KEY` | ✅ | — | Your OpenRouter API key |
| `OPENROUTER_MODEL` | ❌ | `meta-llama/llama-3.1-8b-instruct:free` | Model to use for AI analysis |
| `OPENROUTER_TIMEOUT` | ❌ | `30` | Seconds before AI request times out |
| `GUILD_ID` | ❌ | — | If set, syncs slash commands to this guild instantly (useful during development). Leave unset for global sync in production. |

---

## Tech Stack

| Component | Technology |
|---|---|
| Bot framework | [discord.py 2.3](https://discordpy.readthedocs.io/) |
| Database | [MongoDB](https://www.mongodb.com/) via [Motor](https://motor.readthedocs.io/) (async driver) |
| Data validation | [Pydantic v2](https://docs.pydantic.dev/) |
| AI provider | [OpenRouter](https://openrouter.ai/) (free LLM tier) |
| HTTP client | [httpx](https://www.python-httpx.org/) (async) |
| Settings management | [pydantic-settings](https://docs.pydantic.dev/latest/concepts/pydantic_settings/) |
| Python version | 3.11+ |

---

## Architecture

For a full breakdown of the system design — component diagrams, data flow, database schemas, scaling risks, and design decisions — see [`ARCHITECTURE.md`](./ARCHITECTURE.md).

For version history and planned features, see [`CHANGELOG.md`](./CHANGELOG.md).