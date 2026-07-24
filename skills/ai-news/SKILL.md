---
name: ai-news
description: Archive OpenAI News and Claude Blog overview pages or individual articles into clean, dated Markdown by default, with optional rendered HTML through a bundled ai-news CLI. Use when an agent needs to save, incrementally update, retry, clean, rename, or audit OpenAI/Claude article archives, including Load More or View More expansion, locale-specific OpenAI output, publication-date correction, and CDP verification workflows.
---

# AI News Vault

Use the bundled scripts instead of reimplementing the scraper.

## Resolve the scripts

1. Treat the directory containing this `SKILL.md` as `skill_root`.
2. Run commands with the working directory set to `skill_root`.
3. Use this command form:

```text
uv run --project scripts ai-news <url> --config scripts/config.yaml <options>
```

4. Pass an explicit output directory with `-o` so archives are stored outside the installed Skill.
5. Let `uv` create the scripts environment on first use. Install Playwright Chromium only if launch or persistent mode reports that it is missing; CDP mode normally uses the user's Edge or Chrome.
6. Save Markdown only by default. Add `--html` only when the user explicitly requests rendered HTML.

## Archive OpenAI News

Keep each locale in its own directory and always pass the matching language:

```text
uv run --project scripts ai-news "https://openai.com/news/" --config scripts/config.yaml --mode cdp --incremental --language en -o <output>/openai-en
```

For Simplified Chinese, use `--language zh-Hans-CN` and a separate directory such as `<output>/openai-zh-Hans-CN`.

## Archive Claude Blog

```text
uv run --project scripts ai-news "https://claude.com/blog" --config scripts/config.yaml --mode cdp --incremental -o <output>/claude
```

Incremental discovery stops after reaching the saved frontier. Use `--incremental-stop-after-saved 0` only for a requested full historical audit.

## Archive one article

```text
uv run --project scripts ai-news "<article-url>" --config scripts/config.yaml --mode cdp --single -o <output>
```

## Start a CDP browser

If no configured endpoint is available, start a browser and let the user complete visible verification:

```text
uv run --project scripts ai-news "<url>" --config scripts/config.yaml --start-cdp-browser --browser edge
```

Then rerun the archive command with `--mode cdp`.

## Maintain archives

Correct filenames from Markdown publication dates:

```text
uv run --project scripts ai-news --config scripts/config.yaml --rename-existing -o <output>
```

Regenerate Markdown from saved HTML:

```text
uv run --project scripts ai-news --config scripts/config.yaml --clean-existing -o <output>
```

Retry failures:

```text
uv run --project scripts ai-news --config scripts/config.yaml --mode cdp --retry-failed -o <output>
```

## Operational rules

- Keep one `saved_urls.yaml` per locale-specific archive.
- Prefer Markdown-only archives. Use `--html` for rendered HTML and `--no-html` to override a configuration that enables it.
- Treat the Markdown publication date as authoritative when HTML metadata disagrees.
- Leave `auto_pass: true` enabled for unattended runs. Use `--no-auto-pass` for real CAPTCHA review. Explicit `--pause` always waits.
- Do not delete unrelated archives. Use maintenance commands for repairs.
- Report saved count, output directory, failure files, and warnings after a batch.
- When HTML was requested, diagnose suspicious output by comparing HTML/Markdown stem pairs and Markdown dates.
