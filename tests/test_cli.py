import sys

from ai_news_vault.cli import parse_args, resolve_save_html


def test_rendered_html_is_disabled_without_config_or_cli_override() -> None:
    assert resolve_save_html({}, None) is False


def test_rendered_html_can_be_enabled_or_disabled_explicitly() -> None:
    enabled_config = {"output": {"save_html": True}}

    assert resolve_save_html(enabled_config, None) is True
    assert resolve_save_html({}, True) is True
    assert resolve_save_html(enabled_config, False) is False


def test_cli_supports_html_and_no_html(monkeypatch) -> None:
    monkeypatch.setattr(sys, "argv", ["ai-news", "--html"])
    assert parse_args().save_html is True

    monkeypatch.setattr(sys, "argv", ["ai-news", "--no-html"])
    assert parse_args().save_html is False
