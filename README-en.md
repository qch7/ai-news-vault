# AI News Vault

[简体中文](README.md)

Archive [OpenAI News](https://openai.com/news/) and [Claude Blog](https://claude.com/blog) through a real browser as clean, publication-dated, Obsidian-friendly Markdown. Markdown-only output is the default; add `--html` when rendered HTML is also needed.

The project provides:

- the `ai-news` / `oai-news` command-line tools;
- a standalone Codex/Agent Skill in `skills/ai-news`;
- an optional Obsidian reading integration using Aloud and a local GPT-SoVITS server.

## Features

- Detect OpenAI News and Claude Blog overview pages automatically;
- expand OpenAI “Load More” and Claude “View More” controls;
- update incrementally and stop at the saved frontier instead of scanning the full archive every time;
- create `YYYY-MM-DD_site_title.md` files by default, with matching HTML when `--html` is supplied;
- remove navigation, buttons, sharing controls, and footers while preserving headings, lists, quotes, links, and code blocks;
- support locale-specific OpenAI URLs and separate manifests per locale;
- retry failures, regenerate Markdown from HTML, and repair old filenames from Markdown dates;
- support CDP, persistent-browser, and headless-browser modes.

## Requirements

- Python 3.10–3.12;
- [uv](https://docs.astral.sh/uv/);
- Windows with Edge or Chrome is recommended. The built-in `--start-cdp-browser` browser discovery currently targets Windows. On other systems, start a Chromium browser with a remote debugging port manually and connect with `--cdp-url`.

## Install from source

```powershell
git clone <repository-url>
cd <repo>
uv sync
Copy-Item config.example.yaml config.yaml
```

Inspect the CLI:

```powershell
uv run ai-news --help
```

CDP mode uses an existing Edge/Chrome installation and does not require a Playwright browser download. Install Chromium only for `persistent` or `launch` mode:

```powershell
uv run playwright install chromium
```

### Optional: install the CLI globally

```powershell
uv tool install .
ai-news --help
```

After global installation, replace `uv run ai-news` in the examples below with `ai-news`. `oai-news` is a backward-compatible alias, and `oai-news-languages` extracts OpenAI locale URL mappings.

## Install the Agent Skill

`skills/ai-news` is a standalone, directly copyable Skill bundle containing `SKILL.md`, Agent metadata, portable configuration, and the complete CLI source. It does not depend on the repository test suite.

### Ask an Agent to install it

Tell a Codex/Agent with Skill installation support:

```text
Use skill-installer to install the ai-news Skill from the skills/ai-news directory of <repository-url>, then validate its SKILL.md and bundled CLI.
```

If the Agent already has this repository open:

```text
Install the current repository's skills/ai-news folder as a Skill named ai-news, then verify that its bundled CLI starts successfully.
```

### Copy it manually

PowerShell:

```powershell
$skillTarget = Join-Path $env:USERPROFILE ".codex\skills\ai-news"
New-Item -ItemType Directory -Force $skillTarget | Out-Null
Copy-Item -Recurse -Force .\skills\ai-news\* $skillTarget
```

Linux/macOS:

```bash
mkdir -p ~/.codex/skills/ai-news
cp -R ./skills/ai-news/. ~/.codex/skills/ai-news/
```

Start a new Agent task after installation, for example:

```text
$ai-news Incrementally archive the latest English OpenAI News articles to a specified directory.
$ai-news Archive Claude Blog and verify Markdown publication dates and filenames; include HTML only when needed.
```

On first use, the Skill lets `uv` create an isolated environment for its `scripts` directory. Its bundled configuration enables `auto_pass` for unattended Agent runs; for a real CAPTCHA, instruct the Agent to use `--no-auto-pass` and wait for human verification.

## Optional Obsidian Integration

The repository includes a prebuilt Aloud plugin and Windows launchers that let Obsidian read archived content through a local GPT-SoVITS server. This integration is independent of the `ai-news` CLI and can be ignored when text-to-speech is not needed.

### Upstream projects and model attribution

- The bundled Obsidian plugin is based on [adrianlyjak/obsidian-aloud-tts](https://github.com/adrianlyjak/obsidian-aloud-tts). GPT-SoVITS integration and ongoing development are maintained in [qch7/obsidian-aloud-tts-gpt-sovits](https://github.com/qch7/obsidian-aloud-tts-gpt-sovits).
- The local speech synthesis service is provided by [RVC-Boss/GPT-SoVITS](https://github.com/RVC-Boss/GPT-SoVITS).
- A future release is planned to include a GPT-SoVITS model shared by [Neoru](https://space.bilibili.com/3546729368520811). Its source and demonstration are available in [Bilibili video BV1nPPAekEdk](https://www.bilibili.com/video/BV1nPPAekEdk). Use and redistribution of the model must also follow the terms stated on the original release page.

### Included files

```text
obsidian/
├── plugins/aloud-tts/
│   ├── main.js
│   ├── manifest.json
│   └── styles.css
└── gpt-sovits-scripts/
    ├── start-gpt-sovits-hidden.vbs
    ├── start-gpt-sovits-hidden.ps1
    ├── stop-gpt-sovits-hidden.vbs
    └── stop-gpt-sovits-hidden.ps1
```

This Aloud build connects to GPT-SoVITS `api_v2.py`. It supports reference audio, prompt and language settings, plus GPT `.ckpt` and SoVITS `.pth` switching per Voice Profile.

### Install Aloud

Copy only `main.js`, `manifest.json`, and `styles.css` into `.obsidian/plugins/aloud-tts` inside the target vault. Never copy or commit the generated `data.json`; it may contain API keys and machine-specific paths.

```powershell
$vaultPath = (Resolve-Path .\output).Path  # Replace with the target vault
$pluginTarget = Join-Path $vaultPath ".obsidian\plugins\aloud-tts"
New-Item -ItemType Directory -Force $pluginTarget | Out-Null
Copy-Item -LiteralPath @(
  ".\obsidian\plugins\aloud-tts\main.js",
  ".\obsidian\plugins\aloud-tts\manifest.json",
  ".\obsidian\plugins\aloud-tts\styles.css"
) -Destination $pluginTarget -Force
```

Then enable **Aloud** under **Settings → Community plugins**. After an update, restart Obsidian or run `obsidian vault=<vault-name> plugin:reload id=aloud-tts`.

### Deploy the GPT-SoVITS launchers

First copy the four files from `obsidian/gpt-sovits-scripts` into the GPT-SoVITS root. The target directory must also contain `api_v2.py`, `runtime`, and `GPT_SoVITS`; do not run the launchers directly from this repository.

```powershell
$gptSoVitsRoot = "Path\to\GPT-SoVITS"
Copy-Item .\obsidian\gpt-sovits-scripts\* $gptSoVitsRoot -Force
```

- Double-click `start-gpt-sovits-hidden.vbs` to start the API silently; repeated starts do not create duplicate processes.
- Double-click `stop-gpt-sovits-hidden.vbs` to stop the API process recorded by the launcher.
- The default address is `http://127.0.0.1:9880`. The server is ready when `TEMP/api_v2_hidden.status.log` contains `Ready on http://127.0.0.1:9880`.
- Standard output, errors, and the process ID are stored in `TEMP/api_v2_hidden.out.log`, `TEMP/api_v2_hidden.err.log`, and `TEMP/api_v2_hidden.pid`.

### Configure a Voice Profile

Open **Settings → Aloud**, select or create a Voice Profile, and configure:

| Setting | Value |
| --- | --- |
| TTS Provider | `GPT-SoVITS` |
| API URL | `http://127.0.0.1:9880` |
| API Token | Leave empty for the native local server |
| GPT Weights Path | Absolute path to the GPT `.ckpt` file |
| SoVITS Weights Path | Absolute path to the SoVITS `.pth` file |
| Reference Audio Path | Absolute path to the reference audio |
| Prompt Text / Prompt Language | Matching transcript and language of the reference audio |
| Text Language | Language of the note being read |

Forward slashes work in Windows paths, for example `D:/GPT-SoVITS/GPT_SoVITS/pretrained_models/model.ckpt`. To switch models, set both weight paths on each Voice Profile. On first use of a profile, the plugin calls `/set_sovits_weights` → `/set_gpt_weights` → `/tts`; later chunks reuse the loaded models. Blank weight paths keep the models currently loaded by the server.

### Use and troubleshoot

After the status log reports `Ready`, select text in Obsidian, press `Ctrl+P`, and run **Aloud: Play selection**. The first playback may be slower while the models load.

- **Connection refused:** Inspect `TEMP/api_v2_hidden.status.log` and confirm that port 9880 is listening.
- **Model switching failed:** Verify that the `.ckpt` and `.pth` paths are visible to the GPT-SoVITS process, then inspect `TEMP/api_v2_hidden.err.log`.
- **Reference audio is missing:** Use an absolute path visible to the server and confirm that the file has not moved.
- **GPT-SoVITS is absent from settings:** Confirm that this repository's `main.js` is installed, then reload the plugin or restart Obsidian.
- **No launch window appears:** This is expected. The launcher uses `pythonw.exe`; check the status log and port 9880 instead.

## Quick start with CDP

Start a separate Edge debugging session:

```powershell
uv run ai-news "https://openai.com/news/" --start-cdp-browser --browser edge
```

Complete any required verification in the opened browser, confirm that the page renders normally, then run:

```powershell
uv run ai-news "https://openai.com/news/" --mode cdp -o output/openai-en
```

Default CDP endpoints:

- Edge: `http://127.0.0.1:9333`
- Chrome: `http://127.0.0.1:9222`

To connect to a browser you started manually:

```powershell
uv run ai-news "https://openai.com/news/" --mode cdp --cdp-url http://127.0.0.1:9222
```

## Incrementally archive OpenAI News

Recommended daily command:

```powershell
uv run ai-news "https://openai.com/news/" --mode cdp --incremental --language en -o output/openai-en
```

Incremental mode reads `saved_urls.yaml` from the output directory and skips saved URLs. It scans newest to oldest and, by default, stops expanding after three consecutive saved articles, so routine updates usually inspect only the latest pages.

Change the saved-frontier threshold:

```powershell
uv run ai-news "https://openai.com/news/" --mode cdp --incremental --incremental-stop-after-saved 5 -o output/openai-en
```

Set it to `0` for a full historical scan when auditing for omissions:

```powershell
uv run ai-news "https://openai.com/news/" --mode cdp --incremental --incremental-stop-after-saved 0 -o output/openai-en
```

If the first incremental run has no manifest, the program attempts to build one from canonical URLs in existing HTML files.

## Incrementally archive Claude Blog

```powershell
uv run ai-news "https://claude.com/blog" --mode cdp --incremental -o output/claude
```

Claude Blog uses the same saved-frontier strategy and handles “View More” automatically.

## Archive multiple OpenAI locales

Use a separate output directory for each locale so each archive has its own `saved_urls.yaml`:

```powershell
uv run ai-news "https://openai.com/news/" --mode cdp --incremental --language en -o output/openai-en
uv run ai-news "https://openai.com/news/" --mode cdp --incremental --language zh-Hans-CN -o output/openai-zh-Hans-CN
```

Extract OpenAI locale URL mappings:

```powershell
uv run oai-news-languages "https://openai.com/news/"
```

## Archive one article

```powershell
uv run ai-news "https://openai.com/index/introducing-openai-presence/" --mode cdp --single -o output/openai-en
```

Common output options:

```powershell
# Markdown-only is the default; explicitly save matching HTML as well
uv run ai-news "<article-url>" --mode cdp --single --html -o output

# Save plain text
uv run ai-news "<article-url>" --mode cdp --single --text-format txt -o output

# Keep the full body text instead of extracting the readable article
uv run ai-news "<article-url>" --mode cdp --single --raw-text -o output
```

## Batch limits and retries

```powershell
# Save at most 5 articles
uv run ai-news "https://openai.com/news/" --mode cdp --max-pages 5 -o output/openai-en

# Click Load More / View More at most twice
uv run ai-news "https://claude.com/blog" --mode cdp --load-more-clicks 2 -o output/claude

# Do not expand the overview
uv run ai-news "https://openai.com/news/" --mode cdp --no-load-more -o output/openai-en

# Retry each article up to 5 times
uv run ai-news "https://openai.com/news/" --mode cdp --retry-attempts 5 -o output/openai-en
```

Failed URLs are written to `failed_urls.txt` in the output directory by default. Retry that list with:

```powershell
uv run ai-news --mode cdp --retry-failed -o output/openai-en
```

## Maintain an existing archive

Regenerate clean Markdown from saved HTML:

```powershell
uv run ai-news --clean-existing -o output/openai-en
```

Add publication-date prefixes to existing HTML/Markdown/TXT files:

```powershell
uv run ai-news --rename-existing -o output/openai-en
```

If HTML has been deleted, the program still attempts to recover the date from Markdown. When Markdown and HTML metadata disagree, the Markdown date is authoritative. Use a glob to process only selected files:

```powershell
uv run ai-news --rename-existing --existing-pattern "openai_*.md" -o output/openai-en
uv run ai-news --clean-existing --existing-pattern "claude_*.html" -o output/claude
```

## Configuration

The repository includes a portable public example at [`config.example.yaml`](config.example.yaml). Copy it to `config.yaml` and customize it. `config.yaml` is Git-ignored so it can safely contain machine-specific output and browser-profile paths.

Common settings:

```yaml
browser_preference:
  - edge
  - chrome

output:
  dir: output
  save_html: false
  clean_text: true
  text_format: md

language: en

batch:
  saved_urls_file: saved_urls.yaml
  incremental:
    stop_after_saved: 3

auto_pass: false
```

CLI arguments temporarily override configuration values. Markdown-only output is the default; use `--html` to enable HTML or `--no-html` to override a local configuration that enables it. See `config.example.yaml` for the complete public configuration.

### `auto_pass` and verification pages

The public example defaults to `auto_pass: false`. If a page appears empty or blocked, the program asks for human intervention or exits with a non-zero status.

`auto_pass: true` is useful for unattended runs: it prints a warning and continues, but a real CAPTCHA page may also be saved as article content. Require human review with:

```powershell
uv run ai-news "<url>" --mode cdp --no-auto-pass
```

An explicit `--pause` always waits for confirmation.

## Development and validation

After changing the main package, synchronize the Skill's bundled source:

```powershell
uv run python scripts/build_skill_bundle.py
```

Run the project checks:

```powershell
uv run ruff format .
uv run ruff check .
uv run pytest
uv lock --check
uv lock --check --project skills/ai-news/scripts
uv build
```

## Privacy and limitations

- Browser profiles, `config.yaml`, archived output, and test caches are excluded by `.gitignore`; still inspect the Git staging area before publishing.
- HTML is not saved by default. When `--html` is used, rendered files may contain scripts and resource URLs from the public source page.
- Site layout changes can break URL discovery or article selectors. Validate a small run with `--max-pages 1` first.
- Follow the target site's terms, copyright requirements, and reasonable request rates.
