"""从 OpenAI 新闻页发现 locale 与本地化 URL 的对应关系。"""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Any, TypeAlias
from urllib.parse import urlparse

import yaml
from playwright.sync_api import Page, sync_playwright

from .browser import build_cdp_candidates
from .core import apply_openai_language, config_get, load_config

DEFAULT_URL = "https://openai.com/news/"
DEFAULT_CONFIG = Path("config.yaml")
DEFAULT_OUTPUT = Path("openai_languages.yaml")

LOCALE_CODE_RE = re.compile(r"^[a-z]{2}(?:-[A-Za-z]{2,4})?(?:-[A-Z]{2})?$")
LOCALE_PREFIX_RE = re.compile(r"^/[a-z]{2}(?:-[A-Za-z]{2,4})?(?:-[A-Z]{2})?/")
NEWS_LOCALE_PATH_RE = re.compile(r"/([a-z]{2}(?:-[A-Za-z]{2,4})?(?:-[A-Z]{2})?)/news/?")

KNOWN_LANGUAGES = [
    {"code": "en", "label": "English United States"},
    {"code": "zh-Hans-CN", "label": "Chinese Simplified"},
    {"code": "zh-Hant", "label": "Chinese Traditional"},
    {"code": "ja-JP", "label": "Japanese"},
    {"code": "ko-KR", "label": "Korean"},
    {"code": "fr-FR", "label": "French"},
    {"code": "de-DE", "label": "German"},
    {"code": "es-ES", "label": "Spanish"},
    {"code": "it-IT", "label": "Italian"},
    {"code": "pt-BR", "label": "Portuguese Brazil"},
]

LanguageMapping: TypeAlias = dict[str, str]


def strip_locale_path(url: str) -> str:
    """移除 URL 开头的 locale，同时保留查询参数和锚点。"""
    parsed = urlparse(url)
    path = LOCALE_PREFIX_RE.sub("/", parsed.path)
    return parsed._replace(path=path).geturl()


def code_from_url(url: str) -> str:
    """从 URL 首段读取 locale；无本地化前缀时返回英文。"""
    parsed = urlparse(url)
    parts = [part for part in parsed.path.split("/") if part]
    if parts and LOCALE_CODE_RE.match(parts[0]):
        return parts[0]
    return "en"


def discover_language_paths_from_html(page: Page, url: str) -> list[LanguageMapping]:
    """扫描页面 HTML 中的 ``/{locale}/news/`` 路径。"""
    html = page.content()
    base_url = strip_locale_path(url)
    codes = {"en"}
    codes.update(match.group(1) for match in NEWS_LOCALE_PATH_RE.finditer(html))

    return [
        {
            "code": code,
            "label": code,
            "news_url": apply_openai_language(base_url, code),
        }
        for code in sorted(codes, key=lambda value: (value != "en", value.lower()))
    ]


