"""文章 URL 发现、动态加载以及失败/增量清单管理。"""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

import yaml
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from .core import OPENAI_LOCALE_RE, apply_openai_language

# 失败清单与增量状态


def record_failed_url(output_dir: Path, failed_urls_file: str, url: str, reason: str) -> None:
    """将最终失败的 URL 和单行错误原因追加到失败清单。"""
    failed_path = output_dir / failed_urls_file
    failed_path.parent.mkdir(parents=True, exist_ok=True)
    with failed_path.open("a", encoding="utf-8") as file:
        file.write(f"{url}\t{reason.replace(chr(9), ' ').replace(chr(10), ' ')}\n")


def read_failed_urls(path: Path) -> list[str]:
    """读取失败清单，兼容 BOM、注释行和制表符后的错误信息。"""
    if not path.exists():
        raise FileNotFoundError(f"Failed URLs file not found: {path}")

    urls = []
    seen = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip().lstrip("\ufeff")
        if not line or line.startswith("#"):
            continue
        url = line.split("\t", 1)[0].strip().lstrip("\ufeff")
        if url and url not in seen:
            seen.add(url)
            urls.append(url)
    return urls


def read_saved_urls(path: Path) -> set[str]:
    """读取增量保存清单，并兼容早期的纯列表格式。"""
    if not path.exists():
        return set()

    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if isinstance(data, list):
        return {str(item) for item in data if item}
    if isinstance(data, dict):
        urls = data.get("urls", [])
        return {str(item) for item in urls if item}
    return set()


def append_saved_urls(path: Path, urls: list[str]) -> None:
    """合并并排序已保存 URL，保证清单稳定且可重复执行。"""
    existing = read_saved_urls(path)
    for url in urls:
        existing.add(url)

    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"urls": sorted(existing)}
    path.write_text(yaml.safe_dump(payload, allow_unicode=True, sort_keys=False), encoding="utf-8")


