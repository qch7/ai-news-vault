from pathlib import Path

import pytest
from playwright.sync_api import Error as PlaywrightError

from ai_news_vault.browser import should_wait_for_manual_review
from ai_news_vault.content import (
    find_existing_html_files,
    looks_blocked,
    normalize_markdown,
    normalize_readable_text,
    publication_date_from_markdown,
    rename_existing_files_with_dates,
    save_current_page,
    site_cleanup_rules,
    strip_leading_markdown_chrome,
)
from ai_news_vault.core import (
    apply_openai_language,
    filename_prefix_from_config,
    normalize_publication_date,
    normalize_text_format,
    output_paths_for_page,
    publication_date_for_page,
    sanitize_filename,
    title_for_filename,
)
from ai_news_vault.news import (
    append_saved_urls,
    canonical_url_from_saved_html,
    content_site_for_url,
    expand_news_overview,
    incremental_discovery_stop_reason,
    is_content_overview_url,
    load_more_control_options,
    normalize_article_urls,
    read_archived_article_urls,
    read_saved_urls,
    wait_for_article_url_update,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, "md"),
        ("markdown", "md"),
        (".MD", "md"),
        ("txt", "txt"),
    ],
)
def test_normalize_text_format(value: str | None, expected: str) -> None:
    assert normalize_text_format(value) == expected


def test_normalize_text_format_rejects_unknown_format() -> None:
    with pytest.raises(ValueError, match="md.*txt"):
        normalize_text_format("pdf")


def test_apply_openai_language_replaces_existing_locale() -> None:
    source = "https://openai.com/zh-Hant/index/example/?ref=test#part"

    localized = apply_openai_language(source, "zh-Hans-CN")

    assert localized == "https://openai.com/zh-Hans-CN/index/example/?ref=test#part"


def test_apply_openai_language_removes_locale_for_english() -> None:
    source = "https://openai.com/zh-Hans-CN/news/"

    assert apply_openai_language(source, "en") == "https://openai.com/news/"


def test_sanitize_filename_removes_windows_invalid_characters() -> None:
    assert sanitize_filename('a:b/c*?"d"') == "a_b_c_d"


def test_normalize_readable_text_collapses_blanks_and_duplicates() -> None:
    source = "Title\r\n\r\n\r\nParagraph\u00a0 one\r\nParagraph\u00a0 one\r\n"

    assert normalize_readable_text(source) == "Title\n\nParagraph one\n"


def test_normalize_markdown_preserves_structure() -> None:
    source = "# Title\r\n\r\n\r\n- first\r\n- second\r\n"

    assert normalize_markdown(source) == "# Title\n\n- first\n- second\n"


def test_strip_leading_markdown_chrome_removes_empty_image_and_heading() -> None:
    source = "![](https://example.com/logo.svg)\n\n# \n\nArticle summary\n"

    assert strip_leading_markdown_chrome(source) == "Article summary\n"


def test_claude_cleanup_rules_remove_hidden_components_and_related_posts() -> None:
    selectors, trim_from = site_cleanup_rules("https://claude.com/blog/artifacts-in-claude-code")

    assert ".w-condition-invisible" in selectors
    assert ".w-dyn-empty" in selectors
    assert trim_from == ".blog_related_section_wrap"


def test_other_sites_do_not_receive_claude_cleanup_rules() -> None:
    assert site_cleanup_rules("https://openai.com/news/") == ((), None)


def test_find_existing_html_files_can_filter_by_site_prefix(tmp_path: Path) -> None:
    claude_html = tmp_path / "claude_article.html"
    openai_html = tmp_path / "openai_article.html"
    claude_html.write_text("<html></html>", encoding="utf-8")
    openai_html.write_text("<html></html>", encoding="utf-8")

    assert find_existing_html_files(tmp_path, "claude_*.html") == [claude_html]


def test_looks_blocked_detects_verification_page() -> None:
    assert looks_blocked("Checking your browser before continuing", min_text_chars=10)
    assert not looks_blocked("A" * 600, min_text_chars=500)


