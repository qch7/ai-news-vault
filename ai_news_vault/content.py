"""从渲染 DOM 提取正文，并保存为 HTML、Markdown 或纯文本。"""

from __future__ import annotations

import re
import sys
import unicodedata
from pathlib import Path
from urllib.parse import urlparse

from markdownify import markdownify as html_to_markdown
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, sync_playwright

from .core import (
    VERIFY_MARKERS,
    Config,
    PageSaveResult,
    filename_prefix_from_config,
    normalize_publication_date,
    output_paths_for_page,
    publication_date_for_page,
    sanitize_filename,
    title_for_filename,
)

# 正文识别、净化与离线转换


def looks_blocked(text: str, min_text_chars: int) -> bool:
    """根据正文长度和验证页特征词判断页面是否被拦截。"""
    normalized = " ".join(text.lower().split())
    return len(normalized) < min_text_chars or any(
        marker in normalized for marker in VERIFY_MARKERS
    )


def normalize_readable_text(text: str) -> str:
    """整理纯文本空白，并消除相邻的重复行。"""
    lines = []
    previous_line = ""
    blank_pending = False

    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        line = re.sub(r"[ \t\u00a0]+", " ", raw_line).strip()
        if not line:
            blank_pending = bool(lines)
            continue

        if line == previous_line:
            continue

        if blank_pending:
            lines.append("")
        lines.append(line)
        previous_line = line
        blank_pending = False

    return "\n".join(lines).strip() + ("\n" if lines else "")


def normalize_markdown(text: str) -> str:
    """统一 Markdown 换行并压缩多余空行。"""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    normalized = re.sub(r"\n[ \t]+\n", "\n\n", normalized)
    normalized = re.sub(r"\n{3,}", "\n\n", normalized)
    return normalized.strip() + ("\n" if normalized.strip() else "")


def strip_leading_markdown_chrome(text: str) -> str:
    """删除正文标题前的空图片和空标题等站点装饰内容。"""
    stripped = re.sub(r"\A(?:!\[\]\([^)]+\)[ \t]*\n+)+", "", text)
    stripped = re.sub(r"\A(?:#{1,6}[ \t]*\n+)+", "", stripped)
    return normalize_markdown(stripped)


def site_cleanup_rules(url: str) -> tuple[tuple[str, ...], str | None]:
    """返回站点专用的隐藏组件选择器和正文截断起点。"""
    hostname = (urlparse(url).hostname or "").lower()
    if hostname == "claude.com" or hostname.endswith(".claude.com"):
        return (
            (
                ".w-condition-invisible",
                ".w-dyn-empty",
                ".u-display-none",
                ".u-sr-only",
            ),
            ".blog_related_section_wrap",
        )
    return (), None


