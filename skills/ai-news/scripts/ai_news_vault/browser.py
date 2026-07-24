"""页面导航、浏览器连接与批量保存任务。"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import BrowserContext, Page, sync_playwright
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from .content import looks_blocked, save_current_page, write_outputs
from .core import BatchSaveItem, CdpCandidate, Config, PageSaveResult, config_get
from .news import (
    append_saved_urls,
    expand_news_overview,
    extract_article_urls,
    read_archived_article_urls,
    read_saved_urls,
    record_failed_url,
)

# 页面导航与浏览器保存策略


def goto_page(page: Page, url: str, timeout_ms: int, post_load_wait_ms: int = 2_000) -> bool:
    """导航并等待客户端渲染；超时可继续使用已到达的 DOM。"""
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
    except PlaywrightTimeoutError:
        print(
            f"Timed out while navigating to {url}; continuing with the current DOM.",
            file=sys.stderr,
        )
    except PlaywrightError as exc:
        print(f"Navigation failed for {url}: {exc}", file=sys.stderr)
        return False
    try:
        page.wait_for_load_state("load", timeout=min(timeout_ms, 10_000))
    except PlaywrightTimeoutError:
        pass
    except PlaywrightError:
        return False
    if post_load_wait_ms > 0:
        try:
            page.wait_for_timeout(post_load_wait_ms)
        except PlaywrightError:
            return False
    return True


def matching_page(context: BrowserContext, url: str) -> Page | None:
    """在现有浏览器标签中寻找域名和路径完全匹配的页面。"""
    target = urlparse(url)
    for page in reversed(context.pages):
        current = urlparse(page.url)
        if current.netloc == target.netloc and current.path.rstrip("/") == target.path.rstrip("/"):
            return page
    return None


def page_summary(page: Page) -> str:
    """生成供终端展示的简短标签页摘要。"""
    title = page.title()
    return f"{title or '(no title)'} | {page.url}"


def should_wait_for_manual_review(pause: bool, blocked: bool, auto_pass: bool) -> bool:
    """显式 pause 始终生效；auto-pass 只跳过自动误判触发的人工确认。"""
    return pause or (blocked and not auto_pass)


def print_auto_pass_warning(scope: str) -> None:
    """说明疑似拦截已按配置自动放行。"""
    print(
        f"Auto-pass enabled: {scope} looks empty or blocked, continuing without manual review.",
        file=sys.stderr,
    )


def save_with_launch(
    url: str,
    output_dir: Path,
    filename_prefix: str,
    save_html: bool,
    clean_text: bool,
    text_format: str,
    timeout_ms: int,
    post_load_wait_ms: int,
) -> PageSaveResult:
    """使用全新无头浏览器保存单页，适合无验证页面。"""
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        try:
            goto_page(page, url, timeout_ms, post_load_wait_ms)
            return save_current_page(
                page,
                url,
                output_dir,
                filename_prefix,
                save_html,
                clean_text,
                text_format,
            )
        finally:
            browser.close()


def save_with_persistent(
    url: str,
    output_dir: Path,
    filename_prefix: str,
    save_html: bool,
    clean_text: bool,
    text_format: str,
    timeout_ms: int,
    post_load_wait_ms: int,
    user_data_dir: Path,
    pause: bool,
    auto_pass: bool = False,
) -> PageSaveResult:
    """使用可复用的可视化浏览器配置保存单页。"""
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(user_data_dir),
            headless=False,
            viewport={"width": 1440, "height": 1000},
        )
        try:
            page = context.pages[0] if context.pages else context.new_page()
            goto_page(page, url, timeout_ms, post_load_wait_ms)
            text_len, text, html_path, text_path = save_current_page(
                page,
                url,
                output_dir,
                filename_prefix,
                save_html,
                clean_text,
                text_format,
            )

            blocked = looks_blocked(text, min_text_chars=500)
            if should_wait_for_manual_review(pause, blocked, auto_pass):
                print(
                    "The page looks empty or blocked. Complete any browser verification, "
                    "then press Enter here to save again."
                )
                input()
                text_len, text = write_outputs(
                    page, html_path, text_path, save_html, clean_text, text_format
                )
            elif blocked:
                print_auto_pass_warning("The page")

            return text_len, text, html_path, text_path
        finally:
            context.close()


def save_with_cdp(
    url: str,
    output_dir: Path,
    filename_prefix: str,
    save_html: bool,
    clean_text: bool,
    text_format: str,
    timeout_ms: int,
    post_load_wait_ms: int,
    cdp_url: str,
    navigate: bool,
    pause: bool,
    min_text_chars: int,
    auto_pass: bool = False,
) -> PageSaveResult:
    """接管已有调试浏览器，优先复用已经通过验证的标签页。"""
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(cdp_url)
        try:
            if not browser.contexts:
                raise RuntimeError(f"No browser contexts found at {cdp_url}")

            context = browser.contexts[0]
            page = matching_page(context, url)
            if page is None:
                page = context.pages[-1] if context.pages else context.new_page()
                print("No matching target tab was found. Available tabs:")
                for index, candidate in enumerate(context.pages, start=1):
                    print(f"  {index}. {page_summary(candidate)}")
                print(f"Navigating selected tab to: {url}")
                navigate = True

            if navigate:
                goto_page(page, url, timeout_ms, post_load_wait_ms)

            text_len, text, html_path, text_path = save_current_page(
                page,
                url,
                output_dir,
                filename_prefix,
                save_html,
                clean_text,
                text_format,
            )
            blocked = looks_blocked(text, min_text_chars)
            if should_wait_for_manual_review(pause, blocked, auto_pass):
                print(
                    "The selected CDP page looks empty or blocked. "
                    "Use the opened browser to finish loading/verification, then press Enter here."
                )
                input()
                text_len, text = write_outputs(
                    page, html_path, text_path, save_html, clean_text, text_format
                )
            elif blocked:
                print_auto_pass_warning("The selected CDP page")

            return text_len, text, html_path, text_path
        finally:
            browser.close()


def save_with_cdp_candidates(
    url: str,
    output_dir: Path,
    filename_prefix: str,
    save_html: bool,
    clean_text: bool,
    text_format: str,
    timeout_ms: int,
    post_load_wait_ms: int,
    cdp_candidates: list[CdpCandidate],
    navigate: bool,
    pause: bool,
    min_text_chars: int,
    auto_pass: bool = False,
) -> PageSaveResult:
    """按配置顺序尝试多个 CDP 端点，首个成功结果立即返回。"""
    errors = []
    for browser_name, cdp_url in cdp_candidates:
        try:
            print(f"Trying {browser_name} CDP: {cdp_url}")
            return save_with_cdp(
                url,
                output_dir,
                filename_prefix,
                save_html,
                clean_text,
                text_format,
                timeout_ms,
                post_load_wait_ms,
                cdp_url,
                navigate,
                pause,
                min_text_chars,
                auto_pass,
            )
        except Exception as exc:
            errors.append(f"{browser_name} {cdp_url}: {exc}")
            print(f"Could not use {browser_name} CDP at {cdp_url}: {exc}", file=sys.stderr)

    joined_errors = "\n".join(f"  - {error}" for error in errors)
    raise RuntimeError(f"No configured CDP endpoint worked:\n{joined_errors}")


def save_news_batch_with_cdp(
    overview_url: str,
    output_dir: Path,
    filename_prefix: str,
    save_html: bool,
    clean_text: bool,
    text_format: str,
    language: str,
    timeout_ms: int,
    post_load_wait_ms: int,
    cdp_url: str,
    pause: bool,
    min_text_chars: int,
    max_pages: int | None,
    load_more_enabled: bool,
    load_more_clicks: int | None,
    load_more_wait_ms: int,
    retry_attempts: int,
    retry_wait_ms: int,
    failed_urls_file: str,
    incremental: bool,
    saved_urls_path: Path,
    incremental_stop_after_saved: int,
    auto_pass: bool = False,
) -> list[BatchSaveItem]:
    """在一个 CDP 会话中发现文章 URL，并逐篇保存。"""
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(cdp_url)
        saved = []
        try:
            if not browser.contexts:
                raise RuntimeError(f"No browser contexts found at {cdp_url}")

            context = browser.contexts[0]
            page = matching_page(context, overview_url)
            if page is None:
                page = context.pages[-1] if context.pages else context.new_page()
                print(f"Navigating selected tab to overview: {overview_url}")
                goto_page(page, overview_url, timeout_ms, post_load_wait_ms)

            overview_text = page.evaluate(
                "() => document.body ? (document.body.innerText || document.body.textContent || '') : ''"
            )
            overview_blocked = looks_blocked(overview_text, min_text_chars)
            if should_wait_for_manual_review(pause, overview_blocked, auto_pass):
                print(
                    "The overview page looks empty or blocked. "
                    "Use the opened browser to finish loading/verification, then press Enter here."
                )
                input()
            elif overview_blocked:
                print_auto_pass_warning("The overview page")

            saved_urls = set()
            if incremental:
                saved_urls = read_saved_urls(saved_urls_path)
                if not saved_urls:
                    saved_urls = read_archived_article_urls(output_dir, overview_url, language)
                    if saved_urls:
                        append_saved_urls(saved_urls_path, list(saved_urls))
                        print(
                            f"Bootstrapped incremental manifest with {len(saved_urls)} URLs "
                            f"from existing HTML archives."
                        )

            if load_more_enabled and (load_more_clicks is None or load_more_clicks > 0):
                article_urls = expand_news_overview(
                    page,
                    overview_url,
                    language,
                    load_more_clicks,
                    load_more_wait_ms,
                    saved_urls if incremental else None,
                    incremental_stop_after_saved,
                    max_pages if incremental else None,
                )
            else:
                article_urls = extract_article_urls(page, overview_url, language)
            discovered_count = len(article_urls)
            if incremental:
                before_filter = len(article_urls)
                article_urls = [item for item in article_urls if item not in saved_urls]
                print(
                    f"Incremental mode: {len(article_urls)} new URLs "
                    f"out of {before_filter} discovered; {len(saved_urls)} already saved."
                )
            if max_pages:
                article_urls = article_urls[:max_pages]

            if not article_urls:
                if incremental:
                    print("Incremental mode: no new article URLs were found.")
                    return []
                raise RuntimeError(
                    f"No supported article URLs were found on the overview page: {overview_url}. "
                    "Make sure the page is loaded and visible in the CDP browser."
                )

            print(f"Discovered {discovered_count} article URLs.")
            if max_pages:
                print(f"Saving first {len(article_urls)} article URLs because --max-pages is set.")
            saved = save_urls_with_page(
                page,
                article_urls,
                output_dir,
                filename_prefix,
                save_html,
                clean_text,
                text_format,
                timeout_ms,
                post_load_wait_ms,
                pause,
                min_text_chars,
                retry_attempts,
                retry_wait_ms,
                failed_urls_file,
                auto_pass,
            )
            append_saved_urls(saved_urls_path, [item[0] for item in saved])

            return saved
        finally:
            browser.close()


def save_urls_with_page(
    page: Page,
    urls: list[str],
    output_dir: Path,
    filename_prefix: str,
    save_html: bool,
    clean_text: bool,
    text_format: str,
    timeout_ms: int,
    post_load_wait_ms: int,
    pause: bool,
    min_text_chars: int,
    retry_attempts: int,
    retry_wait_ms: int,
    failed_urls_file: str,
    auto_pass: bool = False,
) -> list[BatchSaveItem]:
    """复用同一标签页顺序保存 URL，并对单篇失败执行有限重试。"""
    saved = []
    used_names: set[str] = set()
    for index, article_url in enumerate(urls, start=1):
        print(f"[{index}/{len(urls)}] Saving {article_url}")
        last_error = ""
        for attempt in range(1, retry_attempts + 1):
            if attempt > 1:
                print(f"Retrying {article_url} ({attempt}/{retry_attempts})...")
                time.sleep(retry_wait_ms / 1000)

            if not goto_page(page, article_url, timeout_ms, post_load_wait_ms):
                last_error = "navigation failed"
                continue

            try:
                text_len, text, html_path, text_path = save_current_page(
                    page,
                    article_url,
                    output_dir,
                    filename_prefix,
                    save_html,
                    clean_text,
                    text_format,
                    used_names,
                )
            except PlaywrightError as exc:
                last_error = f"save failed: {exc}"
                continue
            break
        else:
            print(f"Failed after {retry_attempts} attempts: {article_url}", file=sys.stderr)
            record_failed_url(output_dir, failed_urls_file, article_url, last_error or "unknown")
            continue

        if looks_blocked(text, min_text_chars):
            if auto_pass:
                print_auto_pass_warning("This article")
            else:
                print(
                    "This article looks empty or blocked. "
                    "Use the opened browser to finish loading/verification, then press Enter here."
                )
                input()
                text_len, text = write_outputs(
                    page, html_path, text_path, save_html, clean_text, text_format
                )

        saved.append((article_url, text_len, html_path, text_path))

    return saved


def save_news_batch_with_cdp_candidates(
    overview_url: str,
    output_dir: Path,
    filename_prefix: str,
    save_html: bool,
    clean_text: bool,
    text_format: str,
    language: str,
    timeout_ms: int,
    post_load_wait_ms: int,
    cdp_candidates: list[CdpCandidate],
    pause: bool,
    min_text_chars: int,
    max_pages: int | None,
    load_more_enabled: bool,
    load_more_clicks: int | None,
    load_more_wait_ms: int,
    retry_attempts: int,
    retry_wait_ms: int,
    failed_urls_file: str,
    incremental: bool,
    saved_urls_path: Path | None = None,
    incremental_stop_after_saved: int = 3,
    auto_pass: bool = False,
) -> list[BatchSaveItem]:
    """按优先级尝试浏览器端点，执行文章批量保存。"""
    errors = []
    for browser_name, cdp_url in cdp_candidates:
        try:
            print(f"Trying {browser_name} CDP for batch: {cdp_url}")
            return save_news_batch_with_cdp(
                overview_url,
                output_dir,
                filename_prefix,
                save_html,
                clean_text,
                text_format,
                language,
                timeout_ms,
                post_load_wait_ms,
                cdp_url,
                pause,
                min_text_chars,
                max_pages,
                load_more_enabled,
                load_more_clicks,
                load_more_wait_ms,
                retry_attempts,
                retry_wait_ms,
                failed_urls_file,
                incremental,
                saved_urls_path,
                incremental_stop_after_saved,
                auto_pass,
            )
        except Exception as exc:
            errors.append(f"{browser_name} {cdp_url}: {exc}")
            print(f"Could not batch with {browser_name} CDP at {cdp_url}: {exc}", file=sys.stderr)

    joined_errors = "\n".join(f"  - {error}" for error in errors)
    raise RuntimeError(f"No configured CDP endpoint worked for batch:\n{joined_errors}")


def save_failed_urls_with_cdp(
    urls: list[str],
    output_dir: Path,
    filename_prefix: str,
    save_html: bool,
    clean_text: bool,
    text_format: str,
    timeout_ms: int,
    post_load_wait_ms: int,
    cdp_url: str,
    pause: bool,
    min_text_chars: int,
    retry_attempts: int,
    retry_wait_ms: int,
    failed_urls_file: str,
    saved_urls_path: Path | None = None,
    auto_pass: bool = False,
) -> list[BatchSaveItem]:
    """使用单个 CDP 会话重新处理失败 URL 清单。"""
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(cdp_url)
        try:
            if not browser.contexts:
                raise RuntimeError(f"No browser contexts found at {cdp_url}")

            context = browser.contexts[0]
            page = context.pages[-1] if context.pages else context.new_page()
            saved = save_urls_with_page(
                page,
                urls,
                output_dir,
                filename_prefix,
                save_html,
                clean_text,
                text_format,
                timeout_ms,
                post_load_wait_ms,
                pause,
                min_text_chars,
                retry_attempts,
                retry_wait_ms,
                failed_urls_file,
                auto_pass,
            )
            if saved_urls_path:
                append_saved_urls(saved_urls_path, [item[0] for item in saved])
            return saved
        finally:
            browser.close()


def save_failed_urls_with_cdp_candidates(
    urls: list[str],
    output_dir: Path,
    filename_prefix: str,
    save_html: bool,
    clean_text: bool,
    text_format: str,
    timeout_ms: int,
    post_load_wait_ms: int,
    cdp_candidates: list[CdpCandidate],
    pause: bool,
    min_text_chars: int,
    retry_attempts: int,
    retry_wait_ms: int,
    failed_urls_file: str,
    saved_urls_path: Path | None = None,
    auto_pass: bool = False,
) -> list[BatchSaveItem]:
    """按浏览器优先级重试失败清单。"""
    errors = []
    for browser_name, cdp_url in cdp_candidates:
        try:
            print(f"Trying {browser_name} CDP for failed URLs: {cdp_url}")
            return save_failed_urls_with_cdp(
                urls,
                output_dir,
                filename_prefix,
                save_html,
                clean_text,
                text_format,
                timeout_ms,
                post_load_wait_ms,
                cdp_url,
                pause,
                min_text_chars,
                retry_attempts,
                retry_wait_ms,
                failed_urls_file,
                saved_urls_path,
                auto_pass,
            )
        except Exception as exc:
            errors.append(f"{browser_name} {cdp_url}: {exc}")
            print(
                f"Could not retry failed URLs with {browser_name} CDP at {cdp_url}: {exc}",
                file=sys.stderr,
            )

    joined_errors = "\n".join(f"  - {error}" for error in errors)
    raise RuntimeError(f"No configured CDP endpoint worked for failed URLs:\n{joined_errors}")


def build_cdp_candidates(
    config: Config,
    browser_preference: list[str],
    cdp_url: str | None,
) -> list[CdpCandidate]:
    """将命令行覆盖值或 YAML 浏览器顺序转换为 CDP 候选列表。"""
    if cdp_url:
        return [("custom", cdp_url)]

    candidates = []
    for browser_name in browser_preference:
        configured_url = config_get(config, f"cdp.{browser_name}.url")
        if configured_url:
            candidates.append((browser_name, str(configured_url)))

    if not candidates:
        candidates.append(("chrome", "http://127.0.0.1:9222"))
    return candidates
