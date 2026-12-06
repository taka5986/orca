# orca

[![CI](https://github.com/taka5986/orca/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/taka5986/orca/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**orca** is a command-line tool for asking [Grok](https://x.ai) questions from your terminal, using the official xAI API at `https://api.x.ai/v1`.

- One-shot questions, with piped stdin appended as context
- Streaming answers when stdout is a terminal (`--no-stream` to wait, `--stream` to force)
- Interactive multi-turn chat with readline history and slash commands
- Saved sessions you can list, show, remove, and resume
- Text files (`-f`) and images (`-i`), system prompts, and named presets
- `--json`, `--raw`, and `--usage` (tokens plus an estimated cost)
- `orca models`, a TOML config file, and bash/zsh completion
- Retries on rate limits and server errors
- No third-party runtime dependencies. Python 3.10+

[中文说明](#中文说明)

## Install

With [pipx](https://pipx.pypa.io):

```bash
pipx install git+https://github.com/taka5986/orca.git@master
```

Or with [uv](https://docs.astral.sh/uv/):

```bash
uv tool install git+https://github.com/taka5986/orca.git@master
```

From a local checkout:

```bash
git clone -b master https://github.com/taka5986/orca.git
cd orca
pipx install .        # or: uv tool install .   or: pip install .
```

## API key

Create a key in the [xAI Console](https://console.x.ai). The environment variable wins:

```bash
export XAI_API_KEY="xai-..."
```

Add that line to `~/.bashrc` or `~/.zshrc`. On Windows PowerShell: `$env:XAI_API_KEY = "xai-..."`.

You can instead put `api_key = "xai-..."` in the local config file (`orca config path`). That file lives outside the repo. Do not commit a real key. `orca config show` prints where the key comes from and never prints the key itself.

## Usage

```bash
orca "What is the difference between TCP and UDP?"
orca explain the tar flags xzvf
```

Pipe context after the question. This is one-shot mode; in `orca chat`, stdin is the conversation.

```bash
git diff --staged | orca "Write a concise commit message"
cat main.py | orca "Find bugs in this code"
orca < question.txt
```

Attach text files (UTF-8, 1 MiB each, 4 MiB total) or images (JPEG, PNG, WebP, ICO, 10 MiB each):

```bash
orca -f src/orca/cli.py -f README.md "What is inconsistent here?"
orca -i diagram.png "Explain this diagram"
```

### Streaming and output

On a terminal, the answer streams as it is generated. When stdout is a pipe or a file, orca waits for the full answer so scripts get one clean write. `--stream` forces streaming; `--no-stream` turns it off.

Ctrl-C while a reply is streaming leaves the partial text on screen and exits with status 130. In `orca chat`, that partial reply stays in the transcript and the chat continues.

```bash
orca --raw "one word"          # exact model text, no added newline
orca --json "Say hi"           # full API response; implies no streaming
orca --usage "Say hi"          # token counts and an estimated price on stderr
```

`--usage` does not mix with the answer, so `orca --usage "hi" | pbcopy` still copies only the answer. The estimate uses the published xAI list prices (including the higher rate at 200k prompt tokens, and cached input tokens when the API reports them). It is not a bill. Unknown models still show the token counts.

### Interactive chat

```bash
orca chat
orca chat --system "You are a terse Linux expert."
orca chat "Let's plan a 3-day trip to Kyoto"
```

Each finished turn is saved automatically. `/save` writes it again and prints the id. readline line editing and history are used when you are on a real terminal.

| Command | Effect |
| --- | --- |
| `/help` | Show commands |
| `/new`, `/reset` | Start a new conversation (keeps the system prompt) |
| `/system TEXT` | Show or replace the system prompt |
| `/model NAME` | Show or switch the model |
| `/save` | Save the transcript and print its id |
| `/exit`, `/quit`, Ctrl-D | Leave chat |

Ctrl-C during a reply keeps the partial answer and stays in the chat.

A question that is exactly the word `chat` is the chat command. Quote it if you want to ask it: `orca "chat apps: which is best?"`. The same rule applies to a bare `models`, `sessions`, `config`, or `completion`.

### Sessions

Transcripts are JSON files in the config directory.

```bash
orca sessions list
orca sessions show last
orca sessions show 1a2b3c4d
orca sessions rm last
orca chat --resume last
orca chat --resume 1a2b3c4d "Continue from where we left off"
```

`/new` leaves the previous file on disk and starts another one. `--json` on `list` or `show` prints the stored JSON.

### Config and presets

```bash
orca config path
orca config show
```

The directory is `$ORCA_CONFIG_DIR` if set, otherwise:

| System | Directory |
| --- | --- |
| Linux and other Unix | `$XDG_CONFIG_HOME/orca` or `~/.config/orca` |
| macOS | `~/Library/Application Support/orca` |
| Windows | `%APPDATA%\orca`, or `~/.config/orca` |

`config.toml` is TOML, read with the standard library (`tomllib` on Python 3.11 and newer; Python 3.10 uses a built-in reader for the same kind of file).

```toml
model = "grok-4.7"
temperature = 0.2
system = "Be concise."

# Prefer XAI_API_KEY. A key here stays on this machine only.
# api_key = "xai-..."

[presets]
review = "You are a careful code reviewer. Lead with bugs and risks."
terse = "Answer in one short paragraph."
```

Flags override environment variables, which override the file. The built-in model is `grok-4.7`.

```bash
orca --preset review -f app.py "What should I fix first?"
orca --system "Answer in one sentence." "Why is the sky blue?"
```

`--system` wins when both `--system` and `--preset` are set.

### Models and shell completion

```bash
orca models
orca models --json
orca completion bash    # eval "$(orca completion bash)"
orca completion zsh     # eval "$(orca completion zsh)"
```

`orca models` calls `GET /v1/models`.

### Options

| Flag | Env var | Default | Description |
| --- | --- | --- | --- |
| `-m`, `--model` | `ORCA_MODEL` | config, else `grok-4.7` | Model |
| `-s`, `--system` | | config `system` | System prompt |
| `--preset` | | | Named system prompt from the config file |
| `-t`, `--temperature` | | config, else API default | Sampling temperature, 0 to 2 |
| `--max-tokens` | | API default | Limit the answer length |
| `--stream` / `--no-stream` | | stream on a TTY | Force streaming on or off |
| `-f`, `--file` | | | Attach a UTF-8 text file (repeatable) |
| `-i`, `--image` | | | Attach an image (repeatable) |
| `--resume` | | | With `chat`: session id or `last` |
| `--json` | | | Print the raw response JSON |
| `--raw` | | | Exact answer text, no added newline |
| `--usage` | | | Token usage and estimated cost on stderr |
| `--base-url` | `ORCA_BASE_URL` | `https://api.x.ai/v1` | API base URL |
| `--timeout` | | `600` | Request timeout in seconds |
| | `XAI_API_KEY` | | API key (overrides `api_key` in the config) |
| | `ORCA_CONFIG_DIR` | see above | Config, sessions, readline history |

See the [xAI models page](https://docs.x.ai/docs/models) for model names and prices.

Exit codes: `0` success, `1` API, network, or file error, `2` usage error, missing key, or bad config, `130` interrupted. Rate limits (`429`) and server errors (`5xx`), plus timeouts and connection failures, are retried up to 3 times with backoff. `Retry-After` is honored. A bad key (`401`/`403`) is not retried.

## Development

```bash
git clone -b master https://github.com/taka5986/orca.git && cd orca
python -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
pytest            # local mock HTTP only; no API key and no live network
ruff check . && ruff format --check .
```

## License

[MIT](LICENSE) © taka5986

---

## 中文说明

**orca** 是一个命令行工具，用来在终端里通过 xAI 官方 API（`https://api.x.ai/v1`）向 [Grok](https://x.ai) 提问。

- 单次提问，管道里的内容会附加在问题后面
- 输出到终端时默认流式；`--no-stream` 等完整回答，`--stream` 强制流式
- 交互式多轮对话，支持 readline 和斜杠命令
- 会话可保存、列出、查看、删除和恢复
- 可附加文本文件（`-f`）和图片（`-i`），支持系统提示词和命名预设
- `--json`、`--raw`、`--usage`（token 用量和估算费用）
- `orca models`、TOML 配置文件，以及 bash/zsh 补全
- 遇到限流和服务端错误会自动重试
- 运行时无第三方依赖，需要 Python 3.10+

### 安装

```bash
pipx install git+https://github.com/taka5986/orca.git@master
# 或者
uv tool install git+https://github.com/taka5986/orca.git@master
```

也可以克隆后安装：`git clone -b master https://github.com/taka5986/orca.git && cd orca && pipx install .`

### 设置 API Key

在 [xAI Console](https://console.x.ai) 创建 Key。环境变量优先：

```bash
export XAI_API_KEY="xai-..."
```

也可以把 `api_key = "xai-..."` 写进本机配置文件（`orca config path`）。不要把真实 Key 提交到仓库。`orca config show` 只会说明 Key 来自哪里，不会把 Key 打出来。

### 使用示例

```bash
# 单次提问。终端里会流式输出；管道或重定向时默认等完整回答
orca "TCP 和 UDP 有什么区别？"

# 管道内容附加在问题后面
cat main.py | orca "帮我找出这段代码的 bug"
git diff --staged | orca "写一条简洁的 commit message"

# 附加文本（每个 1 MiB，合计 4 MiB）和图片（jpeg/png/webp/ico，每个 10 MiB）
orca -f src/orca/cli.py "这里有什么问题？"
orca -i diagram.png "解释这张图"

# 输出模式
orca --raw "一个词"          # 原样输出，不额外加换行
orca --json "打个招呼"       # 打印 API 原始 JSON（不流式）
orca --usage "打个招呼"      # 在 stderr 显示 token 和估算费用

# 预设和系统提示词（--system 优先于 --preset）
orca --preset review -f app.py "先看什么？"
orca --system "用一句话回答。" "天空为什么是蓝色的？"

# 交互式对话（每一轮会自动保存）
orca chat
orca chat --system "你是一位耐心的 Python 老师。"
orca chat --resume last

# 会话、模型、配置、补全
orca sessions list
orca sessions show last
orca sessions rm last
orca models
orca config path
orca config show
eval "$(orca completion bash)"
```

对话里的命令：`/help` 帮助，`/new` 或 `/reset` 新开对话（保留系统提示词），`/system 文本` 查看或更换系统提示词，`/model 名称` 切换模型，`/save` 再存一次并打印 id，`/exit` 或 Ctrl-D 退出。回答过程中按 Ctrl-C 会保留已经输出的部分：单次提问直接退出（状态码 130），对话模式则留在会话里。

### 配置文件

```bash
orca config path
```

目录优先级：`ORCA_CONFIG_DIR`，否则 Linux 为 `$XDG_CONFIG_HOME/orca` 或 `~/.config/orca`，macOS 为 `~/Library/Application Support/orca`，Windows 为 `%APPDATA%\orca`（没有则用 `~/.config/orca`）。

`config.toml` 是 TOML。Python 3.11+ 用标准库 `tomllib` 读取，Python 3.10 用内置的兼容解析器。

```toml
model = "grok-4.7"
temperature = 0.2

# 更建议用环境变量 XAI_API_KEY。
# api_key = "xai-..."

[presets]
review = "你是一位谨慎的代码审阅者，先说 bug 和风险。"
terse = "用一段短文回答。"
```

命令行参数优先于环境变量，环境变量优先于配置文件。未设置模型时默认是 `grok-4.7`。

### 环境变量

| 变量 | 说明 |
| --- | --- |
| `XAI_API_KEY` | API Key（优先于配置文件里的 `api_key`） |
| `ORCA_MODEL` | 默认模型（否则用配置文件，再否则 `grok-4.7`） |
| `ORCA_BASE_URL` | API 地址（默认 `https://api.x.ai/v1`） |
| `ORCA_CONFIG_DIR` | 配置、会话和 readline 历史的目录 |

退出码：`0` 成功，`1` API、网络或文件错误，`2` 用法错误、缺少 Key 或配置无效，`130` 被中断。`429` 和 `5xx`，以及超时、连接失败，最多重试 3 次，并遵守 `Retry-After`。`401`/`403` 不会重试。

`--usage` 的费用按 xAI 公布的文本模型价格估算（prompt 达到 20 万 token 时用更贵的一档；如果 API 返回了缓存 token，缓存部分按缓存价计算）。这不是账单。

### 许可证

[MIT](LICENSE) © taka5986