def extract_page_text(page: Page, clean_text: bool, text_format: str) -> str:
    """从渲染 DOM 提取正文，并按配置输出 Markdown 或纯文本。

    正文选择优先级为 ``main article``、``article``、``main``、``body``。
    清洗过程在克隆节点上完成，不会修改用户正在浏览的真实页面。
    """
    canonical_url = page.evaluate(
        "() => document.querySelector('link[rel=\"canonical\"]')?.href || location.href"
    )
    cleanup_selectors, trim_from_selector = site_cleanup_rules(canonical_url)
    payload = page.evaluate(
        """
        (options) => {
          const cleanText = options.cleanText;
          const textFormat = options.textFormat;
          const body = document.body;
          if (!body) return { text: '', html: '' };

          const bodyText = body.innerText || body.textContent || '';
          if (!cleanText) {
            return { text: bodyText, html: body.innerHTML };
          }

          // 优先选择最窄的文章容器，减少全站导航和页脚进入正文的机会。
          const candidates = [
            document.querySelector('main article'),
            document.querySelector('article'),
            document.querySelector('main'),
          ].filter((node, index, items) => node && items.indexOf(node) === index);
          const source = candidates[0] || body;
          const clone = source.cloneNode(true);

          // 部分站点会把空轮播、空 CMS 卡片等留在 DOM 中，仅通过 CSS 隐藏。
          // 离线处理时这些组件可能重新出现，因此按站点结构显式移除。
          if (options.cleanupSelectors.length) {
            clone
              .querySelectorAll(options.cleanupSelectors.join(','))
              .forEach((node) => node.remove());
          }
          if (options.trimFromSelector) {
            const trimStart = clone.querySelector(options.trimFromSelector);
            if (trimStart) {
              let node = trimStart;
              while (node) {
                const next = node.nextElementSibling;
                node.remove();
                node = next;
              }
            }
          }

          // 音频播放器文字不属于文章；遇到标题或段落时停止向上删除，避免误删页眉。
          clone.querySelectorAll('audio').forEach((audio) => {
            let component = audio;
            let parent = component.parentElement;
            while (parent && parent !== clone) {
              if (parent.querySelector('h1, h2, h3, h4, h5, h6, p')) break;
              const textLength = (parent.textContent || '').trim().length;
              if (textLength > 120) break;
              component = parent;
              parent = parent.parentElement;
            }
            component.remove();
          });

          const finalSection =
            clone.tagName === 'ARTICLE' ? clone.lastElementChild : null;
          if (finalSection) {
            // OpenAI 的“继续阅读”通常是文章末尾至少包含两张带日期的卡片。
            const linkCount = finalSection.querySelectorAll('a[href]').length;
            const datedCards = finalSection.querySelectorAll('time').length;
            const cardImages = finalSection.querySelectorAll(
              'img[data-nosnippet="true"]'
            ).length;
            if (linkCount >= 3 && (datedCards >= 2 || cardImages >= 2)) {
              finalSection.remove();
            }
          }

          const removable = [
            'script',
            'style',
            'noscript',
            'template',
            'svg',
            'nav',
            'aside',
            'button',
            'form',
            'dialog',
            '[role="navigation"]',
            '[role="menu"]',
            '[role="menubar"]',
            '[role="dialog"]',
            '[role="button"]',
            '[aria-hidden="true"]',
            '[hidden]',
            '[inert]',
            '.sr-only',
          ].join(',');
          // 删除交互控件、隐藏辅助文本和文章内部目录。
          clone.querySelectorAll(removable).forEach((node) => node.remove());
          clone
            .querySelectorAll('h1, h2, h3, h4, h5, h6, p, li, blockquote, figcaption, time')
            .forEach((node) => {
              node.style.display = 'block';
            });
          const canonicalUrl =
            document.querySelector('link[rel="canonical"]')?.href || location.href;
          // 离线 HTML 中的相对地址需转为绝对 URL，才能在 Obsidian 中直接打开。
          clone.querySelectorAll('a').forEach((node) => {
            const href = node.getAttribute('href');
            if (href) {
              try {
                node.setAttribute('href', new URL(href, canonicalUrl).href);
              } catch {
                // 地址格式异常时保留网页原值，避免因单个链接丢弃整篇文章。
              }
            }
            if (!node.closest('p, li, blockquote, figcaption')) {
              node.style.display = 'block';
              if (textFormat === 'md' && node.nextElementSibling?.tagName !== 'BR') {
                node.insertAdjacentElement('afterend', document.createElement('br'));
              }
            }
          });
          clone.querySelectorAll('img[src]').forEach((node) => {
            const src = node.getAttribute('src');
            if (!src) return;
            try {
              node.setAttribute('src', new URL(src, canonicalUrl).href);
            } catch {
              // 图片地址异常时同样保留原值。
            }
          });

          // 临时挂载克隆节点，以便 innerText 按真实布局产生正确换行。
          const staging = document.createElement('div');
          staging.style.cssText = [
            'position:absolute',
            'left:-100000px',
            'top:0',
            'width:1200px',
            'background:white',
            'color:black',
            'z-index:-1',
          ].join(';');
          staging.appendChild(clone);
          body.appendChild(staging);
          const articleText = clone.innerText || clone.textContent || '';
          staging.remove();

          const minimumUsefulLength = Math.min(200, bodyText.trim().length * 0.1);
          const articleIsUseful = articleText.trim().length >= minimumUsefulLength;
          // 主题结构变化导致正文过短时回退到 body，宁可保留噪声也不静默丢文章。
          return articleIsUseful
            ? { text: articleText, html: clone.outerHTML }
            : { text: bodyText, html: body.innerHTML };
        }
        """,
        {
            "cleanText": clean_text,
            "textFormat": text_format,
            "cleanupSelectors": cleanup_selectors,
            "trimFromSelector": trim_from_selector,
        },
    )
    if text_format == "md":
        markdown = html_to_markdown(
            payload["html"],
            heading_style="ATX",
            bullets="-",
        )
        markdown = normalize_markdown(markdown)
        if clean_text:
            markdown = strip_leading_markdown_chrome(markdown)
        if clean_text and not re.search(r"^#[ \t]+\S", markdown, flags=re.MULTILINE):
            title = title_for_filename(page, page.url).replace("\n", " ").strip()
            markdown = f"# {title}\n\n{markdown}"
        return markdown
    return normalize_readable_text(payload["text"])


