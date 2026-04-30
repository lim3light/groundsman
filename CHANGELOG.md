# Changelog

All notable project changes are tracked here in chronological order.

## 2026-04-30

- Initialized Python Discord bot project using `discord.py`.
- Added bot behavior: when pinged, the bot replies and posts a button that opens a modal.
- Added `HowAreYouModal` with two questions and ephemeral acknowledgment on submit.
- Added runtime file logging to `logs/bot.log`.
- Added `requirements.txt` and `.env.example`.
- Added basic `pytest` tests for ping detection and modal shape.
- Added comprehensive `README.md` with architecture and usage docs.

## 2026-05-01

- Reworked bot to verification-panel architecture with persistent `Yes` and `No` UI in channel A.
- Added `No` path with user-only ephemeral response.
- Added `Yes` path to open `HowAreYouModal` and collect answers.
- Added review workflow: create submission thread in channel B named with submitting user ID.
- Added moderator dropdown (`Kudos` / `Poopers`) in review thread.
- Added `Kudos` path to forward approved submission details to channel C.
- Added required channel ID environment configuration (`CHANNEL_A_ID`, `CHANNEL_B_ID`, `CHANNEL_C_ID`).
- Updated `README.md` and `readme.md` with detailed `discord.py` API concept explanations.
- Updated tests to cover new verification panel and env parsing helpers.
