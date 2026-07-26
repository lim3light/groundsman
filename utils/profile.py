from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import discord

from utils.logger import get_logger

log = get_logger(__name__)


@dataclass
class UserProfile:
    avatar_url: Optional[str] = None
    banner_url: Optional[str] = None
    clan_tag: Optional[str] = None


async def fetch_user_profile(member: discord.Member, client: discord.Client) -> UserProfile:
    avatar_url = str(member.display_avatar.url) if member.display_avatar else None
    clan_tag = getattr(getattr(member, "clan", None), "tag", None)

    banner_url = None
    try:
        user = await client.fetch_user(member.id)
        if user.banner:
            banner_url = str(user.banner.url)
    except Exception as exc:
        log.debug("Could not fetch banner for user %s: %s", member.id, exc)

    return UserProfile(avatar_url=avatar_url, banner_url=banner_url, clan_tag=clan_tag)