def discover_language_links(page: Page, url: str) -> list[LanguageMapping]:
    """优先静态扫描 locale，必要时再打开页面语言选择器。"""
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(2_000)
    html_languages = discover_language_paths_from_html(page, url)
    if len(html_languages) > 1:
        return html_languages

    # 旧版页面可能只在滚动到底部并打开语言菜单后才渲染链接。
    page.evaluate("() => window.scrollTo(0, document.body.scrollHeight)")
    page.wait_for_timeout(500)

    page.evaluate(
        """
        () => {
          const buttons = Array.from(document.querySelectorAll('button, [role="button"]'));
          const button = buttons.find((el) => {
            const label = el.getAttribute('aria-label') || '';
            const text = (el.innerText || el.textContent || '').trim();
            return /change language/i.test(label) || /language/i.test(text) || /english|united states/i.test(text);
          });
          if (button) {
            button.scrollIntoView({ block: 'center' });
            button.click();
          }
        }
        """
    )
    page.wait_for_timeout(1_000)

    rows = page.evaluate(
        """
        () => Array.from(document.querySelectorAll('a[href], button, [role="menuitem"], [role="option"]'))
          .map((el) => ({
            text: (el.innerText || el.textContent || '').trim().replace(/\\s+/g, ' '),
            href: el.href || '',
            aria: el.getAttribute('aria-label') || '',
            lang: el.getAttribute('lang') || '',
            hreflang: el.getAttribute('hreflang') || '',
            visible: (() => {
              const rect = el.getBoundingClientRect();
              return rect.width > 0 && rect.height > 0;
            })()
          }))
          .filter((row) => row.visible && (row.text || row.href || row.aria))
        """
    )

    base_url = strip_locale_path(url)
    discovered = {}
    for row in rows:
        href = row.get("href") or ""
        if "openai.com" not in href:
            continue
        if href.endswith(".xml") or "/rss" in href:
            continue
        code = row.get("hreflang") or row.get("lang") or code_from_url(href)
        if code == "en" and strip_locale_path(href) == href and "/news/" not in href:
            continue
        if "/news" not in href and strip_locale_path(href) != base_url:
            continue

        label = row.get("text") or row.get("aria") or code
        if label.lower() in {"rss", "news", "all"}:
            continue
        discovered[code] = {
            "label": label,
            "news_url": apply_openai_language(base_url, code),
        }

    if len(discovered) > 1:
        return [dict(code=code, **value) for code, value in sorted(discovered.items())]

    # 页面未暴露完整语言列表时使用保守兜底，确保脚本仍能生成可用配置。
    return [
        {
            "code": item["code"],
            "label": item["label"],
            "news_url": apply_openai_language(base_url, item["code"]),
        }
        for item in KNOWN_LANGUAGES
    ]


def extract_with_cdp(url: str, cdp_url: str) -> list[LanguageMapping]:
    """复用已有调试浏览器提取语言映射。"""
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(cdp_url)
        try:
            if not browser.contexts:
                raise RuntimeError(f"No browser contexts found at {cdp_url}")
            context = browser.contexts[0]
            page = context.pages[-1] if context.pages else context.new_page()
            return discover_language_links(page, url)
        finally:
            browser.close()


def extract_with_launch(url: str) -> list[LanguageMapping]:
    """使用临时无头浏览器提取语言映射。"""
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            return discover_language_links(page, url)
        finally:
            browser.close()


def parse_args() -> argparse.Namespace:
    """定义语言映射脚本的命令行参数。"""
    parser = argparse.ArgumentParser(description="Extract OpenAI language URL mappings.")
    parser.add_argument("url", nargs="?", default=DEFAULT_URL)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("-o", "--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--cdp-url", default=None)
    parser.add_argument("--mode", choices=("cdp", "launch"), default="cdp")
    return parser.parse_args()


def main() -> None:
    """尝试提取语言映射并写入 YAML。"""
    args = parse_args()
    config = load_config(args.config)

    languages = None
    if args.mode == "cdp":
        browser_preference = config_get(config, "browser_preference", ["chrome"])
        if isinstance(browser_preference, str):
            browser_preference = [browser_preference]
        cdp_candidates = build_cdp_candidates(config, browser_preference, args.cdp_url)
        errors = []
        for browser_name, cdp_url in cdp_candidates:
            try:
                print(f"Trying {browser_name} CDP: {cdp_url}")
                languages = extract_with_cdp(args.url, cdp_url)
                break
            except Exception as exc:
                errors.append(f"{browser_name} {cdp_url}: {exc}")
        if languages is None:
            raise RuntimeError("No CDP endpoint worked:\n" + "\n".join(errors))
    else:
        languages = extract_with_launch(args.url)

    payload: dict[str, Any] = {
        "source_url": args.url,
        "languages": languages,
    }
    args.output.write_text(
        yaml.safe_dump(payload, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    print(f"Saved {len(languages)} language mappings to: {args.output.resolve()}")


if __name__ == "__main__":
    main()