def write_outputs(
    page: Page,
    output_path: Path | None,
    text_output_path: Path,
    save_html: bool,
    clean_text: bool,
    text_format: str,
    extracted_text: str | None = None,
) -> tuple[int, str]:
    """写入可选 HTML 与正文文件，返回正文字符数和内容。"""
    text = (
        extracted_text
        if extracted_text is not None
        else extract_page_text(page, clean_text, text_format)
    )
    if save_html and output_path:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(page.content(), encoding="utf-8")

    text_output_path.parent.mkdir(parents=True, exist_ok=True)
    text_output_path.write_text(text, encoding="utf-8")

    return len(text.strip()), text


def save_current_page(
    page: Page,
    url: str,
    output_dir: Path,
    filename_prefix: str,
    save_html: bool,
    clean_text: bool,
    text_format: str,
    used_names: set[str] | None = None,
) -> PageSaveResult:
    """保存当前页面，并返回统一的保存结果。"""
    text = extract_page_text(page, clean_text, text_format)
    text_publication_date = publication_date_from_markdown(text)
    html_path, text_path = output_paths_for_page(
        page,
        url,
        output_dir,
        filename_prefix,
        text_format,
        used_names,
        text_publication_date,
    )
    text_len, text = write_outputs(
        page,
        html_path,
        text_path,
        save_html,
        clean_text,
        text_format,
        extracted_text=text,
    )
    return text_len, text, html_path if save_html else None, text_path


def find_existing_html_files(output_dir: Path, pattern: str | None = None) -> list[Path]:
    """查找待离线清洗的 HTML，可用 glob 模式限制站点或文件范围。"""
    if pattern:
        candidates = output_dir.rglob(pattern)
    else:
        candidates = {
            *output_dir.rglob("*.html"),
            *output_dir.rglob("*.htm"),
        }
    return sorted(
        path for path in candidates if path.is_file() and path.suffix.lower() in {".html", ".htm"}
    )


def find_existing_archive_files(output_dir: Path, pattern: str | None = None) -> list[Path]:
    """查找可参与日期改名的 HTML、Markdown 和 TXT 归档。"""
    if pattern:
        candidates = output_dir.rglob(pattern)
    else:
        candidates = {
            *output_dir.rglob("*.html"),
            *output_dir.rglob("*.htm"),
            *output_dir.rglob("*.md"),
            *output_dir.rglob("*.txt"),
        }
    return sorted(
        path
        for path in candidates
        if path.is_file() and path.suffix.lower() in {".html", ".htm", ".md", ".txt"}
    )


