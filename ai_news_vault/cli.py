"""AI News Vault 主命令行入口。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .browser import (
    build_cdp_candidates,
    save_failed_urls_with_cdp_candidates,
    save_news_batch_with_cdp_candidates,
    save_with_cdp_candidates,
    save_with_launch,
    save_with_persistent,
)
from .content import clean_existing_html_files, looks_blocked, rename_existing_files_with_dates
from .core import (
    DEFAULT_CDP_PROFILE_DIR,
    DEFAULT_CONFIG,
    DEFAULT_PROFILE_DIR,
    DEFAULT_URL,
    apply_openai_language,
    bool_from_config,
    config_get,
    filename_prefix_from_config,
    load_config,
    normalize_language,
    normalize_text_format,
    output_dir_from_config,
    start_cdp_browser,
)
from .news import is_content_overview_url, read_failed_urls

# 命令行入口


def configure_console_output() -> None:
    """避免 Windows 非 UTF-8 控制台因文章标题字符而中断批处理。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            try:
                reconfigure(errors="replace")
            except (LookupError, OSError):
                pass


def resolve_save_html(config: dict, cli_value: bool | None) -> bool:
    """默认仅保存正文文件，并允许 CLI 显式覆盖配置。"""
    if cli_value is not None:
        return cli_value
    return bool_from_config(config, "output.save_html", False)


