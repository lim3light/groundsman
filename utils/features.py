from __future__ import annotations

from db.models import GuildConfig

# Beta feature keys — add a new constant here to gate a new experimental feature.
AVATAR_BANNER_ANALYSIS = "avatar_banner_analysis"


def is_beta_enabled(config: GuildConfig, feature: str) -> bool:
    return feature in config.beta_features