def publication_date_from_markdown(text: str) -> str | None:
    """从 Markdown 顶部的日期字段或独立日期行中提取发布时间。"""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").splitlines()[:120]
    cleaned_lines = []
    for line in lines:
        cleaned = re.sub(r"^[\s#>*+\-]+", "", line).strip()
        cleaned = cleaned.strip("`*_ ")
        cleaned_lines.append(cleaned)

    date_only_patterns = (
        r"^\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}(?:日)?(?:[ T].*)?$",
        r"^[A-Za-z]+\s+\d{1,2},\s+\d{4}$",
        r"^\d{1,2}\s+[A-Za-z]+\s+\d{4}$",
    )
    for line in cleaned_lines:
        if line and any(re.fullmatch(pattern, line) for pattern in date_only_patterns):
            normalized = normalize_publication_date(line)
            if normalized:
                return normalized

    date_labels = {
        "date",
        "published",
        "published date",
        "publication date",
        "recorded",
        "发布日期",
        "录制日期",
    }
    for index, line in enumerate(cleaned_lines):
        label_match = re.match(r"^([^:：]{1,24})[:：]?\s*(.*)$", line)
        if not label_match or label_match.group(1).strip().lower() not in date_labels:
            continue
        inline_value = label_match.group(2).strip()
        if inline_value:
            normalized = normalize_publication_date(inline_value)
            if normalized:
                return normalized
        for candidate in cleaned_lines[index + 1 : index + 5]:
            if not candidate:
                continue
            normalized = normalize_publication_date(candidate)
            if normalized:
                return normalized
            break
    return None


def markdown_title(text: str) -> str | None:
    """读取 Markdown 顶部第一个非空一级标题。"""
    for line in text.replace("\r\n", "\n").replace("\r", "\n").splitlines()[:160]:
        match = re.match(r"^#\s+(.+?)\s*$", line)
        if match:
            return match.group(1).strip().strip("`*_") or None
    return None


def repaired_truncated_dated_basename(stem_name: str, text: str) -> str | None:
    """恢复旧改名逻辑因标题句点被误当扩展名而截短的文件名。"""
    match = re.match(r"^(\d{4}-\d{2}-\d{2})_(openai|claude)_(.+)$", stem_name)
    title = markdown_title(text)
    if not match or not title:
        return None

    publication_date, site, _current_title = match.groups()
    title_variants = [title]
    if site == "openai" and title.lower().startswith("openai "):
        title_variants.append(title[7:].strip())

    for title_variant in title_variants:
        expected = sanitize_filename(f"{publication_date}_{site}_{title_variant}")
        if "." in expected and expected.rsplit(".", 1)[0] == stem_name:
            return expected
    return None


def path_for_stem_and_suffix(stem_path: Path, suffix: str) -> Path:
    """给无扩展名路径追加扩展名，不把标题中的句点误识别为 suffix。"""
    return stem_path.parent / f"{stem_path.name}{suffix}"


def path_is_different_existing_file(source: Path, target: Path) -> bool:
    """判断目标是否被另一个文件占用；Windows 下忽略同文件的大小写差异。"""
    if not target.exists():
        return False
    try:
        return not source.samefile(target)
    except (FileNotFoundError, OSError):
        return True


def rename_path_preserving_case(source: Path, target: Path) -> None:
    """重命名文件，并可靠处理 Windows 上仅文件名大小写变化的情况。"""
    if str(source) == str(target):
        return
    if target.exists() and source.samefile(target):
        temporary = source.with_name(f"{source.name}.ai-news-rename-tmp")
        suffix_index = 2
        while temporary.exists():
            temporary = source.with_name(f"{source.name}.ai-news-rename-tmp-{suffix_index}")
            suffix_index += 1
        source.rename(temporary)
        temporary.rename(target)
        return
    source.rename(target)


def archive_identity(stem_name: str) -> str:
    """移除日期前缀，用于配对同一篇文章的 HTML 和 Markdown。"""
    return re.sub(r"^\d{4}-\d{2}-\d{2}_", "", stem_name)


def normalized_archive_identity(stem_name: str) -> str:
    """宽松归一化归档身份，兼容旧文件中的标点、乱码和大小写差异。"""
    identity = archive_identity(stem_name)
    for malformed, replacement in {
        "¡ª": "-",
        "¨C": "-",
        "â€“": "-",
        "â€”": "-",
        "¡¯": "'",
        "â€™": "'",
    }.items():
        identity = identity.replace(malformed, replacement)
    identity = unicodedata.normalize("NFKC", identity).casefold()
    return "".join(character for character in identity if character.isalnum())