def parse_args() -> argparse.Namespace:
    """定义命令行接口；YAML 可覆盖的大部分选项都保留 CLI 临时覆盖入口。"""
    parser = argparse.ArgumentParser(
        description="Archive browser-rendered OpenAI News and Claude Blog articles."
    )
    parser.add_argument("url", nargs="?", default=DEFAULT_URL)
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG,
        help=f"YAML config path. Default: {DEFAULT_CONFIG}",
    )
    parser.add_argument(
        "--start-cdp-browser",
        action="store_true",
        help="Start Chrome/Edge with a remote debugging port, then exit.",
    )
    parser.add_argument(
        "--browser",
        choices=("chrome", "edge"),
        default=None,
        help="Browser to start for --start-cdp-browser. Defaults to first config preference.",
    )
    parser.add_argument(
        "--mode",
        choices=("cdp", "persistent", "launch"),
        default="persistent",
        help=(
            "cdp reads an already-open debug browser; persistent opens a reusable "
            "visible browser profile; launch uses a clean headless browser."
        ),
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Output directory. Defaults to config output.dir.",
    )
    parser.add_argument(
        "--language",
        default=None,
        help="OpenAI language/locale, for example en or zh-Hans-CN. Defaults to config language.",
    )
    parser.add_argument(
        "--html",
        dest="save_html",
        action=argparse.BooleanOptionalAction,
        default=None,
        help=(
            "Also save rendered HTML files. Disabled by default; --no-html explicitly "
            "keeps Markdown/TXT only."
        ),
    )
    parser.add_argument(
        "--text-format",
        choices=("md", "txt"),
        default=None,
        help="Readable article output format. Defaults to output.text_format in config.",
    )
    parser.add_argument(
        "--raw-text",
        action="store_true",
        help="Save the entire page body text instead of extracting readable article text.",
    )
    parser.add_argument(
        "--clean-existing",
        action="store_true",
        help="Regenerate MD/TXT files from saved HTML files in the output directory, then exit.",
    )
    parser.add_argument(
        "--clean-existing-pattern",
        "--existing-pattern",
        dest="existing_pattern",
        default=None,
        help="Only process saved HTML matching this glob, for example 'claude_*.html'.",
    )
    parser.add_argument(
        "--rename-existing",
        action="store_true",
        help="Rename saved HTML/MD/TXT files so their publication date appears first; HTML is optional.",
    )
    parser.add_argument(
        "--min-text-chars",
        type=int,
        default=None,
        help="Warn when saved body text is shorter than this.",
    )
    parser.add_argument(
        "--timeout-ms",
        type=int,
        default=None,
        help="Navigation timeout in milliseconds.",
    )
    parser.add_argument(
        "--post-load-wait-ms",
        type=int,
        default=None,
        help="Extra wait after DOM load so client-rendered content can appear.",
    )
    parser.add_argument(
        "--user-data-dir",
        type=Path,
        default=None,
        help="Profile directory for persistent mode.",
    )
    parser.add_argument(
        "--cdp-url",
        default=None,
        help="Chrome/Edge DevTools endpoint for cdp mode. Overrides config browser preference.",
    )
    parser.add_argument(
        "--cdp-port",
        type=int,
        default=None,
        help="Port used by --start-cdp-browser. Defaults to config cdp.<browser>.port.",
    )
    parser.add_argument(
        "--cdp-user-data-dir",
        type=Path,
        default=None,
        help="Profile directory used by --start-cdp-browser. Defaults to config cdp.<browser>.user_data_dir.",
    )
    parser.add_argument(
        "--navigate",
        action="store_true",
        help="In cdp mode, navigate the selected page to the URL before saving.",
    )
    parser.add_argument(
        "--pause",
        action="store_true",
        help="In persistent/cdp mode, always wait for Enter before saving the final page.",
    )
    parser.add_argument(
        "--auto-pass",
        action=argparse.BooleanOptionalAction,
        default=None,
        help=(
            "Continue when a page is heuristically detected as empty or blocked instead of "
            "waiting for Enter or exiting."
        ),
    )
    parser.add_argument(
        "--batch-news",
        "--batch-blog",
        dest="batch_content",
        action="store_true",
        help="Extract article URLs from a supported overview page and save each article.",
    )
    parser.add_argument(
        "--single",
        action="store_true",
        help="Force saving only the input URL, even if it looks like an OpenAI news overview.",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=None,
        help="Maximum number of discovered article pages to save.",
    )
    parser.add_argument(
        "--load-more-clicks",
        type=int,
        default=None,
        help="Maximum number of load-more attempts before extracting article URLs.",
    )
    parser.add_argument(
        "--no-load-more",
        action="store_true",
        help="Do not click or scroll for more article URLs on the news overview.",
    )
    parser.add_argument(
        "--retry-attempts",
        type=int,
        default=None,
        help="Maximum attempts per article before recording it as failed.",
    )
    parser.add_argument(
        "--retry-wait-ms",
        type=int,
        default=None,
        help="Wait between per-article retry attempts.",
    )
    parser.add_argument(
        "--failed-urls-file",
        default=None,
        help="File name inside the output directory for failed article URLs.",
    )
    parser.add_argument(
        "--retry-failed",
        action="store_true",
        help="Retry URLs from the failed URLs file instead of discovering news articles.",
    )
    parser.add_argument(
        "--failed-input",
        type=Path,
        default=None,
        help="Failed URLs input file. Defaults to output/<failed_urls_file>.",
    )
    parser.add_argument(
        "--remaining-failed-file",
        default="failed_urls_remaining.txt",
        help="File name inside the output directory for URLs that still fail during --retry-failed.",
    )
    parser.add_argument(
        "--incremental",
        action="store_true",
        help="Only save news URLs that are not already listed in the saved URLs manifest.",
    )
    parser.add_argument(
        "--saved-urls-file",
        default=None,
        help="File name inside the output directory for the saved URLs manifest.",
    )
    parser.add_argument(
        "--incremental-stop-after-saved",
        type=int,
        default=None,
        help=(
            "Stop loading older overview pages after this many consecutive saved URLs. "
            "Use 0 for a full incremental scan."
        ),
    )
    return parser.parse_args()


