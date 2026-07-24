"""配置、URL、文件名与 CDP 浏览器启动基础能力。"""

from __future__ import annotations

import re
import subprocess
import time
import urllib.error
import urllib.request
from datetime import date, datetime
from pathlib import Path
from typing import Any, TypeAlias
from urllib.parse import urlparse

import yaml
from playwright.sync_api import Page

# 默认值只负责脚本在无配置文件时可运行；生产行为优先读取 config.yaml。
DEFAULT_URL = "https://openai.com/index/introducing-openai-presence/"
DEFAULT_OUTPUT_DIR = Path("output")
DEFAULT_FILENAME_PREFIX = "openai"
DEFAULT_CONFIG = Path("config.yaml")
DEFAULT_PROFILE_DIR = Path(".browser-profile")
DEFAULT_CDP_PROFILE_DIR = Path(".browser-profile-cdp")

BROWSER_CANDIDATES = {
    "chrome": (
        Path("C:/Program Files/Google/Chrome/Application/chrome.exe"),
        Path("C:/Program Files (x86)/Google/Chrome/Application/chrome.exe"),
        Path.home() / "AppData/Local/Google/Chrome/Application/chrome.exe",
    ),
    "edge": (
        Path("C:/Program Files/Microsoft/Edge/Application/msedge.exe"),
        Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"),
        Path.home() / "AppData/Local/Microsoft/Edge/Application/msedge.exe",
    ),
}

VERIFY_MARKERS = (
    "verify you are human",
    "checking your browser",
    "human verification",
    "complete the captcha",
    "cf-challenge",
    "security check",
    "just a moment",
)

WINDOWS_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
OPENAI_LOCALE_RE = re.compile(r"^[a-z]{2}(?:-[A-Za-z]{2,4})?(?:-[A-Z]{2})?$")

Config: TypeAlias = dict[str, Any]
CdpCandidate: TypeAlias = tuple[str, str]
PageSaveResult: TypeAlias = tuple[int, str, Path | None, Path]
BatchSaveItem: TypeAlias = tuple[str, int, Path | None, Path]

# 配置、URL 与文件名


def load_config(config_path: Path) -> Config:
    """读取 YAML 配置；文件不存在时返回空配置以启用默认值。"""
    if not config_path.exists():
        return {}

    data = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{config_path} must contain a YAML mapping.")
    return data


def config_get(config: Config, dotted_key: str, default: Any = None) -> Any:
    """使用 ``a.b.c`` 形式的键安全读取嵌套配置。"""
    current = config
    for key in dotted_key.split("."):
        if not isinstance(current, dict) or key not in current:
            return default
        current = current[key]
    return current


def output_dir_from_config(config: Config, fallback: Path = DEFAULT_OUTPUT_DIR) -> Path:
    """解析输出目录，并兼容早期版本的 ``output.html`` 配置。"""
    configured_dir = config_get(config, "output.dir")
    if configured_dir:
        return Path(configured_dir)

    legacy_html = config_get(config, "output.html")
    if legacy_html:
        return Path(legacy_html).parent

    return fallback


def filename_prefix_from_config(config: Config, url: str | None = None) -> str:
    """按站点读取文件名前缀，并兼容原有的全局前缀配置。"""
    if url:
        hostname = (urlparse(url).hostname or "").lower()
        site = None
        if hostname == "openai.com" or hostname.endswith(".openai.com"):
            site = "openai"
        elif hostname == "claude.com" or hostname.endswith(".claude.com"):
            site = "claude"
        if site:
            site_prefix = config_get(config, f"output.filename_prefixes.{site}")
            if site_prefix:
                return str(site_prefix)
    return str(config_get(config, "output.filename_prefix", DEFAULT_FILENAME_PREFIX))


