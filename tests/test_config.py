from config import Settings


def make_settings(owner_id: str = "", owner_ids: str = "") -> Settings:
    return Settings(
        _env_file=None,
        DISCORD_TOKEN="x",
        OPENROUTER_API_KEY="y",
        OWNER_ID=owner_id,
        OWNER_IDS=owner_ids,
    )


def test_owner_ids_empty_by_default():
    assert make_settings().owner_ids == []


def test_owner_ids_single_legacy_value():
    assert make_settings(owner_id="123").owner_ids == [123]


def test_owner_ids_comma_separated_in_legacy_field():
    """
    Regression test: OWNER_ID used to be typed Optional[int], which crashed
    the whole bot at startup if a comma-separated list was ever put there
    (an easy mistake once multi-owner support existed under a similarly-named
    OWNER_IDS var). OWNER_ID must tolerate the same comma-separated format.
    """
    assert make_settings(owner_id="1, 2, 3").owner_ids == [1, 2, 3]


def test_owner_ids_from_new_field():
    assert make_settings(owner_ids="10,20").owner_ids == [10, 20]


def test_owner_ids_merges_and_dedupes_both_fields():
    result = make_settings(owner_id="1, 2", owner_ids="2,3").owner_ids
    assert result == [1, 2, 3]
