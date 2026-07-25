# AI News Vault

[English](README-en.md)

通过真实浏览器将 [OpenAI News](https://openai.com/news/) 和 [Claude Blog](https://claude.com/blog) 归档为干净、带发布时间、适合 Obsidian 阅读的 Markdown。默认只保存 Markdown，需要时可通过 `--html` 同时保留浏览器渲染后的 HTML。

项目同时提供：

- `ai-news` / `oai-news` 命令行工具；
- 可独立复制安装的 Codex/Agent Skill：`skills/ai-news`；
- 可选的 Obsidian 朗读集成：Aloud + 本地 GPT-SoVITS。

## 主要功能

- 自动识别 OpenAI News 和 Claude Blog 总览页；
- 自动展开 OpenAI 的 “Load More” 和 Claude 的 “View More”；
- 增量保存，并在到达已保存内容时提前停止，避免每次扫描全部历史文章；
- 默认输出 `YYYY-MM-DD_站点_标题.md`，传入 `--html` 可同时保存同名 HTML；
- 清理导航、按钮、分享控件和页脚，保留标题、列表、引用、链接与代码块；
- 支持 OpenAI 多语言 URL，并隔离不同语言的保存清单；
- 支持失败重试、从 HTML 重新生成 Markdown、从 Markdown 日期修复旧文件名；
- 支持 CDP、持久化浏览器和无头浏览器三种模式。

### 项目来源与模型说明

- 本项目附带的 Obsidian 插件基于 [adrianlyjak/obsidian-aloud-tts](https://github.com/adrianlyjak/obsidian-aloud-tts) 开发，GPT-SoVITS 适配及后续开发位于 [qch7/obsidian-aloud-tts-gpt-sovits](https://github.com/qch7/obsidian-aloud-tts-gpt-sovits)。
- 本地语音合成服务使用 [RVC-Boss/GPT-SoVITS](https://github.com/RVC-Boss/GPT-SoVITS)。
- 计划在后续 Release 中附带一个 [Neoru](https://space.bilibili.com/3546729368520811) 的 GPT-SoVITS 模型，模型来源及演示见 [哔哩哔哩视频 BV1nPPAekEdk](https://www.bilibili.com/video/BV1nPPAekEdk)。模型的使用与再分发请同时遵守原发布页的说明和授权要求。

![Codex 使用 AI News Vault 归档新闻](docs/screenshots/ai-news-codex.png)
![Obsidian 使用 Aloud 朗读归档内容](docs/screenshots/obsidian.png)

## 环境要求

- Python 3.10–3.12；
- [uv](https://docs.astral.sh/uv/)；
- 推荐 Windows + Edge/Chrome。内置 `--start-cdp-browser` 当前会自动查找 Windows 上的 Edge/Chrome；其他系统可手动启动带远程调试端口的 Chromium 浏览器，再通过 `--cdp-url` 连接。

## 从源码安装

```powershell
git clone <repository-url>
cd <repo>
uv sync
Copy-Item config.example.yaml config.yaml
```

查看命令：

```powershell
uv run ai-news --help
```

CDP 模式使用现有 Edge/Chrome，不要求 Playwright 下载浏览器。只有使用 `persistent` 或 `launch` 模式时才需要：

```powershell
uv run playwright install chromium
```

### 可选：安装为全局 CLI

```powershell
uv tool install .
ai-news --help
```

全局安装后可将下文的 `uv run ai-news` 简写为 `ai-news`。`oai-news` 是兼容旧用法的同功能别名，`oai-news-languages` 用于提取 OpenAI 语言 URL 映射。

## 安装 Agent Skill

`skills/ai-news` 是一个独立、可直接复制的 Skill 包，包含 `SKILL.md`、Agent 元数据、便携配置和完整 CLI 源码，不依赖仓库中的测试目录。

### 让 Agent 自行安装

可以直接对支持 Skill 安装的 Codex/Agent 说：

```text
请使用 skill-installer，从 https://github.com/qch7/ai-news-vault 的 skills/ai-news 目录安装 ai-news Skill，并验证安装后的 SKILL.md 和内置 CLI。
```

如果 Agent 当前已经打开本仓库：

```text
请把当前仓库的 skills/ai-news 文件夹安装为名为 ai-news 的 Skill，并验证它可以启动内置 CLI。
```
![Codex 安装并验证 ai-news Skill](docs/screenshots/ai-news-codex-setup.png)

### 手动复制

PowerShell：

```powershell
$skillTarget = Join-Path $env:USERPROFILE ".codex\skills\ai-news"
New-Item -ItemType Directory -Force $skillTarget | Out-Null
Copy-Item -Recurse -Force .\skills\ai-news\* $skillTarget
```

Linux/macOS：

```bash
mkdir -p ~/.codex/skills/ai-news
cp -R ./skills/ai-news/. ~/.codex/skills/ai-news/
```

安装后新建一个 Agent 任务，例如：

```text
$ai-news 增量保存最新的 OpenAI News 英文文章到指定目录
$ai-news 保存 Claude Blog，并检查 Markdown 的发布时间和文件名；仅在需要时同时保存 HTML
```

Skill 第一次运行时会通过 `uv` 为其 `scripts` 目录创建独立环境。Skill 配置默认开启 `auto_pass` 以便 Agent 无人值守运行；遇到真实验证码时应要求 Agent 使用 `--no-auto-pass` 并等待人工验证。

## Obsidian 集成（可选）

仓库附带一个已构建的 Aloud 插件和一组 Windows 启停脚本，可让 Obsidian 通过本地 GPT-SoVITS 朗读归档内容。该集成独立于 `ai-news` 命令行工具，不使用朗读功能时可以忽略本节。


### 包含内容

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

此版本的 Aloud 对接 GPT-SoVITS `api_v2.py`，支持配置参考音频、提示文本和语言，并可按 Voice Profile 切换 GPT `.ckpt` 与 SoVITS `.pth` 权重。

### 安装 Aloud

只将 `main.js`、`manifest.json` 和 `styles.css` 复制到目标 Vault 的 `.obsidian/plugins/aloud-tts`。不要复制或提交插件生成的 `data.json`，其中可能包含 API Key 和本机路径。
![Obsidian Aloud 插件目录](docs/screenshots/obsidian-plugin-setup.png)

```powershell
$vaultPath = (Resolve-Path .\output).Path  # 替换为目标 Vault
$pluginTarget = Join-Path $vaultPath ".obsidian\plugins\aloud-tts"
New-Item -ItemType Directory -Force $pluginTarget | Out-Null
Copy-Item -LiteralPath @(
  ".\obsidian\plugins\aloud-tts\main.js",
  ".\obsidian\plugins\aloud-tts\manifest.json",
  ".\obsidian\plugins\aloud-tts\styles.css"
) -Destination $pluginTarget -Force
```

随后在 Obsidian 的 **设置 → 第三方插件** 中启用 **Aloud**。更新插件后可重启 Obsidian，或执行 `obsidian vault=<vault-name> plugin:reload id=aloud-tts`。

### 部署 GPT-SoVITS 启停脚本

先将 `obsidian/gpt-sovits-scripts` 中的四个脚本复制到 GPT-SoVITS 根目录。目标目录必须同时包含 `api_v2.py`、`runtime` 和 `GPT_SoVITS`；不要直接在本仓库中运行这些脚本。

```powershell
$gptSoVitsRoot = "Path\to\GPT-SoVITS"
Copy-Item .\obsidian\gpt-sovits-scripts\* $gptSoVitsRoot -Force
```

- 双击 `start-gpt-sovits-hidden.vbs` 静默启动 API；重复启动不会创建重复进程。
- 双击 `stop-gpt-sovits-hidden.vbs` 停止脚本记录的 API 进程。
- 默认地址为 `http://127.0.0.1:9880`；`TEMP/api_v2_hidden.status.log` 出现 `Ready on http://127.0.0.1:9880` 即表示就绪。
- 标准输出、错误日志和进程号分别保存在 `TEMP/api_v2_hidden.out.log`、`TEMP/api_v2_hidden.err.log` 和 `TEMP/api_v2_hidden.pid`。

### 配置 Voice Profile

![Obsidian Aloud GPT-SoVITS Voice Profile 配置](docs/screenshots/obsidian-plugin.png)

进入 **设置 → Aloud**，选择或新建 Voice Profile，然后配置：

| 配置项 | 填写内容 |
| --- | --- |
| TTS Provider | `GPT-SoVITS` |
| API URL | `http://127.0.0.1:9880` |
| API Token | 原生本地服务留空 |
| GPT Weights Path | GPT `.ckpt` 的绝对路径 |
| SoVITS Weights Path | SoVITS `.pth` 的绝对路径 |
| Reference Audio Path | 参考音频的绝对路径 |
| Prompt Text / Prompt Language | 与参考音频一致的转写及其语言 |
| Text Language | 待朗读笔记的语言 |

Windows 路径可以使用正斜杠，例如 `D:/GPT-SoVITS/GPT_SoVITS/pretrained_models/model.ckpt`。需要切换模型时，为每个 Voice Profile 同时填写 GPT 和 SoVITS 权重；首次使用该 Profile 时，插件依次调用 `/set_sovits_weights` → `/set_gpt_weights` → `/tts`，后续文本块复用已加载的模型。权重路径留空时沿用服务器当前模型。

### 使用与排错

确认状态日志显示 `Ready` 后，在 Obsidian 中选中文本，按 `Ctrl+P` 并执行 **Aloud: Play selection**。首次朗读可能因模型加载而稍慢。

- **连接被拒绝**：检查 `TEMP/api_v2_hidden.status.log`，并确认 9880 端口正在监听。
- **模型切换失败**：确认 `.ckpt`、`.pth` 路径对 GPT-SoVITS 进程可见，并查看 `TEMP/api_v2_hidden.err.log`。
- **参考音频不存在**：使用服务器可见的绝对路径，并确认文件未被移动。
- **设置中没有 GPT-SoVITS**：确认安装的是本仓库的 `main.js`，然后重载插件或重启 Obsidian。
- **没有弹出启动窗口**：这是预期行为；脚本通过 `pythonw.exe` 静默运行，请以状态日志和 9880 端口为准。

## 快速开始：CDP 模式

先启动一个独立的 Edge 调试会话：

```powershell
uv run ai-news "https://openai.com/news/" --start-cdp-browser --browser edge
```

在打开的浏览器中完成必要的验证，确认页面正常显示，再运行：

```powershell
uv run ai-news "https://openai.com/news/" --mode cdp -o output/openai-en
```

默认 CDP 地址为：

- Edge：`http://127.0.0.1:9333`
- Chrome：`http://127.0.0.1:9222`

也可以连接手动启动的浏览器：

```powershell
uv run ai-news "https://openai.com/news/" --mode cdp --cdp-url http://127.0.0.1:9222
```

## 增量保存 OpenAI News

日常更新推荐使用：

```powershell
uv run ai-news "https://openai.com/news/" --mode cdp --incremental --language en -o output/openai-en
```

增量模式会读取输出目录中的 `saved_urls.yaml`，跳过已保存 URL。列表按最新到最旧扫描，默认连续遇到 3 篇已保存文章后停止继续展开，因此通常只需检查最新几页。

调整停止阈值：

```powershell
uv run ai-news "https://openai.com/news/" --mode cdp --incremental --incremental-stop-after-saved 5 -o output/openai-en
```

设为 `0` 会扫描完整历史列表，适合排查遗漏：

```powershell
uv run ai-news "https://openai.com/news/" --mode cdp --incremental --incremental-stop-after-saved 0 -o output/openai-en
```

首次增量运行没有清单时，程序会尝试从已有 HTML 的 canonical URL 建立清单。

## 增量保存 Claude Blog

```powershell
uv run ai-news "https://claude.com/blog" --mode cdp --incremental -o output/claude
```

Claude Blog 使用相同的增量提前停止策略，并会自动处理 “View More”。

## OpenAI 多语言保存

不同语言必须使用不同输出目录，让每个目录拥有独立的 `saved_urls.yaml`：

```powershell
uv run ai-news "https://openai.com/news/" --mode cdp --incremental --language en -o output/openai-en
uv run ai-news "https://openai.com/news/" --mode cdp --incremental --language zh-Hans-CN -o output/openai-zh-Hans-CN
```

提取 OpenAI 语言 URL 映射：

```powershell
uv run oai-news-languages "https://openai.com/news/"
```

## 保存单篇文章

```powershell
uv run ai-news "https://openai.com/index/introducing-openai-presence/" --mode cdp --single -o output/openai-en
```

常用输出选项：

```powershell
# 默认只保存 Markdown；显式同时保存 HTML
uv run ai-news "<article-url>" --mode cdp --single --html -o output

# 保存纯文本
uv run ai-news "<article-url>" --mode cdp --single --text-format txt -o output

# 保留整页 body 文本，不做正文净化
uv run ai-news "<article-url>" --mode cdp --single --raw-text -o output
```

## 批量控制与失败重试

```powershell
# 最多保存 5 篇
uv run ai-news "https://openai.com/news/" --mode cdp --max-pages 5 -o output/openai-en

# 最多点击 2 次 Load More / View More
uv run ai-news "https://claude.com/blog" --mode cdp --load-more-clicks 2 -o output/claude

# 不展开更多内容
uv run ai-news "https://openai.com/news/" --mode cdp --no-load-more -o output/openai-en

# 每篇最多重试 5 次
uv run ai-news "https://openai.com/news/" --mode cdp --retry-attempts 5 -o output/openai-en
```

失败 URL 默认写入输出目录的 `failed_urls.txt`。重新处理失败列表：

```powershell
uv run ai-news --mode cdp --retry-failed -o output/openai-en
```

## 维护已有归档

从已有 HTML 重新生成干净 Markdown：

```powershell
uv run ai-news --clean-existing -o output/openai-en
```

根据发布时间给已有 HTML/Markdown/TXT 补上日期前缀：

```powershell
uv run ai-news --rename-existing -o output/openai-en
```

即使 HTML 已删除，也会尝试从 Markdown 顶部的日期恢复。Markdown 日期与 HTML 元数据不一致时，以 Markdown 日期为准。可使用 glob 只处理部分文件：

```powershell
uv run ai-news --rename-existing --existing-pattern "openai_*.md" -o output/openai-en
uv run ai-news --clean-existing --existing-pattern "claude_*.html" -o output/claude
```

## 配置

仓库提供可公开、可移植的 [`config.example.yaml`](config.example.yaml)。复制为 `config.yaml` 后按需修改；`config.yaml` 已被 Git 忽略，适合保存本机输出路径和浏览器 profile 配置。

常用配置：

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

CLI 参数会临时覆盖配置。默认只保存 Markdown；使用 `--html` 开启 HTML，或用 `--no-html` 覆盖已开启 HTML 的本机配置。完整配置项请直接查看 `config.example.yaml`。

### `auto_pass` 与验证页面

`auto_pass: false` 是公开示例的安全默认值。程序疑似遇到空白页或拦截页时，会要求人工处理或返回非零退出码。

`auto_pass: true` 适合无人值守任务：它只打印警告并继续保存，但真实验证码页面也可能被当作正文保存。需要人工确认时请使用：

```powershell
uv run ai-news "<url>" --mode cdp --no-auto-pass
```

显式传入 `--pause` 时始终等待人工确认。

## 开发与验证

修改主程序后，同步独立 Skill 内置源码：

```powershell
uv run python scripts/build_skill_bundle.py
```

运行质量检查：

```powershell
uv run ruff format .
uv run ruff check .
uv run pytest
uv lock --check
uv lock --check --project skills/ai-news/scripts
uv build
```

## 隐私与限制

- 浏览器 profile、`config.yaml`、输出文章和测试缓存已在 `.gitignore` 中排除；提交前仍建议检查 Git 暂存区。
- 默认不会保存 HTML。使用 `--html` 后，渲染结果可能包含站点公开页面中的脚本和资源地址。
- 网页结构变化可能导致链接发现或正文选择器失效，请先用 `--max-pages 1` 小范围验证。
- 请遵守目标网站的服务条款、版权要求和合理访问频率。