@pytest.mark.parametrize(
    ("pause", "blocked", "auto_pass", "expected"),
    [
        (False, True, False, True),
        (False, True, True, False),
        (True, True, True, True),
        (True, False, True, True),
        (False, False, False, False),
    ],
)
def test_auto_pass_only_skips_automatic_block_review(
    pause: bool,
    blocked: bool,
    auto_pass: bool,
    expected: bool,
) -> None:
    assert should_wait_for_manual_review(pause, blocked, auto_pass) is expected


def test_saved_url_manifest_merges_deduplicates_and_sorts(tmp_path: Path) -> None:
    manifest = tmp_path / "saved_urls.yaml"

    append_saved_urls(manifest, ["https://example.com/b", "https://example.com/a"])
    append_saved_urls(manifest, ["https://example.com/a", "https://example.com/c"])

    assert read_saved_urls(manifest) == {
        "https://example.com/a",
        "https://example.com/b",
        "https://example.com/c",
    }
    assert manifest.read_text(encoding="utf-8").splitlines() == [
        "urls:",
        "- https://example.com/a",
        "- https://example.com/b",
        "- https://example.com/c",
    ]


def test_saved_urls_can_be_bootstrapped_from_archived_html(tmp_path: Path) -> None:
    article = tmp_path / "article.html"
    unsupported = tmp_path / "unsupported.html"
    article.write_text(
        '<html><head><link href="https://claude.com/blog/example" rel="canonical"></head></html>',
        encoding="utf-8",
    )
    unsupported.write_text(
        '<html><head><link rel="canonical" href="https://example.com/post"></head></html>',
        encoding="utf-8",
    )

    assert canonical_url_from_saved_html(article) == "https://claude.com/blog/example"
    assert read_archived_article_urls(tmp_path, "https://claude.com/blog", "en") == {
        "https://claude.com/blog/example"
    }


@pytest.mark.parametrize(
    ("url", "site"),
    [
        ("https://openai.com/news/", "openai"),
        ("https://openai.com/zh-Hans-CN/news/", "openai"),
        ("https://claude.com/blog", "claude"),
        ("https://claude.com/blog?category=product", "claude"),
    ],
)
def test_supported_content_overviews(url: str, site: str) -> None:
    assert is_content_overview_url(url)
    assert content_site_for_url(url) == site


def test_claude_blog_article_urls_are_filtered_and_deduplicated() -> None:
    hrefs = [
        "https://claude.com/blog",
        "https://claude.com/blog/artifacts-in-claude-code?utm_source=test#intro",
        "https://claude.com/blog/artifacts-in-claude-code",
        "https://claude.com/product/overview",
        "https://example.com/blog/not-claude",
    ]

    assert normalize_article_urls(hrefs, "https://claude.com/blog", "en") == [
        "https://claude.com/blog/artifacts-in-claude-code"
    ]


def test_load_more_controls_are_site_specific() -> None:
    openai_selector, _ = load_more_control_options("https://openai.com/news/")
    claude_selector, _ = load_more_control_options("https://claude.com/blog")

    assert openai_selector == "button, [role='button']"
    assert "a.w-pagination-next" in claude_selector