def canonical_url_for_page(page: Page) -> str:
    """读取归档页的 canonical URL，离线文件没有该标签时回退到当前地址。"""
    return str(
        page.evaluate(
            "() => document.querySelector('link[rel=\"canonical\"]')?.href || location.href"
        )
    )


def rename_existing_files_with_dates(
    output_dir: Path,
    config: Config,
    pattern: str | None = None,
) -> list[tuple[Path, Path]]:
    """根据 HTML 或 Markdown 中的发布时间重命名同一文章的归档文件。"""
    archive_paths = find_existing_archive_files(output_dir, pattern)
    if not archive_paths:
        pattern_text = f" matching {pattern!r}" if pattern else ""
        raise FileNotFoundError(
            f"No saved archive files{pattern_text} found under: {output_dir.resolve()}"
        )
    html_paths = [path for path in archive_paths if path.suffix.lower() in {".html", ".htm"}]
    text_paths = [path for path in archive_paths if path.suffix.lower() in {".md", ".txt"}]
    markdown_by_identity: dict[tuple[Path, str], list[Path]] = {}
    markdown_by_normalized_identity: dict[tuple[Path, str], list[Path]] = {}
    for text_path in text_paths:
        if text_path.suffix.lower() == ".md":
            key = (text_path.parent, archive_identity(text_path.stem))
            markdown_by_identity.setdefault(key, []).append(text_path)
            normalized_key = (
                text_path.parent,
                normalized_archive_identity(text_path.stem),
            )
            markdown_by_normalized_identity.setdefault(normalized_key, []).append(text_path)

    html_by_normalized_identity: dict[tuple[Path, str], list[Path]] = {}
    for html_path in html_paths:
        normalized_key = (
            html_path.parent,
            normalized_archive_identity(html_path.stem),
        )
        html_by_normalized_identity.setdefault(normalized_key, []).append(html_path)

    used_names_by_dir: dict[Path, set[str]] = {}
    for archive_path in archive_paths:
        directory = archive_path.parent
        if directory not in used_names_by_dir:
            used_names_by_dir[directory] = {
                path.stem.lower() for path in directory.iterdir() if path.is_file()
            }

    renamed = []
    processed_stems: set[Path] = set()
    if html_paths:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(java_script_enabled=False, service_workers="block")
            context.route(re.compile(r"^https?://"), lambda route: route.abort())
            page = context.new_page()
            try:
                for index, html_path in enumerate(html_paths, start=1):
                    print(f"[{index}/{len(html_paths)}] Dating {html_path.name}")
                    identity_key = (html_path.parent, archive_identity(html_path.stem))
                    markdown_candidates = markdown_by_identity.get(identity_key, [])
                    normalized_key = (
                        html_path.parent,
                        normalized_archive_identity(html_path.stem),
                    )
                    matched_by_normalized_identity = False
                    if not markdown_candidates:
                        normalized_markdown_candidates = markdown_by_normalized_identity.get(
                            normalized_key, []
                        )
                        normalized_html_candidates = html_by_normalized_identity.get(
                            normalized_key, []
                        )
                        if (
                            len(normalized_markdown_candidates) == 1
                            and len(normalized_html_candidates) == 1
                        ):
                            markdown_candidates = normalized_markdown_candidates
                            matched_by_normalized_identity = True
                    authoritative_markdown = (
                        markdown_candidates[0] if len(markdown_candidates) == 1 else None
                    )
                    if authoritative_markdown:
                        markdown_source_stem = authoritative_markdown.with_suffix("")
                        markdown_text = authoritative_markdown.read_text(encoding="utf-8-sig")
                        markdown_date = publication_date_from_markdown(markdown_text)
                        filename_date_match = re.match(
                            r"^(\d{4}-\d{2}-\d{2})_", authoritative_markdown.name
                        )
                        filename_date = (
                            filename_date_match.group(1) if filename_date_match else None
                        )
                        if markdown_date and markdown_date != filename_date:
                            target_stem = authoritative_markdown.parent / sanitize_filename(
                                f"{markdown_date}_{archive_identity(authoritative_markdown.stem)}"
                            )
                        elif filename_date_match:
                            if matched_by_normalized_identity:
                                target_stem = authoritative_markdown.parent / sanitize_filename(
                                    authoritative_markdown.stem
                                )
                            else:
                                target_stem = markdown_source_stem
                        else:
                            target_stem = (
                                html_path.parent
                                / sanitize_filename(
                                    f"{markdown_date}_{authoritative_markdown.stem}"
                                )
                                if markdown_date
                                else None
                            )
                        if target_stem:
                            target_html = path_for_stem_and_suffix(target_stem, html_path.suffix)
                            target_markdown = path_for_stem_and_suffix(target_stem, ".md")
                            html_target_conflicts = path_is_different_existing_file(
                                html_path, target_html
                            )
                            markdown_target_conflicts = path_is_different_existing_file(
                                authoritative_markdown, target_markdown
                            )
                            if html_target_conflicts or markdown_target_conflicts:
                                print(
                                    f"[{index}/{len(html_paths)}] "
                                    f"Markdown-aligned target exists for {html_path.name}; skipped."
                                )
                                processed_stems.add(html_path.with_suffix(""))
                                processed_stems.add(markdown_source_stem)
                                continue
                            old_stem = html_path.with_suffix("")
                            if authoritative_markdown.stem != target_stem.name:
                                rename_path_preserving_case(authoritative_markdown, target_markdown)
                            if str(target_html) != str(html_path):
                                rename_path_preserving_case(html_path, target_html)
                                renamed.append((html_path, target_html))
                            processed_stems.add(old_stem)
                            processed_stems.add(markdown_source_stem)
                            continue

                    page.goto(html_path.resolve().as_uri(), wait_until="domcontentloaded")
                    canonical_url = canonical_url_for_page(page)
                    filename_prefix = filename_prefix_from_config(config, canonical_url)
                    publication_date = publication_date_for_page(page)
                    source_markdown = html_path.with_suffix(".md")
                    if publication_date:
                        base = sanitize_filename(
                            f"{publication_date}_{filename_prefix}_"
                            f"{title_for_filename(page, canonical_url)}"
                        )
                    elif source_markdown.exists():
                        publication_date = publication_date_from_markdown(
                            source_markdown.read_text(encoding="utf-8-sig")
                        )
                        base = (
                            sanitize_filename(f"{publication_date}_{html_path.stem}")
                            if publication_date
                            else html_path.stem
                        )
                    else:
                        base = html_path.stem

                    if not publication_date:
                        continue

                    target_stem = html_path.parent / base
                    target_html = path_for_stem_and_suffix(target_stem, html_path.suffix)
                    dated_markdown_matches = sorted(
                        candidate
                        for candidate in html_path.parent.iterdir()
                        if candidate.is_file()
                        and candidate.suffix.lower() == ".md"
                        and re.match(r"^\d{4}-\d{2}-\d{2}_", candidate.name)
                        and candidate.stem.endswith(f"_{html_path.stem}")
                    )
                    already_dated_markdown = (
                        dated_markdown_matches[0] if len(dated_markdown_matches) == 1 else None
                    )
                    if already_dated_markdown:
                        target_stem = already_dated_markdown.with_suffix("")
                        target_html = path_for_stem_and_suffix(target_stem, html_path.suffix)

                    original_base = target_stem.name
                    suffix_index = 2
                    while target_html.exists() and target_html != html_path:
                        target_stem = html_path.parent / f"{original_base}_{suffix_index}"
                        target_html = path_for_stem_and_suffix(target_stem, html_path.suffix)
                        suffix_index += 1

                    processed_stems.add(html_path.with_suffix(""))
                    if target_html == html_path:
                        continue

                    for suffix in (".md", ".txt"):
                        source = html_path.with_suffix(suffix)
                        if source.exists():
                            target = path_for_stem_and_suffix(target_stem, suffix)
                            if not target.exists():
                                source.rename(target)
                    html_path.rename(target_html)
                    renamed.append((html_path, target_html))
            finally:
                browser.close()

    text_groups: dict[Path, list[Path]] = {}
    for text_path in text_paths:
        stem_path = text_path.with_suffix("")
        if stem_path not in processed_stems:
            text_groups.setdefault(stem_path, []).append(text_path)

    for index, (stem_path, companions) in enumerate(sorted(text_groups.items()), start=1):
        source_text = next(
            (path for path in companions if path.suffix.lower() == ".md"), companions[0]
        )
        markdown = source_text.read_text(encoding="utf-8-sig")
        if re.match(r"^\d{4}-\d{2}-\d{2}_", stem_path.name):
            repaired_base = repaired_truncated_dated_basename(stem_path.name, markdown)
            if not repaired_base:
                continue
            used_names = used_names_by_dir[stem_path.parent]
            used_names.discard(stem_path.name.lower())
            if repaired_base.lower() in used_names:
                print(
                    f"[{index}/{len(text_groups)}] "
                    f"Repair target exists for {source_text.name}; skipped."
                )
                continue
            used_names.add(repaired_base.lower())
            target_stem = stem_path.parent / repaired_base
            representative_target = path_for_stem_and_suffix(target_stem, source_text.suffix)
            for companion in companions:
                companion.rename(path_for_stem_and_suffix(target_stem, companion.suffix))
            renamed.append((source_text, representative_target))
            continue

        publication_date = publication_date_from_markdown(markdown)
        if not publication_date:
            print(
                f"[{index}/{len(text_groups)}] No publication date in {source_text.name}; skipped."
            )
            continue

        used_names = used_names_by_dir[stem_path.parent]
        used_names.discard(stem_path.name.lower())
        base = sanitize_filename(f"{publication_date}_{stem_path.name}")
        original = base
        suffix_index = 2
        while base.lower() in used_names:
            base = f"{original}_{suffix_index}"
            suffix_index += 1
        used_names.add(base.lower())

        target_stem = stem_path.parent / base
        representative_target = path_for_stem_and_suffix(target_stem, source_text.suffix)
        for companion in companions:
            companion.rename(path_for_stem_and_suffix(target_stem, companion.suffix))
        renamed.append((source_text, representative_target))

    return renamed


