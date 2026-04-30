import discord

from bot import HowAreYouModal, is_pinging_bot


class _DummyAuthor:
    def __init__(self, *, is_bot=False):
        self.bot = is_bot


class _DummyMention:
    def __init__(self, user_id: int):
        self.id = user_id


class _DummyMessage:
    def __init__(self, mentions, *, author_is_bot=False):
        self.author = _DummyAuthor(is_bot=author_is_bot)
        self.mentions = mentions


def test_is_pinging_bot_true_when_mentioned():
    message = _DummyMessage(mentions=[_DummyMention(1234), _DummyMention(9999)])
    assert is_pinging_bot(message, 9999) is True


def test_is_pinging_bot_false_for_bot_authors():
    message = _DummyMessage(mentions=[_DummyMention(9999)], author_is_bot=True)
    assert is_pinging_bot(message, 9999) is False


def test_modal_has_expected_inputs():
    modal = HowAreYouModal()
    children = [item for item in modal.children if isinstance(item, discord.ui.TextInput)]
    labels = [item.label for item in children]
    assert "How are you doing today?" in labels
    assert "Anything you'd like to share?" in labels
