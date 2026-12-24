"""Extra opcional: o Claude Code trabalhando em segundo plano enquanto você conversa com o Ultro.

Ligar: ULTRO_CLAUDE=on no .env (ver README, seção "Extra: Claude Code"). Tudo aqui é independente do resto:
- runner.py: executor genérico de tarefas externas (não conhece o Claude);
- adapter.py: como chamar o `claude -p` e entender a saída dele;
- router.py: as frases por voz e o texto falado.

O resto do Ultro só vê `from_env()`, que devolve um `ClaudeJobs` (ou None se desligado).
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Callable

from ultro.claude.adapter import ClaudeCode
from ultro.claude.router import ClaudeJobs, load_requests, names_from_env
from ultro.claude.runner import JobRunner

ENV = "ULTRO_CLAUDE"
WORKDIR = Path.home() / ".cache" / "ultro" / "claude"  # pasta neutra: o Claude não enxerga o projeto nem a configuração dele


def enabled(env: dict[str, str] | None = None) -> bool:
    """ULTRO_CLAUDE: vazio/off = desligado, on = ligado, outro valor = ValueError."""
    value = (env if env is not None else os.environ).get(ENV, "").strip().lower()
    if value in ("", "off", "nao", "não", "0", "false"):
        return False
    if value in ("on", "sim", "1", "true"):
        return True
    raise ValueError(f"{ENV}={value!r} não é válido: use on ou deixe vazio.")


def from_env(on_change: Callable[[bool], None] | None = None, env: dict[str, str] | None = None) -> ClaudeJobs | None:
    values = env if env is not None else os.environ
    if not enabled(values):
        return None
    adapter = ClaudeCode(model=values.get("ULTRO_CLAUDE_MODEL", "").strip() or "haiku",
                         budget=values.get("ULTRO_CLAUDE_BUDGET", "").strip() or "1.00")
    WORKDIR.mkdir(parents=True, exist_ok=True)
    runner = JobRunner(adapter, cwd=str(WORKDIR), on_change=on_change)
    jobs = ClaudeJobs(runner, load_requests(), names_from_env(values.get("ULTRO_CLAUDE_NAMES")), fuzzy=True)
    jobs.free = values.get("ULTRO_CLAUDE_FREE", "").strip().lower() not in ("off", "nao", "não", "0", "false")
    return jobs


def available() -> bool:
    return shutil.which("claude") is not None