def main() -> None:
    """解析配置并分发到启动浏览器、离线清洗、批量或单页流程。"""
    configure_console_output()
    args = parse_args()
    config = load_config(args.config)
    browser_preference = config_get(config, "browser_preference", ["chrome"])
    if isinstance(browser_preference, str):
        browser_preference = [browser_preference]
    browser_preference = [str(name).lower() for name in browser_preference]

    output_dir = args.output or output_dir_from_config(config)
    save_html = resolve_save_html(config, args.save_html)
    clean_text = bool_from_config(config, "output.clean_text", True)
    if args.raw_text:
        clean_text = False
    text_format = normalize_text_format(
        args.text_format or config_get(config, "output.text_format", "md")
    )
    language = normalize_language(args.language or config_get(config, "language", "en"))
    url = apply_openai_language(args.url, language)
    filename_prefix = filename_prefix_from_config(config, url)
    timeout_ms = args.timeout_ms or int(config_get(config, "timeout_ms", 60_000))
    post_load_wait_ms = args.post_load_wait_ms
    if post_load_wait_ms is None:
        post_load_wait_ms = int(config_get(config, "post_load_wait_ms", 2_000))
    min_text_chars = args.min_text_chars
    if min_text_chars is None:
        min_text_chars = int(config_get(config, "min_text_chars", 500))
    auto_pass = args.auto_pass
    if auto_pass is None:
        auto_pass = bool_from_config(config, "auto_pass", False)
    user_data_dir = args.user_data_dir or Path(
        config_get(config, "persistent.user_data_dir", DEFAULT_PROFILE_DIR)
    )

    # 一次性维护命令优先返回，不建立无关的 CDP 连接。
    if args.rename_existing:
        renamed = rename_existing_files_with_dates(output_dir, config, args.existing_pattern)
        print(f"Renamed {len(renamed)} archived articles under: {output_dir.resolve()}")
        for old_path, new_path in renamed:
            print(f"- {old_path.name} -> {new_path.name}")
        return

    if args.clean_existing:
        cleaned = clean_existing_html_files(
            output_dir,
            clean_text,
            text_format,
            args.existing_pattern,
        )
        mode_name = "readable article" if clean_text else "raw body"
        print(
            f"Regenerated {len(cleaned)} {text_format.upper()} files as {mode_name} under: "
            f"{output_dir.resolve()}"
        )
        return

    if args.start_cdp_browser:
        browser_name = args.browser or browser_preference[0]
        cdp_port = args.cdp_port or int(config_get(config, f"cdp.{browser_name}.port", 9222))
        cdp_profile = args.cdp_user_data_dir or Path(
            config_get(config, f"cdp.{browser_name}.user_data_dir", DEFAULT_CDP_PROFILE_DIR)
        )
        start_cdp_browser(url, browser_name, cdp_port, cdp_profile)
        return

    auto_batch = bool(
        config_get(
            config,
            "batch.auto_for_overview",
            config_get(config, "batch.auto_for_news_overview", True),
        )
    )
    should_batch_news = args.batch_content or (
        auto_batch and not args.single and is_content_overview_url(url)
    )
    max_pages = args.max_pages
    if max_pages is None:
        configured_max_pages = config_get(config, "batch.max_pages")
        max_pages = int(configured_max_pages) if configured_max_pages else None
    load_more_enabled = bool(config_get(config, "batch.load_more.enabled", True))
    if args.no_load_more:
        load_more_enabled = False
    load_more_clicks = args.load_more_clicks
    if load_more_clicks is None:
        configured_load_more_clicks = config_get(config, "batch.load_more.max_clicks")
        load_more_clicks = int(configured_load_more_clicks) if configured_load_more_clicks else None
    load_more_wait_ms = int(config_get(config, "batch.load_more.wait_ms", 1_500))
    retry_attempts = args.retry_attempts
    if retry_attempts is None:
        retry_attempts = int(config_get(config, "batch.retry.max_attempts", 3))
    retry_attempts = max(1, retry_attempts)
    retry_wait_ms = args.retry_wait_ms
    if retry_wait_ms is None:
        retry_wait_ms = int(config_get(config, "batch.retry.wait_ms", 3_000))
    failed_urls_file = args.failed_urls_file or str(
        config_get(config, "batch.retry.failed_urls_file", "failed_urls.txt")
    )
    saved_urls_file = args.saved_urls_file or str(
        config_get(config, "batch.saved_urls_file", "saved_urls.yaml")
    )
    saved_urls_path = output_dir / saved_urls_file
    incremental_stop_after_saved = args.incremental_stop_after_saved
    if incremental_stop_after_saved is None:
        incremental_stop_after_saved = int(
            config_get(config, "batch.incremental.stop_after_saved", 3)
        )
    incremental_stop_after_saved = max(0, incremental_stop_after_saved)

    # 失败清单与新闻总览是两条互斥批量入口。
    if args.retry_failed:
        if args.mode != "cdp":
            raise RuntimeError("--retry-failed currently requires --mode cdp.")
        failed_input = args.failed_input or (output_dir / failed_urls_file)
        failed_urls = read_failed_urls(failed_input)
        print(f"Loaded {len(failed_urls)} failed URLs from: {failed_input.resolve()}")
        saved = save_failed_urls_with_cdp_candidates(
            failed_urls,
            output_dir,
            filename_prefix,
            save_html,
            clean_text,
            text_format,
            timeout_ms,
            post_load_wait_ms,
            build_cdp_candidates(config, browser_preference, args.cdp_url),
            args.pause,
            min_text_chars,
            retry_attempts,
            retry_wait_ms,
            args.remaining_failed_file,
            saved_urls_path,
            auto_pass,
        )
        print(
            f"Retried {len(failed_urls)} failed URLs; saved {len(saved)} pages to: {output_dir.resolve()}"
        )
        for article_url, text_len, html_path, text_path in saved:
            saved_path = html_path or text_path
            print(f"- {saved_path.resolve()} ({text_len} chars) <- {article_url}")
        return

    if should_batch_news:
        if args.mode != "cdp":
            raise RuntimeError("Batch article saving currently requires --mode cdp.")
        saved = save_news_batch_with_cdp_candidates(
            url,
            output_dir,
            filename_prefix,
            save_html,
            clean_text,
            text_format,
            language,
            timeout_ms,
            post_load_wait_ms,
            build_cdp_candidates(config, browser_preference, args.cdp_url),
            args.pause,
            min_text_chars,
            max_pages,
            load_more_enabled,
            load_more_clicks,
            load_more_wait_ms,
            retry_attempts,
            retry_wait_ms,
            failed_urls_file,
            args.incremental,
            saved_urls_path,
            incremental_stop_after_saved,
            auto_pass,
        )
        print(f"Saved {len(saved)} article pages to: {output_dir.resolve()}")
        for article_url, text_len, html_path, text_path in saved:
            saved_path = html_path or text_path
            print(f"- {saved_path.resolve()} ({text_len} chars) <- {article_url}")
        return

    if args.mode == "cdp":
        text_len, text, html_path, text_path = save_with_cdp_candidates(
            url,
            output_dir,
            filename_prefix,
            save_html,
            clean_text,
            text_format,
            timeout_ms,
            post_load_wait_ms,
            build_cdp_candidates(config, browser_preference, args.cdp_url),
            args.navigate,
            args.pause,
            min_text_chars,
            auto_pass,
        )
    elif args.mode == "persistent":
        text_len, text, html_path, text_path = save_with_persistent(
            url,
            output_dir,
            filename_prefix,
            save_html,
            clean_text,
            text_format,
            timeout_ms,
            post_load_wait_ms,
            user_data_dir,
            args.pause,
            auto_pass,
        )
    else:
        text_len, text, html_path, text_path = save_with_launch(
            url,
            output_dir,
            filename_prefix,
            save_html,
            clean_text,
            text_format,
            timeout_ms,
            post_load_wait_ms,
        )

    if html_path:
        print(f"Saved rendered HTML to: {html_path.resolve()}")
    text_kind = (
        f"readable {text_format.upper()}" if clean_text else f"raw body {text_format.upper()}"
    )
    print(f"Saved {text_kind} to: {text_path.resolve()}")
    print(f"Text length: {text_len}")

    if looks_blocked(text, min_text_chars):
        print(
            "Warning: saved content still looks empty or blocked. "
            "Use --mode cdp against a browser tab that has already passed verification, "
            "or rerun --mode persistent and complete verification in the opened browser.",
            file=sys.stderr,
        )
        if auto_pass:
            print(
                "Auto-pass enabled: keeping the saved result despite the warning.",
                file=sys.stderr,
            )
        else:
            raise SystemExit(2)


if __name__ == "__main__":
    main()
