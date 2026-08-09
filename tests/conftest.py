import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest

from db.models import GuildConfig
from config import DEFAULT_FAN_QUESTIONS, DEFAULT_VISITOR_QUESTIONS, WORD_MAX, WORD_MIN


@pytest.fixture
def guild_config() -> GuildConfig:
    return GuildConfig(
        guild_id="1000",
        visitor_questions=DEFAULT_VISITOR_QUESTIONS,
        fan_questions=DEFAULT_FAN_QUESTIONS,
        word_min=WORD_MIN,
        word_max=WORD_MAX,
        mod_role_ids=["555"],
        visitor_role_id="111",
        fan_role_id="222",
        rejected_role_id="333",
        roles_to_remove=["999"],
        mod_review_channel_id="777",
        log_channel_id="778",
        public_log_channel_id="779",
        welcome_channel_id="780",
        fast_track_enabled=True,
    )


@pytest.fixture
def good_fan_answers() -> list[str]:
    """Each answer clears the default 5-word minimum and stays under 60."""
    return [
        "I have followed the club since the Zidane era honestly.",
        "The 2014 Lisbon final is my favourite memory by far.",
        "A friend invited me here to talk football together.",
        "I hope to share match threads and discussion here.",
        "Nothing else, just happy to be part of this.",
    ]
