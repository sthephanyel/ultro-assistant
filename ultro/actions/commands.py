"""Comandos por voz que o código trata ANTES da LLM (a fala não vai ao modelo).

Ordem: (1) resposta a uma confirmação pendente, (2) ajuda ("o que você sabe fazer?"), (3) timers, (4) tarefas,
(5) criar arquivo, (6) comando cadastrado. Devolve o texto
a falar, ou None se a fala não é um comando (aí segue para a LLM).

Só o código decide executar algo, e só a partir da fala do usuário: um texto vindo da
internet ou de um arquivo nunca dispara um comando.
"""

from __future__ import annotations

import logging

from ultro.actions.abilities import help_reply, is_help
from ultro.actions.filewriter import FileWriter
from ultro.actions.gate import Gate
from ultro.actions.shell import Shell
from ultro.actions.tasks import Tasks
from ultro.actions.timers import Timers

log = logging.getLogger("ultro.commands")


class Commands:
    def __init__(self, gate: Gate | None = None, timers: Timers | None = None, tasks: Tasks | None = None,
                 files: FileWriter | None = None, shell: Shell | None = None) -> None:
        self.gate = gate or Gate()
        self.timers = timers or Timers()
        self.tasks = tasks or Tasks(self.gate)
        self.files = files or FileWriter(self.gate)
        self.shell = shell or Shell(self.gate)

    def handle(self, text: str, audio=None) -> str | None:
        reply = self.gate.answer(text, audio)  # com confirmação pendente, a fala só pode ser sim ou não
        if reply is not None:
            return reply
        if is_help(text):
            return help_reply()
        for handler in (self.timers.handle, self.tasks.handle, self.files.handle, self.shell.handle):
            try:
                reply = handler(text)
            except Exception:
                log.exception("comando falhou")
                return "Não consegui executar esse comando."
            if reply is not None:
                return reply
        return None

    def next_announcement(self) -> str | None:
        """Aviso de timer vencido, para o loop falar quando o Ultro estiver livre."""
        return self.timers.pop_due()
