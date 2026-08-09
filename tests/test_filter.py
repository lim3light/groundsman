from utils.filter import check_answers

CLEAN_ANSWERS = [
    "I have followed the club since the Zidane era and love the history.",
    "My favourite memory is the 2014 Lisbon final, an unforgettable night.",
    "A friend invited me here and I wanted a place to talk football.",
]


def test_all_clean():
    r = check_answers(CLEAN_ANSWERS, ["normaluser", "Normal Nick"])
    assert r.flagged is False
    assert r.flagged_answers == []
    assert r.flagged_id == []


def test_slur_in_answer():
    dirty = CLEAN_ANSWERS[:2] + ["heil to the leader, we salute the regime"]
    r = check_answers(dirty, ["normaluser", "Normal Nick"])
    assert r.flagged is True
    assert len(r.flagged_answers) == 1
    assert r.flagged_id == []


def test_slur_in_username_only():
    r = check_answers(CLEAN_ANSWERS, ["nazi_fan_99", "Normal Nick"])
    assert r.flagged is True
    assert r.flagged_answers == []
    assert "nazi_fan_99" in r.flagged_id


def test_leet_evasion_is_caught():
    r = check_answers(["n4z1 salute honestly not cool at all today"], ["cleanname"])
    assert r.flagged is True


def test_repeated_char_evasion_is_caught():
    r = check_answers(["naaaaziiii honestly not cool at all today"], ["cleanname"])
    assert r.flagged is True


def test_doubled_letter_terms_are_not_matched_after_evasion_collapse():
    """
    Known limitation, not a regression introduced by these tests: repeated-char
    collapsing in _normalize() runs on the input text but not on the baseline
    terms themselves. A term with a doubled letter (e.g. "faggot", "nigger")
    collapses down with the input (e.g. "faggot" -> "fagot") and then never
    matches the un-collapsed term. Terms without doubled letters (e.g. "nazi",
    "heil", "cracker") are unaffected. Documented here so a future fix to
    _normalize() has a test to flip once addressed.
    """
    r = check_answers(["you are all a bunch of faggots honestly"], ["cleanname"])
    assert r.flagged is False


def test_link_in_answer_is_flagged():
    r = check_answers(["join my server at discord.gg/spamlink now please"], ["cleanname"])
    assert r.flagged is True
    assert r.has_links is True
    assert "link/URL" in r.matched_terms


def test_link_in_identity_is_not_link_flagged():
    """Documents an intentional choice: link detection runs on answers only."""
    r = check_answers(CLEAN_ANSWERS, ["join discord.gg/whatever", "Nick"])
    assert r.has_links is False
