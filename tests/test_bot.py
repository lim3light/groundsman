import discord

from bot import HowAreYouModal, VerificationPanelView, required_env_int


def test_modal_has_expected_inputs():
    modal = HowAreYouModal()
    children = [item for item in modal.children if isinstance(item, discord.ui.TextInput)]
    labels = [item.label for item in children]
    assert "How are you doing today?" in labels
    assert "Anything you'd like to share?" in labels


def test_verification_panel_has_yes_and_no_buttons():
    view = VerificationPanelView()
    buttons = [item for item in view.children if isinstance(item, discord.ui.Button)]
    labels = [button.label for button in buttons]
    assert "Yes" in labels
    assert "No" in labels


def test_required_env_int_parses_valid_integer(monkeypatch):
    monkeypatch.setenv("CHANNEL_A_ID", "123456")
    assert required_env_int("CHANNEL_A_ID") == 123456
