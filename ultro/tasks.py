"""Tarefas em `tasks.md` (lista de checagem em markdown, fora do git).

- Ler ("quais são minhas tarefas?") é só leitura e entra como bloco de dados (`tasks_context`).
- Escrever (anotar, concluir) passa pela TRAVA de confirmação por voz (ultro/gate.py).

Válvulas de segurança de escrita:
- o texto lido em voz alta é exatamente o gravado, e só grava depois do "sim, pode ir";
- nunca apaga: concluir só troca `[ ]` por `[x]`, e você edita o arquivo à mão para remover;
- escrita atômica (arquivo temporário + troca), permissão 600;
- limites: 200 caracteres por tarefa, 100 abertas, sem duplicata, sem quebras de linha;
- o conteúdo é tratado como texto, nunca como comando.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from pathlib import Path

from ultro.common import DATA_NOTE, TZ, sanitize
from ultro.config import ROOT
from ultro.files import atomic_write
from ultro.gate import Gate
from ultro.ptnum import plain, spell, words_to_digits

log = logging.getLogger("ultro.tasks")

TASKS_FILE = ROOT / "tasks.md"
MAX_LENGTH = 200
MAX_OPEN = 100

_LINE = re.compile(r"^- \[( |x)\] (.*)$")
_ADD = re.compile(r"\b(?:anote|anota|adicione|adiciona|crie|cria|registre|registra|coloque|nova)\s+(?:(?:uma|a)\s+)?(?:nova\s+)?tarefa\b[\s:,]*(?:de|para|pra|que)?\s*(.+)", re.S | re.I)
_DONE = re.compile(r"\b(?:conclua|conclui|finalize|finaliza|marque|marca|terminei|completei)\b.{0,15}\btarefa\s+(?:numero\s+)?(\d+)\b")
_READ = re.compile(r"\btarefas?\b|o que falta fazer|pendencias|a fazer\b|to-?do\b")


def _read(path: Path) -> list[tuple[bool, str]]:
    if not path.is_file():
        return []
    items = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if m := _LINE.match(line):
            items.append((m[1] == "x", m[2]))
    return items


def _write(path: Path, items: list[tuple[bool, str]]) -> None:
    atomic_write(path, "".join(f"- [{'x' if done else ' '}] {text}\n" for done, text in items))


def open_tasks(path: Path = TASKS_FILE) -> list[str]:
    return [text for done, text in _read(path) if not done]


def tasks_context(text: str, path: Path = TASKS_FILE) -> str:
    """Bloco com as tarefas abertas, só para perguntas de leitura (não para comandos de escrita)."""
    words = plain(text)
    if not _READ.search(words) or _ADD.search(words) or _DONE.search(words_to_digits(words)):
        return ""
    open_ = open_tasks(path)
    if not open_:
        return f"[Tarefas abertas: nenhuma. {DATA_NOTE}]"
    shown = "; ".join(f"número {spell(i)}: {sanitize(t, 100)}" for i, t in enumerate(open_[:10], 1))
    more = f" (e mais {spell(len(open_) - 10)})" if len(open_) > 10 else ""
    return f"[Tarefas abertas ({spell(len(open_))}): {shown}{more}. {DATA_NOTE}]"


class Tasks:
    def __init__(self, gate: Gate, path: Path = TASKS_FILE, today=None) -> None:
        self.gate, self.path = gate, path
        self._today = today or (lambda: datetime.now(TZ).date())

    def handle(self, text: str) -> str | None:
        """Comando de escrita: devolve a PERGUNTA de confirmação a falar, ou None se não é com este módulo."""
        words = plain(text)
        if m := _DONE.search(words_to_digits(words)):
            return self._propose_done(int(m[1]))
        if m := _ADD.search(text):
            return self._propose_add(m[1])
        return None

    # -- anotar -----------------------------------------------------------------
    def _propose_add(self, raw: str) -> str:
        task = sanitize(re.sub(r"\b(por favor)\b[.,!?]*", "", raw, flags=re.I).strip(" .,;:"), MAX_LENGTH)
        if not task:
            return "Não entendi qual é a tarefa. Diga: anote a tarefa, e o que fazer."
        items = _read(self.path)
        if sum(1 for done, _ in items if not done) >= MAX_OPEN:
            return "Já há cem tarefas abertas. Conclua algumas antes de anotar outra."
        if any(t.lower() == task.lower() and not done for done, t in items):
            return "Essa tarefa já está na lista."

        def action() -> str:
            current = _read(self.path)  # relê: o arquivo pode ter mudado desde a pergunta
            if any(t.lower() == task.lower() and not done for done, t in current):
                return "Essa tarefa já está na lista."
            _write(self.path, [*current, (False, task)])
            log.info("tarefa anotada (%d caracteres)", len(task))
            return "Anotado."

        return self.gate.propose(f"anotar a tarefa: {task}", action)

    # -- concluir -----------------------------------------------------------------
    def _propose_done(self, number: int) -> str:
        open_ = open_tasks(self.path)
        if not 1 <= number <= len(open_):
            return (f"Não há a tarefa número {spell(number)}." if open_ else "Não há tarefas abertas.")
        task = open_[number - 1]

        def action() -> str:
            current = _read(self.path)
            seen = 0
            for i, (done, text) in enumerate(current):
                if not done:
                    seen += 1
                    if seen == number and text == task:  # só conclui se ainda é a MESMA tarefa lida
                        current[i] = (True, text)
                        _write(self.path, current)
                        log.info("tarefa concluída")
                        return "Tarefa concluída."
            return "A lista mudou desde a pergunta; não concluí nada. Pergunte as tarefas de novo."

        return self.gate.propose(f"concluir a tarefa número {spell(number)}: {task}", action)
