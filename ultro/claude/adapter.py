"""Adaptador do Claude Code (`claude -p`) para o executor de tarefas (runner.py).

Decisões:
- usa o login do Claude Code que já está na máquina. As variáveis de chave (ANTHROPIC_*, OPENROUTER_*) saem do
  ambiente do processo: com ANTHROPIC_API_KEY presente o `-p` cobraria pela chave, não pelo login, e o Claude Code
  não tem por que ver a chave do OpenRouter;
- só leitura: `Edit`, `Write` e `NotebookEdit` são proibidos e `--permission-prompts none` faz tudo que pediria
  aprovação ser negado na hora (verificado: um `touch` não executa e a tarefa não trava). Comandos de leitura
  simples (`echo`, `ls`...) o próprio Claude Code já libera; o que gravar, não. Ferramentas a mais vêm da lista de cada
  pedido em claude.txt;
- `--setting-sources user`: carrega as skills e o CLAUDE.md do usuário (é onde ficam), sem ler configuração de projeto;
- `--no-session-persistence`: o conteúdo do que ele leu não vira sessão gravada em disco;
- o texto sai em português, curto e falável (regras em VOICE_RULES).
"""

from __future__ import annotations

import json
import os
import uuid
from urllib.parse import urlparse

from ultro.claude.runner import Event
from ultro.core.redact import redact

DEFAULT_TOOLS = ("Skill", "Read", "Glob", "Grep")
DENIED_TOOLS = ("Edit", "Write", "NotebookEdit")
STRIPPED_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN")
VOICE_RULES = (
    "Sua resposta será lida em voz alta por um assistente de voz. Responda em português do Brasil, em frases curtas e "
    "naturais, sem markdown, tabelas, listas numeradas nem códigos longos. Diga só o essencial. Só leitura: não grave, "
    "não altere nem execute nada que modifique arquivos, bancos ou sistemas. Se faltar autenticação, diga isso em uma "
    "frase e pare: não tente fazer login."
)
# Pedido livre (texto da fala): sem Bash e sem ler segredos. Verificado no `claude -p` 2.1.355: o padrão precisa ser
# `Read(//caminho/absoluto/**)` (com `//`; `/x` é relativo à pasta de trabalho) e vale também para Glob e Grep.
SENSITIVE_DIRS = (".ssh", ".gnupg", ".aws", ".kube", ".docker", ".config/gh", ".config/app", ".config/Nextcloud",
                  ".local/share/keyrings", ".mozilla", ".config/google-chrome", ".config/chromium", ".claude/projects",
                  ".claude/session-env", ".cache/ultro/claude")
SENSITIVE_FILES = (".netrc", ".pgpass", ".git-credentials", ".claude/.credentials.json", ".claude.json",
                   ".claude/history.jsonl", ".bash_history", ".zsh_history", ".python_history")
SENSITIVE_GLOBS = ("**/.env", "**/.env.*", "**/*.pem", "**/*.key", "**/*.p12", "**/*.pfx", "**/id_rsa*", "**/id_ed25519*",
                   "**/id_ecdsa*", "**/*.kdbx", "**/voiceid.json", "**/ultro.log*")
SENSITIVE_ROOT_DIRS, SENSITIVE_ROOT_FILES = ("/etc/ssh", "/root"), ("/etc/shadow", "/etc/gshadow", "/etc/sudoers")
LOCKED_TOOLS = ("Skill", "Read", "Glob", "Grep")
STEP_NAMES = {  # ferramenta -> o que dizer em "como está?"
    "Skill": "rodando uma skill", "Bash": "rodando um comando", "Read": "lendo arquivos", "Grep": "procurando em arquivos",
    "Glob": "procurando em arquivos", "WebFetch": "lendo uma página", "WebSearch": "pesquisando na internet",
    "Task": "chamando um subagente",
}


