"""Shell completion scripts printed by `orca completion`."""

from __future__ import annotations

BASH = r"""# orca bash completion. Enable with: eval "$(orca completion bash)"
_orca_complete() {
  local cur prev
  COMPREPLY=()
  cur="${COMP_WORDS[COMP_CWORD]}"
  prev="${COMP_WORDS[COMP_CWORD-1]}"
  case "$prev" in
    -m|--model)
      COMPREPLY=($(compgen -W "grok-4.7 grok-4.6 grok-4.5 grok-4.3" -- "$cur"))
      return
      ;;
    -f|--file|-i|--image)
      COMPREPLY=($(compgen -f -- "$cur"))
      return
      ;;
    --resume)
      COMPREPLY=($(compgen -W "last" -- "$cur"))
      return
      ;;
    --preset|--system|--base-url|--timeout|--max-tokens|--temperature|-t|-s)
      return
      ;;
  esac
  if [[ "$cur" == -* ]]; then
    COMPREPLY=($(compgen -W "--model --system --temperature --max-tokens --stream \
--no-stream --file --image --preset --resume --json --raw --usage \
--base-url --timeout --help --version" -- "$cur"))
    return
  fi
  COMPREPLY=($(compgen -W "chat sessions models config completion" -- "$cur"))
}
complete -o default -F _orca_complete orca
"""

ZSH = r"""# orca zsh completion. Enable with: eval "$(orca completion zsh)"
#compdef orca
_orca() {
  local -a commands flags models
  commands=(
    'chat:interactive multi-turn conversation'
    'sessions:list, show, or remove saved conversations'
    'models:list models from the API'
    'config:show the config path or contents'
    'completion:print a shell completion script'
  )
  flags=(
    '--model[model name]:model:(grok-4.7 grok-4.6 grok-4.5 grok-4.3)'
    '--system[system prompt]:prompt:'
    '--temperature[sampling temperature]:temperature:'
    '--max-tokens[maximum tokens to generate]:tokens:'
    '--stream[force streaming]'
    '--no-stream[wait for the full answer]'
    '--file[attach a text file]:file:_files'
    '--image[attach an image]:image:_files'
    '--preset[named system prompt from config]:preset:'
    '--resume[resume a saved session]:session:(last)'
    '--json[print the raw API response]'
    '--raw[print the answer with no extra formatting]'
    '--usage[print token usage and estimated cost]'
    '--base-url[API base URL]:url:'
    '--timeout[request timeout in seconds]:seconds:'
    '--help[show help]'
    '--version[show version]'
  )
  _arguments -s -S : \
    '1:command:->cmd' \
    '*::arg:->args' && return
  case $state in
    cmd) _describe 'command' commands ;;
    args) _arguments -s $flags ;;
  esac
}
compdef _orca orca 2>/dev/null || true
"""

SCRIPTS = {"bash": BASH, "zsh": ZSH}