def test_wait_for_article_url_update_polls_until_new_url(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakePage:
        def __init__(self) -> None:
            self.waits: list[int] = []

        def wait_for_timeout(self, wait_ms: int) -> None:
            self.waits.append(wait_ms)

    responses = iter(
        [
            ["https://openai.com/index/first/"],
            [
                "https://openai.com/index/first/",
                "https://openai.com/index/second/",
            ],
        ]
    )
    monkeypatch.setattr(
        "ai_news_vault.news.extract_article_urls",
        lambda *_args: next(responses),
    )
    page = FakePage()

    urls = wait_for_article_url_update(
        page,
        "https://openai.com/news/",
        "en",
        ["https://openai.com/index/first/"],
        1_500,
    )

    assert urls[-1] == "https://openai.com/index/second/"
    assert page.waits == [500, 500]


def test_wait_for_article_url_update_survives_navigation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakePage:
        def __init__(self) -> None:
            self.load_waits = 0

        def wait_for_timeout(self, _wait_ms: int) -> None:
            return None

        def wait_for_load_state(self, _state: str, timeout: int) -> None:
            assert timeout > 0
            self.load_waits += 1

    responses = iter(
        [
            PlaywrightError("Execution context was destroyed"),
            [
                "https://claude.com/blog/first",
                "https://claude.com/blog/second",
            ],
        ]
    )

    def extract_after_navigation(*_args: object) -> list[str]:
        response = next(responses)
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(
        "ai_news_vault.news.extract_article_urls",
        extract_after_navigation,
    )
    page = FakePage()

    urls = wait_for_article_url_update(
        page,
        "https://claude.com/blog",
        "en",
        ["https://claude.com/blog/first"],
        1_500,
    )

    assert urls[-1] == "https://claude.com/blog/second"
    assert page.load_waits == 1


def test_expand_overview_retries_when_load_control_is_not_ready(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakePage:
        def evaluate(self, _script: str) -> None:
            return None

        def wait_for_timeout(self, _wait_ms: int) -> None:
            return None

    first = ["https://claude.com/blog/first"]
    second = [*first, "https://claude.com/blog/second"]
    click_results = iter([False, True])
    click_calls = []

    monkeypatch.setattr(
        "ai_news_vault.news.extract_article_urls",
        lambda *_args: first,
    )
    monkeypatch.setattr(
        "ai_news_vault.news.click_load_more_once",
        lambda *_args: click_calls.append(True) or next(click_results),
    )
    monkeypatch.setattr(
        "ai_news_vault.news.wait_for_article_url_update",
        lambda *_args: second,
    )

    urls = expand_news_overview(
        FakePage(),
        "https://claude.com/blog",
        "en",
        max_clicks=1,
        wait_ms=1_500,
    )

    assert urls == second
    assert len(click_calls) == 2


def test_incremental_overview_stops_before_clicking_after_saved_frontier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakePage:
        pass

    newest = "https://claude.com/blog/newest"
    saved = {
        "https://claude.com/blog/saved-1",
        "https://claude.com/blog/saved-2",
        "https://claude.com/blog/saved-3",
    }
    visible = [newest, *sorted(saved)]
    click_calls = []
    monkeypatch.setattr(
        "ai_news_vault.news.extract_article_urls",
        lambda *_args: visible,
    )
    monkeypatch.setattr(
        "ai_news_vault.news.click_load_more_once",
        lambda *_args: click_calls.append(True) or True,
    )

    urls = expand_news_overview(
        FakePage(),
        "https://claude.com/blog",
        "en",
        max_clicks=None,
        wait_ms=1_500,
        saved_urls=saved,
        stop_after_saved=3,
    )

    assert urls == visible
    assert click_calls == []


def test_incremental_discovery_stops_when_max_new_urls_is_satisfied() -> None:
    urls = [
        "https://openai.com/index/new-1/",
        "https://openai.com/index/new-2/",
        "https://openai.com/index/old/",
    ]

    reason = incremental_discovery_stop_reason(
        urls,
        {"https://openai.com/index/old/"},
        stop_after_saved=3,
        max_new_urls=2,
    )

    assert reason == "found 2 new URLs, enough for --max-pages 2"


def test_openai_article_url_localization_is_preserved() -> None:
    hrefs = [
        "https://openai.com/index/example-post/?utm_source=test",
        "https://openai.com/research/example",
    ]

    assert normalize_article_urls(hrefs, "https://openai.com/news/", "zh-Hans-CN") == [
        "https://openai.com/zh-Hans-CN/index/example-post/"
    ]


def test_site_specific_filename_prefix() -> None:
    config = {
        "output": {
            "filename_prefix": "fallback",
            "filename_prefixes": {"openai": "openai", "claude": "claude"},
        }
    }

    assert filename_prefix_from_config(config, "https://claude.com/blog/example") == "claude"
    assert filename_prefix_from_config(config, "https://example.com/article") == "fallback"


def test_claude_title_suffix_is_removed() -> None:
    class FakePage:
        @staticmethod
        def title() -> str:
            return "Artifacts in Claude Code | Claude by Anthropic"

    assert title_for_filename(FakePage(), "https://claude.com/blog/example") == (
        "Artifacts in Claude Code"
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2026-07-24T08:30:00Z", "2026-07-24"),
        ("2026/7/4", "2026-07-04"),
        ("2026年7月4日", "2026-07-04"),
        ("July 4, 2026", "2026-07-04"),
        ("Recorded: December 9, 2024", "2024-12-09"),
        ("not a date", None),
    ],
)
def test_normalize_publication_date(value: str, expected: str | None) -> None:
    assert normalize_publication_date(value) == expected


def test_publication_date_prefers_first_valid_structured_candidate() -> None:
    class FakePage:
        @staticmethod
        def evaluate(_script: str) -> list[str]:
            return ["invalid", "2026-07-24T08:30:00Z", "2025-01-01"]

    assert publication_date_for_page(FakePage()) == "2026-07-24"


def test_output_filename_starts_with_publication_date(tmp_path: Path) -> None:
    class FakePage:
        @staticmethod
        def title() -> str:
            return "Example article | OpenAI"

        @staticmethod
        def evaluate(_script: str) -> list[str]:
            return ["2026-07-24T08:30:00Z"]

    html_path, text_path = output_paths_for_page(
        FakePage(),
        "https://openai.com/index/example/",
        tmp_path,
        "openai",
        "md",
    )

    assert html_path.name == "2026-07-24_openai_Example_article.html"
    assert text_path.name == "2026-07-24_openai_Example_article.md"


def test_markdown_date_overrides_page_metadata_during_save(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FakePage:
        @staticmethod
        def title() -> str:
            return "Launching Health in ChatGPT | OpenAI"

        @staticmethod
        def content() -> str:
            return "<html><body>Article</body></html>"

        @staticmethod
        def evaluate(_script: str) -> list[str]:
            return ["2026-07-22T05:30:00Z"]

    monkeypatch.setattr(
        "ai_news_vault.content.extract_page_text",
        lambda *_args: "July 23, 2026\n\n# Launching Health in ChatGPT\n",
    )

    _text_len, _text, html_path, markdown_path = save_current_page(
        FakePage(),
        "https://openai.com/index/health-in-chatgpt/",
        tmp_path,
        "openai",
        True,
        True,
        "md",
    )

    assert html_path.name == "2026-07-23_openai_Launching_Health_in_ChatGPT.html"
    assert markdown_path.name == "2026-07-23_openai_Launching_Health_in_ChatGPT.md"
    assert html_path.exists()
    assert markdown_path.exists()


def test_rename_existing_html_and_markdown_with_publication_date(tmp_path: Path) -> None:
    old_html = tmp_path / "openai_Example_article.html"
    old_md = tmp_path / "openai_Example_article.md"
    old_html.write_text(
        """
        <!doctype html>
        <html>
          <head>
            <title>Example article | OpenAI</title>
            <link rel="canonical" href="https://openai.com/index/example/">
            <script type="application/ld+json">
              {"@type": "NewsArticle", "datePublished": "2026-07-24T08:30:00Z"}
            </script>
          </head>
          <body><main><p>Example body</p></main></body>
        </html>
        """,
        encoding="utf-8",
    )
    old_md.write_text("# Example article\n", encoding="utf-8")
    config = {"output": {"filename_prefixes": {"openai": "openai"}}}

    renamed = rename_existing_files_with_dates(tmp_path, config)

    new_html = tmp_path / "2026-07-24_openai_Example_article.html"
    new_md = tmp_path / "2026-07-24_openai_Example_article.md"
    assert renamed == [(old_html, new_html)]
    assert new_html.exists()
    assert new_md.read_text(encoding="utf-8") == "# Example article\n"
    assert not old_html.exists()
    assert not old_md.exists()


@pytest.mark.parametrize(
    ("markdown", "expected"),
    [
        ("# Claude article\n\n- Date\n\n  June 18, 2026\n", "2026-06-18"),
        ("# OpenAI article\n\nJuly 24, 2026\n\nArticle body\n", "2026-07-24"),
        ("---\ndate: 2026-07-24T08:30:00Z\n---\n# Article\n", "2026-07-24"),
        (
            "March 5, 2024\n\n# Article\n\nEmail excerpt\n\nDate: Sun, Nov 22, 2015",
            "2024-03-05",
        ),
        ("# Article\n\nThe roadmap mentions July 24, 2026 in this paragraph.\n", None),
    ],
)
def test_publication_date_from_markdown(markdown: str, expected: str | None) -> None:
    assert publication_date_from_markdown(markdown) == expected


def test_rename_markdown_without_html(tmp_path: Path) -> None:
    old_md = tmp_path / "claude_Example_article.md"
    old_md.write_text(
        "# Example article\n\n- Date\n\n  June 18, 2026\n\nArticle body.\n",
        encoding="utf-8",
    )

    renamed = rename_existing_files_with_dates(tmp_path, {})

    new_md = tmp_path / "2026-06-18_claude_Example_article.md"
    assert renamed == [(old_md, new_md)]
    assert new_md.exists()
    assert not old_md.exists()


def test_markdown_without_trusted_top_date_is_not_renamed(tmp_path: Path) -> None:
    old_md = tmp_path / "openai_Example_article.md"
    old_md.write_text(
        "# Example article\n\nThe body mentions July 24, 2026 in a sentence.\n",
        encoding="utf-8",
    )

    assert rename_existing_files_with_dates(tmp_path, {}) == []
    assert old_md.exists()


def test_dotted_titles_do_not_lose_their_version_suffix(tmp_path: Path) -> None:
    malformed = tmp_path / "2026-03-03_openai_GPT-5.md"
    unprocessed = tmp_path / "openai_GPT-5.3_Instant_System_Card.md"
    malformed.write_text(
        "March 3, 2026\n\n# GPT-5.3 Instant: Smoother, more useful everyday conversations\n",
        encoding="utf-8",
    )
    unprocessed.write_text(
        "March 3, 2026\n\n# GPT-5.3 Instant System Card\n",
        encoding="utf-8",
    )

    rename_existing_files_with_dates(tmp_path, {})

    repaired = (
        tmp_path
        / "2026-03-03_openai_GPT-5.3_Instant__Smoother,_more_useful_everyday_conversations.md"
    )
    newly_dated = tmp_path / "2026-03-03_openai_GPT-5.3_Instant_System_Card.md"
    assert repaired.exists()
    assert newly_dated.exists()
    assert not malformed.exists()
    assert not unprocessed.exists()


def test_undated_html_uses_already_dated_markdown_as_companion(tmp_path: Path) -> None:
    old_html = tmp_path / "openai_Example_article.html"
    dated_md = tmp_path / "2025-02-04_openai_Example_article.md"
    old_html.write_text(
        """
        <!doctype html>
        <html>
          <head>
            <title>Example article | OpenAI</title>
            <link rel="canonical" href="https://openai.com/index/example/">
            <script>
              self.__next_data = '\\"publicationDateText\\":\\"February 4, 2025\\"';
            </script>
          </head>
          <body><main><h1>Example article</h1></main></body>
        </html>
        """,
        encoding="utf-8",
    )
    dated_md.write_text("February 4, 2025\n\n# Example article\n", encoding="utf-8")
    config = {"output": {"filename_prefixes": {"openai": "openai"}}}

    rename_existing_files_with_dates(tmp_path, config)

    dated_html = tmp_path / "2025-02-04_openai_Example_article.html"
    assert dated_html.exists()
    assert dated_md.exists()
    assert not old_html.exists()


def test_markdown_date_overrides_wrong_existing_html_date(tmp_path: Path) -> None:
    wrong_html = tmp_path / "2024-03-13_openai_Introducing_OpenAI.html"
    accurate_md = tmp_path / "2015-12-11_openai_Introducing_OpenAI.md"
    wrong_html.write_text(
        """
        <!doctype html>
        <html>
          <head>
            <title>Introducing OpenAI | OpenAI</title>
            <link rel="canonical" href="https://openai.com/index/introducing-openai/">
          </head>
          <body><main><h1>Introducing OpenAI</h1></main></body>
        </html>
        """,
        encoding="utf-8",
    )
    accurate_md.write_text("December 11, 2015\n\n# Introducing OpenAI\n", encoding="utf-8")

    rename_existing_files_with_dates(tmp_path, {})

    accurate_html = tmp_path / "2015-12-11_openai_Introducing_OpenAI.html"
    assert accurate_html.exists()
    assert accurate_md.exists()
    assert not wrong_html.exists()


def test_markdown_content_date_corrects_same_wrong_filename_date(tmp_path: Path) -> None:
    wrong_html = tmp_path / "2026-07-22_openai_Launching_Health_in_ChatGPT.html"
    wrong_md = tmp_path / "2026-07-22_openai_Launching_Health_in_ChatGPT.md"
    wrong_html.write_text(
        "<!doctype html><html><head></head><body><main>Article</main></body></html>",
        encoding="utf-8",
    )
    wrong_md.write_text("July 23, 2026\n\n# Launching Health in ChatGPT\n", encoding="utf-8")

    rename_existing_files_with_dates(tmp_path, {})

    corrected_html = tmp_path / "2026-07-23_openai_Launching_Health_in_ChatGPT.html"
    corrected_md = tmp_path / "2026-07-23_openai_Launching_Health_in_ChatGPT.md"
    assert corrected_html.exists()
    assert corrected_md.exists()
    assert not wrong_html.exists()
    assert not wrong_md.exists()


@pytest.mark.parametrize(
    ("html_title", "markdown_title", "expected_title"),
    [
        (
            "Findings_from_a_pilot_Anthropic-OpenAI_alignment_evaluation",
            "Findings_from_a_pilot_Anthropic–OpenAI_alignment_evaluation",
            "Findings_from_a_pilot_Anthropic-OpenAI_alignment_evaluation",
        ),
        (
            "AI_in_Japan-OpenAI’s_Japan_Economic_Blueprint",
            "AI_in_Japan—OpenAI’s_Japan_Economic_Blueprint",
            "AI_in_Japan-OpenAI’s_Japan_Economic_Blueprint",
        ),
        ("GPT-4.5_system_card", "GPT-4.5_System_Card", "GPT-4.5_System_Card"),
    ],
)
def test_equivalent_archive_titles_are_aligned_to_markdown_date(
    tmp_path: Path,
    html_title: str,
    markdown_title: str,
    expected_title: str,
) -> None:
    wrong_html = tmp_path / f"2026-07-22_openai_{html_title}.html"
    accurate_md = tmp_path / f"2025-10-22_openai_{markdown_title}.md"
    wrong_html.write_text(
        "<!doctype html><html><head></head><body><main>Article</main></body></html>",
        encoding="utf-8",
    )
    accurate_md.write_text("October 22, 2025\n\n# Article\n", encoding="utf-8")

    rename_existing_files_with_dates(tmp_path, {})

    expected_stem = f"2025-10-22_openai_{expected_title}"
    assert (tmp_path / f"{expected_stem}.html").exists()
    assert (tmp_path / f"{expected_stem}.md").exists()
    assert not wrong_html.exists()
    if accurate_md.name != f"{expected_stem}.md":
        assert not accurate_md.exists()


def test_ambiguous_normalized_archive_identity_is_not_paired(tmp_path: Path) -> None:
    html = tmp_path / "2026-07-22_openai_Example-Article.html"
    first_md = tmp_path / "2025-10-22_openai_Example–Article.md"
    second_md = tmp_path / "2025-10-23_openai_Example—Article.md"
    html.write_text(
        "<!doctype html><html><head></head><body><main>Article</main></body></html>",
        encoding="utf-8",
    )
    first_md.write_text("October 22, 2025\n\n# Article\n", encoding="utf-8")
    second_md.write_text("October 23, 2025\n\n# Article\n", encoding="utf-8")

    assert rename_existing_files_with_dates(tmp_path, {}) == []
    assert html.exists()
    assert first_md.exists()
    assert second_md.exists()


def test_case_only_html_name_difference_is_aligned(tmp_path: Path) -> None:
    html = tmp_path / "2025-02-27_openai_GPT-4.5_system_card.html"
    markdown = tmp_path / "2025-02-27_openai_GPT-4.5_System_Card.md"
    html.write_text(
        "<!doctype html><html><head></head><body><main>Article</main></body></html>",
        encoding="utf-8",
    )
    markdown.write_text("February 27, 2025\n\n# GPT-4.5 System Card\n", encoding="utf-8")

    rename_existing_files_with_dates(tmp_path, {})

    html_names = [path.name for path in tmp_path.glob("*.html")]
    assert html_names == ["2025-02-27_openai_GPT-4.5_System_Card.html"]
    assert markdown.exists()