class ClaudeCode:
    def __init__(self, model: str = "sonnet", budget: str = "1.00", binary: str = "claude") -> None:
        self.model, self.budget, self.binary = model, budget, binary

    def command(self, prompt: str, tools: tuple[str, ...], locked: bool = False, session: str | None = None,
                resume: bool = False) -> list[str]:
        allowed = ",".join(dict.fromkeys(LOCKED_TOOLS if locked else (*DEFAULT_TOOLS, *tools)))
        denied = (*DENIED_TOOLS, "Bash", *sensitive_rules()) if locked else DENIED_TOOLS
        return [
            self.binary, "-p", prompt,
            "--output-format", "stream-json", "--verbose",
            *(["--resume", session] if session and resume else ["--session-id", session] if session else ["--no-session-persistence"]),
            "--permission-prompts", "none",
            "--setting-sources", "user",
            "--allowedTools", allowed, "--disallowedTools", ",".join(denied),
            "--max-budget-usd", self.budget, "--model", self.model,
            "--append-system-prompt", VOICE_RULES,
        ]

    def env(self, base: dict[str, str]) -> dict[str, str]:
        return {k: v for k, v in base.items() if k not in STRIPPED_ENV and not k.startswith(("OPENROUTER_", "ULTRO_"))}

    def parse(self, line: str) -> Event | None:
        try:
            data = json.loads(line)
        except ValueError:
            return None
        if not isinstance(data, dict):
            return None
        kind = data.get("type")
        if kind == "assistant":
            for block in (data.get("message") or {}).get("content") or []:
                if block.get("type") == "tool_use":
                    name = str(block.get("name", ""))
                    return Event("step", STEP_NAMES.get(name, "usando uma ferramenta"), detail=describe(name, block.get("input")))
                if block.get("type") == "text":
                    return Event("step", "escrevendo a resposta", detail="· escrevendo a resposta")
        elif kind == "result":
            cost = data.get("total_cost_usd")
            return Event("result", str(data.get("result") or ""), error=bool(data.get("is_error")),
                         cost=float(cost) if isinstance(cost, (int, float)) else None)
        return None


def forget_session(session: str, home: str | None = None) -> int:
    """Apaga do disco a sessão de uma conversa (o `--resume` a grava em ~/.claude/projects/<pasta>/<id>.jsonl). Só o
    arquivo daquele id (UUID validado), um por um: nada de apagar pasta ou usar curinga."""
    try:
        uuid.UUID(session)
    except ValueError:
        return 0
    base = os.path.join(home if home is not None else os.path.expanduser("~"), ".claude", "projects")
    removed = 0
    try:
        folders = [os.path.join(base, name) for name in os.listdir(base)]
    except OSError:
        return 0
    for folder in folders:
        path = os.path.join(folder, f"{session}.jsonl")
        if os.path.isfile(path):
            try:
                os.remove(path)
                removed += 1
            except OSError:
                pass
    return removed


def sensitive_rules(home: str | None = None) -> tuple[str, ...]:
    """Regras de negação de leitura dos pedidos livres: chaves, tokens, senhas, `.env`, biometria, histórico, logs."""
    base = (home if home is not None else os.path.expanduser("~")).rstrip("/")
    root = base.lstrip("/")
    rules = [f"Read(//{root}/{item}/**)" for item in SENSITIVE_DIRS]
    rules += [f"Read(//{root}/{item})" for item in SENSITIVE_FILES]
    rules += [f"Read({item})" for item in SENSITIVE_GLOBS]
    rules += [f"Read(//{item.lstrip('/')}/**)" for item in SENSITIVE_ROOT_DIRS]
    rules += [f"Read(//{item.lstrip('/')})" for item in SENSITIVE_ROOT_FILES]
    return tuple(rules)


def describe(name: str, tool_input) -> str:
    """Linha curta do que a ferramenta está fazendo, como num terminal. Mostra o QUE roda, nunca o que ela leu: a saída
    das ferramentas (dados de tarefas, arquivos) não passa por aqui. Comandos passam por redact (tokens, CPF)."""
    data = tool_input if isinstance(tool_input, dict) else {}
    if name == "Bash":
        command = " ".join(str(data.get("command", "")).split())
        return "$ " + _short(redact(command), 90)
    if name == "Skill":
        return "◆ skill " + _short(str(data.get("skill", "")), 60)
    if name == "Read":
        return "· lendo " + _short(os.path.basename(str(data.get("file_path", ""))), 60)
    if name in ("Grep", "Glob"):
        return "· procurando em arquivos"
    if name in ("WebFetch", "WebSearch"):
        host = urlparse(str(data.get("url", ""))).hostname
        return "· lendo " + host if host else "· pesquisando na internet"
    return "· " + STEP_NAMES.get(name, "usando uma ferramenta")


def _short(text: str, limit: int) -> str:
    text = "".join(ch for ch in text if ch.isprintable())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def expand_tools(items: list[str]) -> tuple[str, ...]:
    """Aceita `~` nos padrões de ferramenta (ex.: Bash(~/bin/x *)): o Claude Code espera o caminho completo."""
    return tuple(item.replace("~/", os.path.expanduser("~") + "/") for item in items if item)
