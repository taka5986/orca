# Changelog

## 0.2.0 - 2026-12-06

### Added

- Interactive chat slash commands `/new`, `/system`, and `/save`, plus readline history on a real terminal.
- Saved sessions as JSON under the config directory (`orca sessions list|show|rm`, `orca chat --resume <id|last>`). Chat writes the transcript after each turn.
- Config file `config.toml` (stdlib `tomllib`, with a built-in reader on Python 3.10) for the default model, temperature, system prompt, named presets, and an optional local API key. `orca config path` and `orca config show`.
- `-f`/`--file` for UTF-8 text and `-i`/`--image` for JPEG, PNG, WebP, and ICO, with size limits.
- `--json`, `--raw`, and `--usage`. Usage includes an estimated cost from the published xAI text-model prices.
- `orca models` (`GET /v1/models`) and `orca completion bash|zsh`.
- Retries with backoff for HTTP 429 and 5xx, timeouts, and connection failures. `Retry-After` is honored.

### Changed

- Answers stream by default only when stdout is a terminal. `--stream` forces streaming; `--no-stream` still waits for the full reply.
- Ctrl-C during a reply keeps the partial text. In chat it stays in the transcript; a one-shot question exits 130.
- The API key may also be read from the untracked config file. `XAI_API_KEY` still wins. A missing key exits 2.
