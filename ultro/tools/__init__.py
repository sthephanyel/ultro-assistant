"""Dados externos que o código consulta e anexa à fala do turno (só leitura).

Cada ferramenta tem um gatilho local e determinístico (sem LLM) e só acessa a fonte
escrita no próprio módulo. Para somar uma nova: crie o módulo, com uma função
`xxx_context(texto) -> str` que devolve "" quando a fala não é com ela, e inclua-a em
TOOLS. O MODELO NUNCA CHAMA FERRAMENTAS: quem decide é o gatilho, sobre a fala do usuário.

Válvulas gerais (valem para todas):
- uma ferramenta que falha ou levanta exceção nunca derruba a resposta (vira log);
- no máximo MAX_BLOCKS blocos por fala e MAX_CHARS caracteres no total, para uma fala
  que acione muitas fontes não inflar o prompt;
- as ferramentas só leem. Ações com efeito colateral (timers, tarefas, criar arquivo, comandos) ficam em
  ultro/actions/commands.py, atrás da trava de confirmação quando persistem ou executam algo.
"""

from __future__ import annotations

import logging

from ultro.core.redact import redact
from ultro.actions.tasks import tasks_context
from ultro.tools.arquivos import arquivos_context
from ultro.tools.brasil import brasil_context
from ultro.tools.calc import calc_context
from ultro.tools.clock import clock_context
from ultro.tools.docker import docker_context
from ultro.tools.github import github_context
from ultro.tools.gitlocal import gitlocal_context
from ultro.tools.health import health_context
from ultro.tools.lastcmd import lastcmd_context
from ultro.tools.logs import logs_context
from ultro.tools.packages import packages_context
from ultro.tools.ports import ports_context
from ultro.tools.quotes import quotes_context
from ultro.tools.status import status_context
from ultro.tools.system import system_context
from ultro.tools.weather import weather_context
from ultro.tools.web import autosearch_context, webfetch_context, websearch_context

log = logging.getLogger("ultro.tools")

TOOLS = (
    ("clock", clock_context), ("calc", calc_context), ("weather", weather_context), ("quotes", quotes_context),
    ("brasil", brasil_context), ("packages", packages_context), ("status", status_context),
    ("github", github_context), ("gitlocal", gitlocal_context), ("system", system_context),
    ("tasks", tasks_context), ("docker", docker_context), ("ports", ports_context), ("health", health_context),
    ("logs", logs_context), ("lastcmd", lastcmd_context),
    # por último: são os blocos maiores (até ~1500 caracteres); com MAX_BLOCKS cheio, os menores têm prioridade
    ("files", arquivos_context), ("websearch", websearch_context), ("webfetch", webfetch_context),
    ("autosearch", autosearch_context),  # só se nenhuma outra respondeu: ver context_for
)
# Blocos com conteúdo de fora ou do seu disco passam por redact() antes de ir ao modelo. Ficam de fora: calc (um resultado de
# 16 dígitos passaria no Luhn por acaso), brasil (o CNPJ é o que você pediu) e as consultas de número, clima e hora.
REDACTED = frozenset({"websearch", "autosearch", "webfetch", "files", "github", "gitlocal", "system", "tasks", "docker", "ports", "health", "logs", "lastcmd"})
MAX_BLOCKS = 3
MAX_CHARS = 3000


def context_for(text: str, tools=TOOLS) -> str:
    """Blocos de dados externos relevantes para a fala ("" se nenhum)."""
    blocks = []
    for name, tool in tools:
        if name == "autosearch" and blocks:  # outra ferramenta já respondeu: não sai nenhuma consulta extra para a internet
            continue
        try:
            block = tool(text)
        except Exception:
            log.exception("ferramenta %s falhou", name)
            continue
        if block:
            log.info("ferramenta acionada: %s", name)
            blocks.append(redact(block) if name in REDACTED else block)
        if len(blocks) >= MAX_BLOCKS:
            break
    joined = "\n\n".join(blocks)
    return joined if len(joined) <= MAX_CHARS else joined[: MAX_CHARS - 2] + "…]"