def bool_from_config(config: Config, dotted_key: str, default: bool) -> bool:
    """将 YAML 中常见的布尔值写法统一转换为 bool。"""
    value = config_get(config, dotted_key, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y", "on"}
    return bool(value)


def normalize_text_format(value: str | None) -> str:
    """规范正文格式，仅接受 Obsidian 友好的 md 或传统 txt。"""
    normalized = (value or "md").strip().lower().lstrip(".")
    if normalized == "markdown":
        normalized = "md"
    if normalized not in {"md", "txt"}:
        raise ValueError("output.text_format must be 'md' or 'txt'.")
    return normalized


def normalize_language(language: str | None) -> str:
    """规范常用语言别名，返回 OpenAI URL 使用的 locale。"""
    if not language:
        return "en"
    value = language.strip()
    aliases = {
        "english": "en",
        "en-us": "en",
        "us": "en",
        "中文": "zh-Hans-CN",
        "简体中文": "zh-Hans-CN",
        "chinese": "zh-Hans-CN",
        "zh": "zh-Hans-CN",
        "zh-cn": "zh-Hans-CN",
        "zh-hans": "zh-Hans-CN",
    }
    return aliases.get(value.lower(), value)


def apply_openai_language(url: str, language: str | None) -> str:
    """替换 OpenAI URL 的 locale 前缀，同时保留查询参数和锚点。"""
    language = normalize_language(language)
    parsed = urlparse(url)
    if not parsed.netloc.endswith("openai.com"):
        return url

    parts = [part for part in parsed.path.split("/") if part]
    if parts and OPENAI_LOCALE_RE.match(parts[0]):
        parts = parts[1:]

    if language.lower() != "en":
        parts = [language, *parts]

    path = "/" + "/".join(parts)
    if parsed.path.endswith("/") and not path.endswith("/"):
        path += "/"
    if path == "/":
        path = f"/{language}/" if language.lower() != "en" else "/"

    return parsed._replace(path=path).geturl()


def sanitize_filename(value: str, fallback: str = "page") -> str:
    """生成可在 Windows 上安全使用的文件名。"""
    value = re.sub(r"[\u2010\u2011\u2012\u2013\u2014\u2212]", "-", value)
    name = WINDOWS_INVALID_FILENAME_CHARS.sub("_", value)
    name = re.sub(r"\s+", "_", name).strip("._ ")
    return name[:140] or fallback


def title_for_filename(page: Page, url: str) -> str:
    """优先使用页面标题，失败时回退到 URL slug。"""
    title = page.title().strip()
    if title:
        site_suffix = r"(?:OpenAI|Claude(?:\s+by\s+Anthropic)?)"
        title = re.sub(rf"\s*\|\s*{site_suffix}\s*$", "", title, flags=re.IGNORECASE)
        title = re.sub(rf"\s*-\s*{site_suffix}\s*$", "", title, flags=re.IGNORECASE)
    if title:
        return title

    parsed = urlparse(url)
    slug = parsed.path.strip("/").split("/")[-1]
    return slug.replace("-", " ") or "page"


def normalize_publication_date(value: str | None) -> str | None:
    """将网页常见日期格式规范为适合文件名排序的 YYYY-MM-DD。"""
    if not value:
        return None

    normalized = " ".join(str(value).strip().replace("\u00a0", " ").split())
    numeric_match = re.search(
        r"(?<!\d)(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})(?:日)?(?!\d)",
        normalized,
    )
    if numeric_match:
        try:
            parsed = date(*(int(part) for part in numeric_match.groups()))
            return parsed.isoformat()
        except ValueError:
            return None

    english_date = re.search(
        r"(?:January|February|March|April|May|June|July|August|September|October|"
        r"November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)"
        r"\s+\d{1,2},\s+\d{4}",
        normalized,
        flags=re.IGNORECASE,
    )
    english_value = english_date.group(0) if english_date else normalized
    for format_string in ("%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(english_value, format_string).date().isoformat()
        except ValueError:
            continue
    return None


def publication_date_for_page(page: Page) -> str | None:
    """从 JSON-LD、文章元数据或 time 元素中提取发布时间。"""
    candidates = page.evaluate(
        r"""
        () => {
          const structured = [];
          const visit = (value) => {
            if (Array.isArray(value)) {
              value.forEach(visit);
              return;
            }
            if (!value || typeof value !== 'object') return;
            if (typeof value.datePublished === 'string') {
              structured.push(value.datePublished);
            }
            Object.values(value).forEach(visit);
          };
          document.querySelectorAll('script[type="application/ld+json"]').forEach((script) => {
            try {
              visit(JSON.parse(script.textContent || ''));
            } catch {
              // 单个 JSON-LD 块异常时继续检查其他日期来源。
            }
          });

          const embedded = [];
          const monthDatePattern = new RegExp(
            '(?:January|February|March|April|May|June|July|August|September|October|' +
            'November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)' +
            '\\s+\\d{1,2},\\s+\\d{4}|\\d{4}-\\d{2}-\\d{2}',
            'i'
          );
          document.querySelectorAll('script').forEach((script) => {
            const text = script.textContent || '';
            ['publicationDateText', 'publicationDate'].forEach((key) => {
              let offset = 0;
              while ((offset = text.indexOf(key, offset)) !== -1) {
                const match = text.slice(offset, offset + 220).match(monthDatePattern);
                if (match) embedded.push(match[0]);
                offset += key.length;
              }
            });
          });

          const selectors = [
            'meta[property="article:published_time"]',
            'meta[name="article:published_time"]',
            'meta[itemprop="datePublished"]',
            'meta[name="publish-date"]',
            'meta[name="date"]',
            'article time[datetime]',
            'main time[datetime]',
            'time[datetime]',
          ];
          const metadata = selectors.flatMap((selector) =>
            Array.from(document.querySelectorAll(selector)).map((node) =>
              node.getAttribute('content') || node.getAttribute('datetime') || node.textContent || ''
            )
          );
          const visibleDate = Array.from(
            document.querySelectorAll(
              '.hero_blog_post_details_item, [class*="publish"], [class*="date"]'
            )
          ).map((node) => node.textContent || '');
          return [...structured, ...metadata, ...embedded, ...visibleDate];
        }
        """
    )
    for candidate in candidates:
        normalized = normalize_publication_date(str(candidate))
        if normalized:
            return normalized
    return None


def output_basename_for_page(
    page: Page,
    url: str,
    filename_prefix: str,
    publication_date_override: str | None = None,
) -> str:
    """生成日期优先的文件名主体；页面无发布日期时保留原命名方式。"""
    parts = [filename_prefix, title_for_filename(page, url)]
    publication_date = publication_date_override or publication_date_for_page(page)
    if publication_date:
        parts.insert(0, publication_date)
    return sanitize_filename("_".join(parts))


def output_paths_for_page(
    page: Page,
    url: str,
    output_dir: Path,
    filename_prefix: str,
    text_format: str,
    used_names: set[str] | None = None,
    publication_date_override: str | None = None,
) -> tuple[Path, Path]:
    """为同一页面生成 HTML 与正文文件路径，并处理批量任务中的重名。"""
    base = output_basename_for_page(page, url, filename_prefix, publication_date_override)
    if used_names is not None:
        original = base
        index = 2
        while base.lower() in used_names:
            base = f"{original}_{index}"
            index += 1
        used_names.add(base.lower())

    return output_dir / f"{base}.html", output_dir / f"{base}.{text_format}"


def find_browser_executable(browser_name: str) -> Path:
    """在 Windows 常见安装目录中定位 Chrome 或 Edge。"""
    browser_name = browser_name.lower()
    candidates = BROWSER_CANDIDATES.get(browser_name)
    if not candidates:
        raise ValueError(f"Unknown browser '{browser_name}'. Use chrome or edge.")

    for candidate in candidates:
        if candidate.exists():
            return candidate

    names = ", ".join(str(path) for path in candidates)
    raise FileNotFoundError(f"Could not find {browser_name}. Checked: {names}")


def start_cdp_browser(url: str, browser_name: str, port: int, user_data_dir: Path) -> None:
    """启动独立调试浏览器，供后续 Playwright 通过 CDP 接管。"""
    browser_path = find_browser_executable(browser_name)
    user_data_dir = user_data_dir.resolve()
    user_data_dir.mkdir(parents=True, exist_ok=True)
    subprocess.Popen(
        [
            str(browser_path),
            f"--remote-debugging-port={port}",
            f"--user-data-dir={user_data_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--new-window",
            url,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    endpoint = f"http://127.0.0.1:{port}"
    wait_for_cdp_endpoint(endpoint)
    print(f"Started {browser_name} CDP browser: {browser_path}")
    print(f"DevTools endpoint: {endpoint}")
    print(f"Profile dir: {user_data_dir.resolve()}")
    print("Complete any verification in the opened browser, then run this script with --mode cdp.")


def wait_for_cdp_endpoint(endpoint: str, timeout_seconds: int = 10) -> None:
    """等待 DevTools HTTP 端点可用，避免浏览器刚启动就连接失败。"""
    version_url = endpoint.rstrip("/") + "/json/version"
    deadline = time.monotonic() + timeout_seconds
    last_error = ""

    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(version_url, timeout=1) as response:
                if response.status == 200:
                    return
        except (OSError, urllib.error.URLError) as exc:
            last_error = str(exc)
        time.sleep(0.25)

    raise RuntimeError(
        f"Started browser, but DevTools did not become available at {version_url}. "
        f"Try another port with --cdp-port 9333. Last error: {last_error}"
    )