def clean_existing_html_files(
    output_dir: Path,
    clean_text: bool,
    text_format: str,
    pattern: str | None = None,
) -> list[tuple[Path, Path, int]]:
    """离线读取已保存 HTML，重新生成干净的 Markdown/TXT。

    本地页面不需要图片、字体和脚本资源，因此主动拦截外部请求，既加快处理，
    也避免退出浏览器时被未完成的网络任务拖住。
    """
    html_paths = find_existing_html_files(output_dir, pattern)
    if not html_paths:
        pattern_text = f" matching {pattern!r}" if pattern else ""
        raise FileNotFoundError(
            f"No saved HTML files{pattern_text} found under: {output_dir.resolve()}"
        )

    cleaned = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            java_script_enabled=False,
            service_workers="block",
        )
        context.route(re.compile(r"^https?://"), lambda route: route.abort())
        page = context.new_page()
        try:
            for index, html_path in enumerate(html_paths, start=1):
                print(f"[{index}/{len(html_paths)}] Cleaning {html_path.name}")
                page.goto(html_path.resolve().as_uri(), wait_until="domcontentloaded")
                text = extract_page_text(page, clean_text, text_format)
                text_path = html_path.with_suffix(f".{text_format}")
                text_path.write_text(text, encoding="utf-8")
                cleaned.append((html_path, text_path, len(text.strip())))
        finally:
            try:
                browser.close()
            except PlaywrightError as exc:
                print(f"Browser was already closed during cleanup: {exc}", file=sys.stderr)

    return cleaned
