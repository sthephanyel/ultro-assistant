"""Comandos por voz que o código trata ANTES da LLM (a fala não vai ao modelo).

Ordem: (1) resposta a uma confirmação pendente, (2) ajuda ("o que você sabe fazer?"), (3) envio por mensagem ("manda no Telegram"), agenda (antes dos timers: "às nove horas" não é um timer de nove horas), (4) timers,
(5) tarefas, (6) criar arquivo, (7) comando cadastrado. Devolve o texto
a falar, ou None se a fala não é um comando (aí segue para a LLM).

Só o código decide executar algo, e só a partir da fala do usuário: um texto vindo da
internet ou de um arquivo nunca dispara um comando.
"""

from __future__ import annotations

import logging

from ultro.actions.abilities import help_reply, is_help
from ultro.actions.agenda import Agenda
from ultro.actions.filewriter import FileWriter
from ultro.actions.gate import Gate
from ultro.actions.send import Send
from ultro.actions.shell import Shell
from ultro.actions.tasks import Tasks
from ultro.actions.timers import Timers
from ultro.notify import Notifier

log = logging.getLogger("ultro.commands")


class Commands:
    def __init__(self, gate: Gate | None = None, timers: Timers | None = None, tasks: Tasks | None = None,
                 files: FileWriter | None = None, shell: Shell | None = None, extensions=(),
                 agenda: Agenda | None = None, notifier: Notifier | None = None, last_reply=None, interpret=None) -> None:
        self.gate = gate or Gate()
        self.timers = timers or Timers()
        self.tasks = tasks or Tasks(self.gate)
        self.files = files or FileWriter(self.gate)
        self.shell = shell or Shell(self.gate)
        self.agenda = agenda  # None nos testes: eles nunca tocam o banco real (ultro.db)
        self.notifier = notifier or Notifier()  # sem canal: "manda no Telegram" só explica que falta configurar
        self.send = Send(self.gate, self.notifier, last_reply, interpret)
        self.remind_by_message = True  # lembrete que dispara também vai ao Telegram (ULTRO_TELEGRAM_REMINDERS=off desliga)
        # extras opcionais (ex.: ultro/claude): objetos com handle(texto), next_notice(), close() e `private`
        self.extensions = list(extensions)
        self.private = False  # a última resposta veio de um extra e não pode ir à memória da conversa

    @property
    def listening(self) -> bool:
        """Um extra está numa conversa (ex.: Claude Code): a fala seguinte é dele, sem precisar chamar o Ultro."""
        return any(getattr(extension, "conversing", False) for extension in self.extensions)

    def handle(self, text: str, audio=None) -> str | None:
        self.private = False
        reply = self.gate.answer(text, audio)  # com confirmação pendente, a fala só pode ser sim ou não
        if reply is not None:
            return reply
        if not self.listening and is_help(text):
            return help_reply()
        for extension in self.extensions:  # antes dos timers: "claude, quanto falta" não pode virar comando de timer
            try:
                reply = extension.handle(text)
            except Exception:
                log.exception("extra falhou")
                return "Não consegui executar esse comando."
            if reply is not None:
                self.private = bool(getattr(extension, "private", False))
                return reply
        handlers = (self.send.handle, self.timers.handle, self.tasks.handle, self.files.handle, self.shell.handle)
        if self.agenda:
            handlers = (self.agenda.handle, *handlers)
        for handler in handlers:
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

    def next_notice(self) -> tuple[str, str] | None:
        """(texto, estado da barra) do próximo aviso: timer vencido ou aviso de um extra."""
        due = self.timers.pop_due()
        if due is not None:
            return due, "alert"
        if self.agenda:
            due = self.agenda.pop_due()
            if due is not None:
                if self.remind_by_message and self.notifier.configured:
                    self.notifier.send_async(due, kind="reminder", source="agenda")
                return due, "alert"
        for extension in self.extensions:
            notice = extension.next_notice()
            if notice is not None:
                return notice
        return None

    def close(self) -> None:
        if self.agenda:
            self.agenda.close()
        for extension in self.extensions:
            try:
                extension.close()
            except Exception:
                log.exception("extra não fechou direito")