class CanonicalLinkParser(HTMLParser):
    """从已保存 HTML 的 head 中读取 canonical URL。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.canonical_url: str | None = None
        self.head_closed = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "link" or self.canonical_url:
            return
        attributes = {name.lower(): value or "" for name, value in attrs}
        rel_values = {value.casefold() for value in attributes.get("rel", "").split()}
        if "canonical" in rel_values and attributes.get("href"):
            self.canonical_url = attributes["href"]

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "head":
            self.head_closed = True


def canonical_url_from_saved_html(path: Path, max_bytes: int = 2_000_000) -> str | None:
    """仅读取 HTML 头部，避免为增量清单解析整个大型页面。"""
    parser = CanonicalLinkParser()
    bytes_read = 0
    with path.open("r", encoding="utf-8-sig", errors="replace") as file:
        while bytes_read < max_bytes and not parser.canonical_url and not parser.head_closed:
            chunk = file.read(min(65_536, max_bytes - bytes_read))
            if not chunk:
                break
            bytes_read += len(chunk.encode("utf-8", errors="ignore"))
            parser.feed(chunk)
    return parser.canonical_url


def read_archived_article_urls(
    output_dir: Path,
    overview_url: str,
    language: str | None,
) -> set[str]:
    """从已有 HTML 恢复成功保存过的文章 URL，用于首次增量运行。"""
    archived_urls = set()
    for html_path in output_dir.rglob("*.html"):
        canonical_url = canonical_url_from_saved_html(html_path)
        if not canonical_url:
            continue
        normalized = normalize_article_urls([canonical_url], overview_url, language)
        archived_urls.update(normalized)
    return archived_urls


# 文章总览发现与动态加载


def content_site_for_url(url: str) -> str | None:
    """识别支持批量归档的文章总览站点。"""
    parsed = urlparse(url)
    hostname = (parsed.hostname or "").lower()
    parts = [part for part in parsed.path.rstrip("/").split("/") if part]

    if hostname == "openai.com" or hostname.endswith(".openai.com"):
        if parts and OPENAI_LOCALE_RE.match(parts[0]):
            parts = parts[1:]
        if parts == ["news"]:
            return "openai"

    if hostname == "claude.com" or hostname.endswith(".claude.com"):
        if parts == ["blog"]:
            return "claude"

    return None


def is_content_overview_url(url: str) -> bool:
    """判断 URL 是否为支持的文章总览页。"""
    return content_site_for_url(url) is not None


def is_news_overview_url(url: str) -> bool:
    """兼容旧接口；判断 URL 是否为任一支持的文章总览页。"""
    return is_content_overview_url(url)


def normalize_article_urls(
    hrefs: list[str],
    overview_url: str,
    language: str | None,
) -> list[str]:
    """按总览站点规则规范、过滤并去重文章 URL。"""
    site = content_site_for_url(overview_url)
    if site is None:
        return []

    seen = set()
    article_urls = []
    for href in hrefs:
        parsed = urlparse(href)
        hostname = (parsed.hostname or "").lower()
        path_parts = [part for part in parsed.path.rstrip("/").split("/") if part]

        if site == "openai":
            if not (hostname == "openai.com" or hostname.endswith(".openai.com")):
                continue
            clean_url = parsed._replace(query="", fragment="").geturl()
            clean_url = apply_openai_language(clean_url, language)
            is_article = "index" in path_parts and path_parts.index("index") < len(path_parts) - 1
        else:
            if not (hostname == "claude.com" or hostname.endswith(".claude.com")):
                continue
            clean_url = parsed._replace(query="", fragment="").geturl()
            is_article = len(path_parts) == 2 and path_parts[0] == "blog"

        if not is_article or clean_url in seen:
            continue

        seen.add(clean_url)
        article_urls.append(clean_url)

    return article_urls


def extract_article_urls(
    page: Page,
    overview_url: str,
    language: str | None,
) -> list[str]:
    """从当前总览 DOM 中提取支持站点的文章 URL。"""
    urls = page.evaluate(
        """
        () => {
          const root = document.querySelector('main') || document;
          return Array.from(root.querySelectorAll('a[href]'))
          .map((a) => new URL(a.getAttribute('href'), location.href).href)
        }
        """
    )
    return normalize_article_urls(urls, overview_url, language)


def extract_openai_news_urls(page: Page, language: str | None) -> list[str]:
    """兼容旧接口；提取 OpenAI 新闻文章 URL。"""
    return extract_article_urls(page, page.url, language)


def load_more_control_options(overview_url: str) -> tuple[str, tuple[str, ...]]:
    """按站点返回加载控件选择器和精确文本，避免跨站误点。"""
    site = content_site_for_url(overview_url)
    common_labels = (
        "load more",
        "show more",
        "view more",
        "加载更多",
        "查看更多",
        "載入更多",
        "顯示更多",
    )
    if site == "openai":
        return "button, [role='button']", common_labels
    if site == "claude":
        return (
            "a.w-pagination-next, a[aria-label='Next Page'], button, [role='button']",
            common_labels,
        )
    return "button, [role='button']", common_labels


def click_load_more_once(page: Page, overview_url: str) -> bool:
    """点击一次当前站点可见的加载控件；找不到时返回 False。"""
    selector, labels = load_more_control_options(overview_url)
    clicked = page.evaluate(
        """
        (options) => {
          const root = document.querySelector('main') || document;
          const candidates = Array.from(root.querySelectorAll(options.selector));
          const target = candidates.find((el) => {
            const text = (el.innerText || el.textContent || '')
              .trim()
              .replace(/\\s+/g, ' ')
              .toLowerCase();
            if (!text) return false;
            const rect = el.getBoundingClientRect();
            const visible = rect.width > 0 && rect.height > 0;
            const disabled = el.disabled || el.getAttribute('aria-disabled') === 'true';
            return visible && !disabled && options.labels.includes(text);
          });
          if (!target) return false;
          target.scrollIntoView({ block: 'center' });
          target.click();
          return true;
        }
        """,
        {"selector": selector, "labels": labels},
    )
    return bool(clicked)


def wait_for_article_url_update(
    page: Page,
    overview_url: str,
    language: str | None,
    known_urls: list[str],
    wait_ms: int,
) -> list[str]:
    """轮询等待异步加载完成，而不是用固定短延时过早判定无新增。"""
    known = set(known_urls)
    timeout_ms = max(10_000, wait_ms * 4)
    poll_ms = min(500, max(100, wait_ms // 3))
    elapsed_ms = 0
    urls = known_urls

    while elapsed_ms < timeout_ms:
        page.wait_for_timeout(min(poll_ms, timeout_ms - elapsed_ms))
        elapsed_ms += poll_ms
        try:
            urls = extract_article_urls(page, overview_url, language)
        except PlaywrightError:
            # Claude 的 View More 在脚本未接管时可能退化为正常翻页。
            # 导航期间旧执行上下文会销毁，等待新 DOM 后继续收集即可。
            try:
                page.wait_for_load_state(
                    "domcontentloaded",
                    timeout=max(1_000, timeout_ms - elapsed_ms),
                )
            except PlaywrightError:
                pass
            continue
        if any(url not in known for url in urls):
            break

    return urls


def incremental_discovery_stop_reason(
    urls: list[str],
    saved_urls: set[str] | None,
    stop_after_saved: int,
    max_new_urls: int | None,
) -> str | None:
    """判断增量发现是否已越过最新文章与历史归档的分界线。"""
    if saved_urls is None:
        return None

    new_count = sum(url not in saved_urls for url in urls)
    if max_new_urls and new_count >= max_new_urls:
        return f"found {new_count} new URLs, enough for --max-pages {max_new_urls}"

    if not saved_urls or stop_after_saved <= 0:
        return None

    trailing_saved = 0
    for url in reversed(urls):
        if url not in saved_urls:
            break
        trailing_saved += 1
    if trailing_saved >= stop_after_saved:
        return f"reached {trailing_saved} consecutive already-saved URLs"
    return None


def expand_news_overview(
    page: Page,
    overview_url: str,
    language: str | None,
    max_clicks: int | None,
    wait_ms: int,
    saved_urls: set[str] | None = None,
    stop_after_saved: int = 0,
    max_new_urls: int | None = None,
) -> list[str]:
    """持续加载文章列表，兼容追加加载和翻页式 View More。"""
    urls = extract_article_urls(page, overview_url, language)
    all_urls = list(urls)
    seen = set(urls)
    stagnant_rounds = 0
    click_count = 0

    stop_reason = incremental_discovery_stop_reason(
        all_urls, saved_urls, stop_after_saved, max_new_urls
    )
    if stop_reason:
        print(f"Incremental discovery stopped early: {stop_reason}.")
        return all_urls

    while max_clicks is None or click_count < max_clicks:
        current_count = len(urls)
        print(f"Overview currently exposes {current_count} article URLs.")

        clicked = click_load_more_once(page, overview_url)
        if clicked:
            click_count += 1
            urls = wait_for_article_url_update(page, overview_url, language, urls, wait_ms)
        else:
            page.evaluate("() => window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(wait_ms)
            urls = extract_article_urls(page, overview_url, language)
        new_count = len(urls)
        added_urls = [url for url in urls if url not in seen]

        if added_urls:
            all_urls.extend(added_urls)
            seen.update(added_urls)
            stagnant_rounds = 0
        else:
            stagnant_rounds += 1

        if stagnant_rounds >= 2:
            break

        stop_reason = incremental_discovery_stop_reason(
            all_urls, saved_urls, stop_after_saved, max_new_urls
        )
        if stop_reason:
            print(f"Incremental discovery stopped early: {stop_reason}.")
            break

        if clicked:
            limit_text = str(max_clicks) if max_clicks is not None else "until exhausted"
            print(
                f"Clicked load more ({click_count}/{limit_text}); "
                f"found {new_count} visible and {len(all_urls)} total URLs."
            )

    return all_urls
