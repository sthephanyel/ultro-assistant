"""Timers, lembretes e Pomodoro, em memória. Sem threads: o loop do microfone pergunta
`pop_due()` a cada ciclo e fala o aviso quando o Ultro está livre.

Válvulas de segurança (não pedem confirmação porque nada se perde nem é irreversível):
- limites: de um segundo a doze horas, no máximo cinco ativos, texto do lembrete até 60
  caracteres e sem colchetes ou quebras de linha;
- eco: o Ultro SEMPRE fala de volta o que entendeu ("Timer de cinco minutos iniciado"),
  então um número mal reconhecido aparece na hora;
- reversível: "cancele os timers" apaga todos; "quanto falta" lista os ativos;
- vive só em memória: ao fechar o Ultro os timers somem, e nada é gravado em disco;
- "me lembra..." sem um tempo claro NÃO é tratado aqui (vai para a LLM): só "timer",
  "cronômetro", "temporizador" e "alarme" sem tempo geram o pedido de repetir.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field

from ultro.core.ptnum import plain, spell, spell_duration, words_to_digits
from ultro.core.common import sanitize

log = logging.getLogger("ultro.timers")

MIN_SECONDS = 1
MAX_SECONDS = 12 * 3600
MAX_ACTIVE = 5

# Pomodoro: quatro focos de 25 min com pausas de 5, e a última pausa de 15.
POMODORO = (("foco", 25 * 60), ("pausa", 5 * 60), ("foco", 25 * 60), ("pausa", 5 * 60),
            ("foco", 25 * 60), ("pausa", 5 * 60), ("foco", 25 * 60), ("pausa longa", 15 * 60))

_UNIT_SECONDS = {"segundo": 1, "seg": 1, "minuto": 60, "min": 60, "hora": 3600, "h": 3600}
_DURATION = re.compile(r"(\d+(?:[.,]\d+)?)\s*(segundos?|seg|minutos?|min|horas?|h)\b")
_CREATE = re.compile(r"\b(timer|cronometro|temporizador|me (avis\w+|lembr\w+|chama|acorda)|daqui a|alarme)\b")
_CANCEL = re.compile(r"\b(cancel\w*|pare|apague|apaga|desligue|desliga|remova|remove)\b.{0,25}\b(timers?|cronometros?|temporizadores?|lembretes?|alarmes?|pomodoro)\b")
_LIST = re.compile(r"quanto (tempo )?falta|quais (sao )?(os |meus )?(timers|lembretes|alarmes)|timers? ativos?|tem (algum )?timer")
_LABEL = re.compile(r"\s*(?:e (?:meia|meio))?[\s,]*(?:de|para|pra|que|sobre)\s+(.+)$", re.I | re.S)
_EXPLICIT = re.compile(r"timer|cronometro|temporizador|alarme")
# O reconhecedor já ouviu "timer" como "time". "time" sozinho é "equipe" em português, então
# só vale seguido de "de/para <número>" ("faça um time de dois segundos").
_MISHEARD = re.compile(r"\b(time|tamer|taimer) (de|para) \d")


@dataclass
class Timer:
    label: str
    deadline: float
    chain: tuple = ()  # etapas seguintes (rótulo, segundos), usado pelo Pomodoro
    kind: str = "timer"


@dataclass
class Timers:
    clock: object = time.monotonic
    active: list = field(default_factory=list)

    # -- estado ---------------------------------------------------------------
    def start(self, label: str, seconds: int, chain: tuple = (), kind: str = "timer") -> None:
        self.active.append(Timer(label, self.clock() + seconds, chain, kind))

    def cancel_all(self) -> int:
        count = len(self.active)
        self.active.clear()
        return count

    def pop_due(self) -> str | None:
        """Mensagem de UM timer vencido (o próximo passo do Pomodoro já é agendado), ou None."""
        now = self.clock()
        for timer in self.active:
            if timer.deadline <= now:
                self.active.remove(timer)
                if timer.chain:
                    (label, seconds), rest = timer.chain[0], timer.chain[1:]
                    self.start(label, seconds, rest, "pomodoro")
                return self._message(timer)
        return None

    @staticmethod
    def _message(timer: Timer) -> str:
        if timer.kind == "pomodoro":
            nxt = timer.chain[0][0] if timer.chain else None
            ending = {"foco": "Hora da pausa.", "pausa": "Hora de voltar ao foco.", "pausa longa": "Hora de voltar ao foco."}
            if nxt is None:
                return "Senhor, o Pomodoro terminou. Bom trabalho."
            return f"Senhor, fim do período de {timer.label}. {ending.get(timer.label, '')} Próximo: {nxt}."
        if timer.label:
            return f"Senhor, o lembrete: {timer.label}."
        return "Senhor, o tempo do timer acabou."

    def describe(self) -> str:
        now = self.clock()
        if not self.active:
            return "Não há timers ativos."
        parts = []
        for timer in sorted(self.active, key=lambda t: t.deadline):
            left = max(1, round(timer.deadline - now))
            name = timer.label or "timer"
            parts.append(f"{name}: faltam {spell_duration(left)}")
        return "; ".join(parts) + "."

    # -- fala -----------------------------------------------------------------
    def handle(self, text: str) -> str | None:
        """Trata um comando de timer. Devolve a resposta a falar, ou None se não é com este módulo."""
        words = plain(text)
        if "pomodoro" in words and not _CANCEL.search(words) and not _LIST.search(words):
            return self._pomodoro()
        if _CANCEL.search(words):
            count = self.cancel_all()
            log.info("timers cancelados: %d", count)
            return "Nenhum timer ativo para cancelar." if not count else (
                "Cancelei o timer." if count == 1 else f"Cancelei {spell(count)} timers.")
        if _LIST.search(words):
            return self.describe()
        if _CREATE.search(words) or _MISHEARD.search(words_to_digits(words)):
            return self._create(text, words)
        return None

    def _pomodoro(self) -> str:
        if len(self.active) >= MAX_ACTIVE:
            return "Já há timers demais ativos. Cancele alguns primeiro."
        (label, seconds), rest = POMODORO[0], POMODORO[1:]
        self.start(label, seconds, rest, "pomodoro")
        log.info("pomodoro iniciado")
        return ("Pomodoro iniciado: vinte e cinco minutos de foco, e eu aviso a hora da pausa. "
                "Diga: cancele os timers, para parar.")

    def _create(self, text: str, words: str) -> str | None:
        seconds = self._seconds(words_to_digits(words))
        if seconds is None:
            # "me lembra quem foi..." é pergunta, não timer: segue para a LLM
            return "Não entendi o tempo do timer. Diga, por exemplo: timer de cinco minutos." if _EXPLICIT.search(words) else None
        if not MIN_SECONDS <= seconds <= MAX_SECONDS:
            return "Só aceito timers de um segundo até doze horas."
        if len(self.active) >= MAX_ACTIVE:
            return "Já há cinco timers ativos. Cancele algum antes de criar outro."
        label = ""
        units = list(re.finditer(r"(segundos?|minutos?|horas?)\b", words))  # `words` tem o mesmo tamanho de `text`
        if units and (m := _LABEL.match(text[units[-1].end():])):
            label = sanitize(re.sub(r"\b(por favor|senhor)\b", "", m.group(1), flags=re.I), 60).strip(" ,.;:!?-")
        self.start(label, seconds)
        log.info("timer criado: %d s (com texto: %s)", seconds, bool(label))
        what = "Lembrete" if label else "Timer"
        suffix = f": {label}" if label else ""
        return f"{what} de {spell_duration(seconds)} iniciado{suffix}."

    @staticmethod
    def _seconds(spoken: str) -> int | None:
        if re.search(r"\bmeia hora\b", spoken):
            return 1800
        total, found = 0.0, False
        for m in _DURATION.finditer(spoken):
            total += float(m[1].replace(",", ".")) * _UNIT_SECONDS[re.sub(r"s$", "", m[2])]
            found = True
        if found and re.search(r"\be meia\b", spoken):  # "uma hora e meia", "dois minutos e meio"
            unit = _DURATION.search(spoken)[2]
            total += _UNIT_SECONDS[re.sub(r"s$", "", unit)] / 2
        return int(total) if found else None
