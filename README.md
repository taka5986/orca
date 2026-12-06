# orca

[![CI](https://github.com/taka5986/orca/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/taka5986/orca/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**orca** is a small command-line tool for asking [Grok](https://x.ai) questions from your terminal, using the official xAI API.

- One-shot questions: `orca "question"`
- Pipe in files or command output: `cat notes.md | orca "summarize"`
- Streams answers token by token (or `--no-stream`)
- Interactive multi-turn chat: `orca chat`
- `--system`, `--model`, `--temperature`, `--max-tokens`
- Zero runtime dependencies (Python standard library only), Python 3.10+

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

## API key setup

orca reads your key from the `XAI_API_KEY` environment variable. Create a key in the [xAI Console](https://console.x.ai), then:

```bash
export XAI_API_KEY="xai-..."
```

Add that line to `~/.bashrc`, `~/.zshrc`, or your shell's profile to keep it across sessions. On Windows PowerShell: `$env:XAI_API_KEY = "xai-..."`.

Never commit your key. orca never stores it anywhere.

## Usage

Ask a question (the answer streams as it is generated):

```bash
orca "What is the difference between TCP and UDP?"
```

Quotes are optional for simple questions:

```bash
orca explain the tar command flags xzvf
```

Pipe in context. Piped stdin is appended after your question:

```bash
cat main.py | orca "Find bugs in this code"
git diff --staged | orca "Write a concise commit message"
curl -s https://example.com | orca "What is this page about?"
orca < question.txt
```

Steer the answer:

```bash
orca --system "Answer in one sentence." "Why is the sky blue?"
orca --temperature 0.2 "Give me a regex for ISO 8601 dates"
orca --model grok-4.7 --max-tokens 200 "Tell me a short story"
orca --no-stream "Wait for the full answer, then print it"
```

### Interactive chat

```bash
orca chat
orca chat --system "You are a patient Rust tutor."
orca chat "Let's plan a 3-day trip to Kyoto"   # opens chat with a first message
```

The conversation history is kept for the whole session. Commands inside chat:

| Command | Effect |
| --- | --- |
| `/help` | Show commands |
| `/reset` | Forget the conversation (keeps `--system`) |
| `/model NAME` | Switch model mid-conversation |
| `/exit`, `/quit`, Ctrl-D | Leave chat |

Ctrl-C while an answer is streaming cancels that answer and keeps you in the chat.

To ask a question that literally starts with the word "chat", quote it: `orca "chat apps: which is best?"`.

### Options and environment variables

| Flag | Env var | Default | Description |
| --- | --- | --- | --- |
| `-m`, `--model` | `ORCA_MODEL` | `grok-4.7` | Model to use |
| `-s`, `--system` | | | System prompt |
| `-t`, `--temperature` | | API default | Sampling temperature, 0 to 2 |
| `--max-tokens` | | API default | Limit the answer length |
| `--no-stream` | | streaming on | Print the answer only once it is complete |
| `--base-url` | `ORCA_BASE_URL` | `https://api.x.ai/v1` | API base URL (any OpenAI-compatible endpoint) |
| `--timeout` | | `600` | Request timeout in seconds |
| | `XAI_API_KEY` | | Your xAI API key (required) |

Flags override environment variables. See the [xAI models page](https://docs.x.ai/docs/models) for available model names.

Exit codes: `0` success, `1` API or request error, `2` usage error or missing API key, `130` interrupted.

## Development

```bash
git clone -b master https://github.com/taka5986/orca.git && cd orca
python -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
pytest            # tests use a local mock HTTP server, no API key needed
ruff check . && ruff format --check .
```

## License

[MIT](LICENSE) © taka5986

---

## 中文说明

**orca** 是一个小巧的命令行工具，让你在终端里直接向 [Grok](https://x.ai)（xAI 官方 API）提问。

- 单次提问：`orca "问题"`
- 支持管道输入：`cat notes.md | orca "总结一下"`
- 默认流式输出（可用 `--no-stream` 关闭）
- 交互式多轮对话：`orca chat`
- 支持 `--system`、`--model`、`--temperature`、`--max-tokens`
- 无第三方运行时依赖，只需 Python 3.10+

### 安装

```bash
pipx install git+https://github.com/taka5986/orca.git@master
# 或者
uv tool install git+https://github.com/taka5986/orca.git@master
```

也可以克隆后在本地安装：`git clone -b master https://github.com/taka5986/orca.git && cd orca && pipx install .`

### 设置 API Key

在 [xAI Console](https://console.x.ai) 创建 API Key，然后设置环境变量：

```bash
export XAI_API_KEY="xai-..."
```

可以把这一行写进 `~/.bashrc` 或 `~/.zshrc` 以便长期生效。请不要把 Key 提交到代码仓库。

### 使用示例

```bash
# 单次提问（流式输出）
orca "TCP 和 UDP 有什么区别？"

# 管道输入：标准输入的内容会附加在问题后面
cat main.py | orca "帮我找出这段代码的 bug"
git diff --staged | orca "写一条简洁的 commit message"

# 系统提示词、模型、温度
orca --system "用一句话回答。" "天空为什么是蓝色的？"
orca --model grok-4.7 --temperature 0.2 "给我一个匹配 ISO 8601 日期的正则"

# 关闭流式输出，等完整回答后一次性打印
orca --no-stream "你好"

# 交互式对话（会保留上下文）
orca chat
orca chat --system "你是一位耐心的 Python 老师。"
```

在对话模式中：`/help` 查看命令，`/reset` 清空对话历史，`/model 名称` 切换模型，`/exit` 或 Ctrl-D 退出。回答过程中按 Ctrl-C 可以取消当前回答。

### 环境变量

| 变量 | 说明 |
| --- | --- |
| `XAI_API_KEY` | xAI API Key（必填） |
| `ORCA_MODEL` | 默认模型（默认 `grok-4.7`） |
| `ORCA_BASE_URL` | API 地址（默认 `https://api.x.ai/v1`） |

命令行参数优先于环境变量。

### 许可证

[MIT](LICENSE) © taka5986
