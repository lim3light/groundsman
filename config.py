from pydantic_settings import BaseSettings
from pydantic import Field


class Settings(BaseSettings):
    # Discord
    DISCORD_TOKEN: str

    # MongoDB
    MONGO_URI: str = "mongodb://localhost:27017"
    MONGO_DB_NAME: str = "verificationbot"

    # OpenRouter
    OPENROUTER_API_KEY: str
    OPENROUTER_MODEL: str = "meta-llama/llama-3.1-8b-instruct:free"
    OPENROUTER_BASE_URL: str = "https://openrouter.ai/api/v1"
    OPENROUTER_TIMEOUT: int = 30  # seconds

    # Optional: seed guild ID for first-time setup
    GUILD_ID: int | None = None

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


settings = Settings()

# Default questions — used when guild_config has none set yet.
# Admins can override via /configure questions command.
DEFAULT_VISITOR_QUESTIONS: list[str] = [
    "How did you find this server?",
    "What brings you here today?",
    "Tell us a bit about yourself.",
    "Have you read and agreed to the server rules? (yes/no + brief reason)",
    "What are your expectations from this community?",
]

DEFAULT_FAN_QUESTIONS: list[str] = [
    "How long have you been a fan and what got you into it?",
    "What is your favourite memory or moment related to your fandom?",
    "How did you find this server?",
    "What do you hope to contribute to this community?",
    "Is there anything else you'd like the mods to know about you?",
]

WORD_MIN: int = 5
WORD_MAX: int = 60
