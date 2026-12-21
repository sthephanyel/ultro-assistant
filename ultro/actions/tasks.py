"""Tarefas em `tasks.md` (lista de checagem em markdown, fora do git).

- Ler ("quais são minhas tarefas?") é só leitura e entra como bloco de dados (`tasks_context`).
- Escrever (anotar, concluir) passa pela TRAVA de confirmação por voz (ultro/actions/gate.py).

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

from ultro.core.common import DATA_NOTE, TZ, sanitize
from ultro.core.config import ROOT
from ultro.actions.files import atomic_write
from ultro.actions.gate import Gate
from ultro.core.ptnum import plain, spell, words_to_digits

log = logging.getLogger("ultro.tasks")

TASKS_FILE = ROOT / "tasks.md"
MAX_LENGTH = 200
MAX_OPEN = 100

_LINE = re.compile(r"^- \[( |x)\] (.*)$")
_ADD = re.compile(r"\b(?:anote|anota|adicione|adiciona|crie|cria|registre|registra|coloque|nova)\s+(?:(?:uma|a)\s+)?(?:nova\s+)?tarefa\b[\s:,]*(?:de|para|pra|que)?\s*(.+)", re.S | re.I)
# Concluir: um verbo de conclusão ANTES de "tarefa" ("fechar essa tarefa", "concluir a tarefa 2").
_DONE = re.compile(r"\b(?:conclu\w*|fech\w*|finaliz\w*|termin\w*|complet\w*|marc\w*|de baixa)\b.{0,40}\btarefa\b")
_NUMBER = re.compile(r"\btarefa\s+(?:numero\s+)?(\d+)\b")
# Verbos que o Ultro NÃO executa por voz: devem receber uma resposta clara, nunca ir à LLM (que inventaria "feito").
_UNSUPPORTED = re.compile(r"\b(?:apag\w*|delet\w*|remov\w*|exclu\w*|edit\w*|alter\w*|mud\w*|renome\w*)\b.{0,40}\btarefa\b")
_ADD_VERB = re.compile(r"\b(?:anot\w*|adicion\w*|cri\w*|registr\w*|coloc\w*|inclu\w*)\b.{0,40}\b(?:tarefa|lista)\b")
_QUESTION = re.compile(r"\b(?:quais|qual|quantas?|quantos?|quando)\b")  # perguntas são leitura, não comando
_STOP = {"para", "pra", "com", "uma", "que", "dos", "das", "nas", "nos", "por", "mais"}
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
    if not _READ.search(words) or _is_write_intent(words):
        return ""
    open_ = open_tasks(path)
    if not open_:
        return f"[Tarefas abertas: nenhuma. {DATA_NOTE}]"
    shown = "; ".join(f"número {spell(i)}: {sanitize(t, 100)}" for i, t in enumerate(open_[:10], 1))
    more = f" (e mais {spell(len(open_) - 10)})" if len(open_) > 10 else ""
    return f"[Tarefas abertas ({spell(len(open_))}): {shown}{more}. {DATA_NOTE}]"


def _is_write_intent(words: str) -> bool:
    """A fala (sem acento, minúscula) é um pedido de ESCRITA sobre tarefas, ainda que mal formulado."""
    if _QUESTION.search(words):
        return False
    return bool(_ADD.search(words) or _DONE.search(words) or _UNSUPPORTED.search(words) or _ADD_VERB.search(words))


class Tasks:
    def __init__(self, gate: Gate, path: Path = TASKS_FILE, today=None) -> None:
        self.gate, self.path = gate, path
        self._today = today or (lambda: datetime.now(TZ).date())

    def handle(self, text: str) -> str | None:
        """Comando de escrita: devolve a PERGUNTA de confirmação a falar, ou None se não é com este módulo."""
        words = words_to_digits(plain(text))
        if _QUESTION.search(words):
            return None  # "quais tarefas eu concluí?" é leitura: vai à LLM com o bloco de dados
        if _DONE.search(words):
            return self._propose_done(words)
        if m := _ADD.search(text):
            return self._propose_add(m[1])
        # Pedido de escrita que não casou com nenhum comando: responder AQUI. Se fosse à LLM, ela poderia
        # inventar "feito" sem que nada tenha sido gravado.
        if _UNSUPPORTED.search(words):
            return "Eu não apago nem edito tarefas por voz. Para isso, edite o arquivo tasks.md."
        if _ADD_VERB.search(words):
            return "Não entendi. Para anotar, diga: anote a tarefa, e o que fazer."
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
    def _target(self, words: str, open_: list[str]) -> int | str:
        """Qual tarefa aberta o usuário quis: o número (1 a N) ou, se não deu para saber, a frase a falar."""
        if m := _NUMBER.search(words):
            number = int(m[1])
            return number if 1 <= number <= len(open_) else f"Não há a tarefa número {spell(number)}."
        spoken = set(words.split())
        named = [i for i, t in enumerate(open_, 1)  # a fala cita o texto da tarefa ("a tarefa comprar pão")
                 if (keys := {w for w in plain(t).split() if len(w) > 2 and w not in _STOP}) and keys <= spoken]
        if len(named) == 1:
            return named[0]
        if len(open_) == 1:  # "fechar essa tarefa" com uma só aberta
            return 1
        return "Qual delas? Diga o número, por exemplo: concluir a tarefa número um."

    def _propose_done(self, words: str) -> str:
        open_ = open_tasks(self.path)
        if not open_:
            return "Não há tarefas abertas."
        number = self._target(words, open_)
        if isinstance(number, str):
            return number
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
