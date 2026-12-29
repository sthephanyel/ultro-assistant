"""Agenda: lembretes por data e hora que sobrevivem ao fechamento do Ultro (SQLite, ver ultro/core/db.py).

Diferença para os timers (timers.py): timer é "daqui a dez minutos", em memória; aqui é "amanhã às nove" ou "todo dia às
oito", gravado em disco. Por isso:
- criar e cancelar passam pela TRAVA de confirmação por voz (a regra está no código, não no modelo): o Ultro lê de volta
  o que entendeu (dia, hora e texto) e só grava depois do "sim, pode ir";
- este módulo roda ANTES dos timers: "às nove horas" viraria um timer de nove HORAS ("9 horas" casa com a duração);
- sem horário claro na fala, nada é criado: "me lembra de X" sem hora segue para a conversa, como antes;
- se o Ultro estava fechado na hora, avisa assim que abrir ("você tinha um lembrete às nove"), uma vez por lembrete;
- repetição só do que dá para dizer com clareza: todo dia, de segunda a sexta, toda <dia da semana>. Sem cron.

Limites: 20 lembretes ativos; texto de até 60 caracteres, sem colchetes nem quebras de linha. Horário de Fortaleza (UTC-3).
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta

from ultro.actions.gate import Gate
from ultro.actions.understand import Field, Intent
from ultro.core.common import TZ, sanitize
from ultro.core.db import Database
from ultro.core.ptnum import plain, spell, words_to_digits
from ultro.core.redact import sensitive

log = logging.getLogger("ultro.agenda")

MAX_ACTIVE, MAX_LABEL, LATE_AFTER = 20, 60, 120.0  # LATE_AFTER: segundos de atraso a partir dos quais o aviso diz o horário
CHECK_EVERY = 1.0  # o loop do microfone chama pop_due() o tempo todo; o banco só é consultado a cada segundo

_WEEKDAYS = ("segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo")
_DAY = "|".join(_WEEKDAYS)
_WEEKDAY_NAME = {"segunda": "segunda", "terca": "terça", "quarta": "quarta", "quinta": "quinta", "sexta": "sexta",
                 "sabado": "sábado", "domingo": "domingo"}

# Quem pede: "me lembra", "me avisa", "me acorda", "me chama" ou as palavras lembrete/alarme/agendar/marcar.
# "você lembra o que aconteceu às nove?" NÃO casa (falta o "me").
_TRIGGER = re.compile(r"\bme (lembr\w+|avis\w+|chama|acorda\w*|desperta\w*)\b|\b(lembretes?|alarme|agende|agendar|marque|marcar)\b")
_LIST = re.compile(r"\b(minha agenda|agenda de|compromissos|lembretes? (agendados?|marcados?))\b|\bo que tenho (agendado|marcado)\b")
_CANCEL = re.compile(r"\b(cancel\w*|apag\w*|remov\w*|exclu\w*|desmarc\w*)\b")
_AGENDA_WORD = re.compile(r"\b(agenda|agendad\w+|compromissos?)\b")
_NUMBER = re.compile(r"\b(?:numero|n|item)\s*(\d+)\b|\b(?:agendad\w+|compromisso)\s+(\d+)\b")
_ALL = re.compile(r"\b(toda|tudo|todos|todas)\b")

_TIME = re.compile(
    r"\b(?:as|ao)\s+(?:(meio[- ]dia)|(meia[- ]noite)|(\d{1,2})(?:[:h](\d{2}))?(?:\s*horas?)?(?:\s+e\s+(meia|\d{1,2}))?)"
    r"(?:\s+da\s+(manha|tarde|noite|madrugada))?|\b(meio[- ]dia|meia[- ]noite)\b")
_DAILY = re.compile(r"\b(todo dia|todos os dias|diariamente|toda (?:a )?(?:manha|tarde|noite))\b")
_WEEKDAYS_RANGE = re.compile(r"\b(de segunda a sexta|dias uteis|todo dia util|todos os dias uteis)\b")
_WEEKLY = re.compile(rf"\b(?:toda|todas as|todo|todos os)\s+({_DAY})s?(?:-feiras?)?\b")
_TOMORROW = re.compile(r"\b(depois de amanha|amanha)\b")
_MONTH_DAY = re.compile(r"\b(?<!todo )(?<!todos os )dia\s+(\d{1,2})\b")
_ONE_WEEKDAY = re.compile(rf"\b(?:na |no |proxima |proximo |nesta |neste )?({_DAY})(?:-feira)?\b")
_TODAY = re.compile(r"\b(hoje|mais tarde|esta noite|essa noite)\b")
_LABEL = re.compile(r"(?:^|\s)(?:de|para|pra|que|sobre)\s+(.+)$")
_FILLER = re.compile(r"\b(por favor|senhor|ultro|um|uma|o|a|os|as|lembrete|alarme|compromisso|agende|agendar|marque|marcar|"
                     r"me lembra|me lembre|me lembrar|me avisa|me avise|me acorda|me acorde|me chama|me desperta)\b")
_TRAILING = re.compile(r"[\s,.;:!?]+$")


# O modelo só limpa o TEXTO do lembrete (ver ultro/actions/understand.py). O horário e a data continuam 100% do código (parse_when).
INTENT = Intent(
    "lembrete",
    "O usuário pediu um lembrete. O sistema JÁ entendeu quando ele deve avisar (fato \"quando\"). Extraia só DO QUE lembrar: o assunto "
    "do lembrete, sem o comando (me lembra, me avisa, agende), sem a data nem o horário, sem hesitações (é, hã, tipo) e sem "
    "\"de\" ou \"para\" soltos no começo. Se a frase não diz do que lembrar, deixe \"label\" vazio.",
    (Field("label", "o assunto do lembrete, curto", max_chars=MAX_LABEL),),
)


@dataclass(frozen=True)
class When:
    kind: str  # once | daily | weekdays | weekly
    hour: int
    minute: int
    weekday: int | None = None
    date: datetime | None = None  # só "once": o dia pedido (sem hora); None = a próxima vez que der essa hora

    @property
    def at_time(self) -> str:
        return f"{self.hour:02d}:{self.minute:02d}"


# --- horário falado --------------------------------------------------------------------------------------------------
def spell_hour(hour: int, minute: int) -> str:
    """"nove horas", "oito e quinze", "uma hora", "meio-dia", "meia-noite", "vinte e uma e meia"."""
    if (hour, minute) == (12, 0):
        return "meio-dia"
    if (hour, minute) == (0, 0):
        return "meia-noite"
    names = {1: "uma", 2: "duas", 21: "vinte e uma", 22: "vinte e duas"}
    base = names.get(hour, spell(hour) if hour else "zero")
    if minute == 0:
        return f"{base} hora" + ("" if hour == 1 else "s")
    tail = "meia" if minute == 30 else spell(minute)
    return f"{base} e {tail}"


def _at_phrase(hour: int, minute: int) -> str:
    if (hour, minute) == (12, 0):
        return "ao meio-dia"
    if (hour, minute) == (0, 0):
        return "à meia-noite"
    return f"às {spell_hour(hour, minute)}"


def spoken_when(when: When, now: datetime) -> str:
    at = _at_phrase(when.hour, when.minute)
    if when.kind == "daily":
        return f"todo dia, {at}"
    if when.kind == "weekdays":
        return f"de segunda a sexta, {at}"
    if when.kind == "weekly":
        return f"toda {_WEEKDAY_NAME[_WEEKDAYS[when.weekday]]}, {at}"
    target = next_run(when, now)
    days = (target.date() - now.date()).days
    if days == 0:
        return f"hoje, {at}"
    if days == 1:
        return f"amanhã, {at}"
    if days < 7:
        return f"na {_WEEKDAY_NAME[_WEEKDAYS[target.weekday()]]}, {at}" if target.weekday() < 5 else \
            f"no {_WEEKDAY_NAME[_WEEKDAYS[target.weekday()]]}, {at}"
    return f"no dia {spell(target.day)}, {at}"


# --- cálculo da próxima execução --------------------------------------------------------------------------------------
def _at(day: datetime, when: When) -> datetime:
    return day.replace(hour=when.hour, minute=when.minute, second=0, microsecond=0)


def next_run(when: When, after: datetime) -> datetime:
    """Primeira execução ESTRITAMENTE depois de `after` (para "once" com data pedida, essa data)."""
    if when.kind == "once" and when.date is not None:
        return _at(when.date, when)
    for offset in range(0, 15):  # no máximo 14 dias à frente (semana toda + folga)
        candidate = _at(after + timedelta(days=offset), when)
        if candidate <= after:
            continue
        if when.kind == "weekdays" and candidate.weekday() > 4:
            continue
        if when.kind == "weekly" and candidate.weekday() != when.weekday:
            continue
        return candidate
    raise ValueError("sem próxima execução")


# --- entender a fala -------------------------------------------------------------------------------------------------
def _clock(words: str) -> tuple[int, int] | None | str:
    """(hora, minuto), None se não há horário, "invalid" se o horário não existe."""
    m = _TIME.search(words)
    if not m:
        return None
    if m.group(1) or m.group(7) and m.group(7).startswith("meio"):
        return 12, 0
    if m.group(2) or m.group(7) and m.group(7).startswith("meia"):
        return 0, 0
    hour = int(m.group(3))
    minute = int(m.group(4)) if m.group(4) else 0
    if m.group(5):
        minute = 30 if m.group(5) == "meia" else int(m.group(5))
    period = m.group(6)
    if period in ("tarde", "noite") and hour < 12:
        hour += 12
    elif period in ("manha", "madrugada") and hour == 12:
        hour = 0
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return "invalid"
    return hour, minute


def parse_when(words: str, now: datetime) -> When | str | None:
    """`words` = fala sem acento e com números em dígitos. None: não é um pedido de agenda; str: o que falar de volta."""
    daily, workdays, weekly = _DAILY.search(words), _WEEKDAYS_RANGE.search(words), _WEEKLY.search(words)
    tomorrow, month_day, today = _TOMORROW.search(words), _MONTH_DAY.search(words), _TODAY.search(words)
    one_day = None if (weekly or workdays) else _ONE_WEEKDAY.search(words)
    clock = _clock(words)
    has_spec = any((daily, workdays, weekly, tomorrow, month_day, one_day, clock))
    if not has_spec:
        return None
    if clock is None:
        return "Que horas? Diga, por exemplo: me lembra amanhã às nove de ligar para o João."
    if clock == "invalid":
        return "Não entendi o horário. Diga, por exemplo: às nove, às nove e meia, às quatorze horas."
    hour, minute = clock
    if daily:
        return When("daily", hour, minute)
    if workdays:
        return When("weekdays", hour, minute)
    if weekly:
        return When("weekly", hour, minute, weekday=_WEEKDAYS.index(weekly.group(1)))
    base = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if tomorrow:
        return When("once", hour, minute, date=base + timedelta(days=2 if tomorrow.group(1).startswith("depois") else 1))
    if month_day:
        day = int(month_day.group(1))
        for ahead in range(0, 13):  # mês atual e os próximos (dia 31 pula os meses que não têm)
            year, month = divmod(now.year * 12 + now.month - 1 + ahead, 12)
            try:
                candidate = base.replace(year=year, month=month + 1, day=day)
            except ValueError:
                continue
            if _at(candidate, When("once", hour, minute)) > now:
                return When("once", hour, minute, date=candidate)
        return "Não achei esse dia no calendário."
    if one_day:
        target = _WEEKDAYS.index(one_day.group(1))
        for ahead in range(0, 8):
            candidate = base + timedelta(days=ahead)
            if candidate.weekday() == target and _at(candidate, When("once", hour, minute)) > now:
                return When("once", hour, minute, date=candidate)
    if today:
        candidate = _at(now, When("once", hour, minute))
        if candidate <= now:
            return "Esse horário de hoje já passou. Diga amanhã, ou outro horário."
        return When("once", hour, minute, date=base)
    return When("once", hour, minute)  # só o horário: a próxima vez que ele chega


def _label(original: str, words: str) -> str:
    """Texto do lembrete: o que vem depois de "de/para/que" (ou o que sobra da fala), com a grafia original."""
    rest = words
    for pattern in (_TIME, _DAILY, _WEEKDAYS_RANGE, _WEEKLY, _TOMORROW, _MONTH_DAY, _ONE_WEEKDAY, _TODAY):
        rest = pattern.sub(" ", rest)
    rest = " ".join(rest.split())
    m = _LABEL.search(rest)
    text = m.group(1) if m else _FILLER.sub(" ", rest)
    text = _TRAILING.sub("", " ".join(text.split()))
    originals = {plain(w).strip(".,;:!?"): w.strip(".,;:!?") for w in original.split()}  # devolve acentos e maiúsculas
    return sanitize(" ".join(originals.get(w, w) for w in text.split()), MAX_LABEL)


class Agenda:
    def __init__(self, gate: Gate, db: Database, clock=lambda: datetime.now(TZ), interpret=None) -> None:
        self.gate, self.db, self._clock, self.interpret = gate, db, clock, interpret
        self._next_check = 0.0

    # --- fala -> resposta ---------------------------------------------------------------------------------------
    def handle(self, text: str) -> str | None:
        words = words_to_digits(plain(text))
        if _CANCEL.search(words) and _AGENDA_WORD.search(words):
            return self._propose_cancel(words)
        if _LIST.search(words) and not _TRIGGER.search(words.replace("lembretes agendados", "").replace("lembretes marcados", "")):
            return self.describe()
        if not _TRIGGER.search(words):
            return None
        now = self._clock()
        when = parse_when(words, now)
        if when is None:
            return None  # sem data nem hora: não é agenda (timer "daqui a dez minutos", conversa...)
        if isinstance(when, str):
            return when
        label = self._refine(text, _label(text, words), spoken_when(when, now))
        if not label:
            return "Do que devo lembrar? Diga, por exemplo: me lembra amanhã às nove de ligar para o João."
        return self._propose_add(when, label, now)

    def _refine(self, text: str, label: str, said: str) -> str:
        """O texto do lembrete: a regra de palavras, refinada pelo modelo quando disponível (validado, com reserva)."""
        if self.interpret is None or sensitive(text):  # frase com segredo/documento/e-mail nem vai ao modelo
            return label
        data = self.interpret(INTENT, text, {"quando": said})
        return data["label"] if data and data["label"] else label

    # --- criar --------------------------------------------------------------------------------------------------
    def _active(self) -> list:
        return self.db.run("SELECT * FROM reminders WHERE status='active' ORDER BY next_run, id").fetchall()

    def _propose_add(self, when: When, label: str, now: datetime) -> str:
        if len(self._active()) >= MAX_ACTIVE:
            return f"Já há {spell(MAX_ACTIVE)} lembretes agendados. Cancele algum antes de criar outro."
        said = spoken_when(when, now)

        def action() -> str:
            if len(self._active()) >= MAX_ACTIVE:
                return "A agenda encheu desde a pergunta; não agendei."
            moment = self._clock()
            self.db.run("INSERT INTO reminders (label, kind, at_time, weekday, next_run, created) VALUES (?,?,?,?,?,?)",
                        (label, when.kind, when.at_time, when.weekday, next_run(when, moment).isoformat(), moment.isoformat()))
            log.info("lembrete agendado (%s, %d caracteres)", when.kind, len(label))
            return "Lembrete agendado."

        return self.gate.propose(f"agendar um lembrete {said}: {label}", action)

    # --- listar e cancelar ---------------------------------------------------------------------------------------
    def describe(self) -> str:
        rows, now = self._active(), self._clock()
        if not rows:
            return "Não há lembretes agendados."
        parts = [f"Número {spell(i)}, {self._row_when(row, now)}: {row['label']}" for i, row in enumerate(rows[:5], 1)]
        more = f" E mais {spell(len(rows) - 5)}." if len(rows) > 5 else ""
        plural = "lembrete agendado" if len(rows) == 1 else "lembretes agendados"
        return f"Você tem {spell(len(rows))} {plural}. " + ". ".join(parts) + "." + more

    def _row_when(self, row, now: datetime) -> str:
        hour, minute = (int(v) for v in row["at_time"].split(":"))
        when = When(row["kind"], hour, minute, row["weekday"])
        if row["kind"] != "once":
            return spoken_when(when, now)
        target = datetime.fromisoformat(row["next_run"])
        return spoken_when(When("once", hour, minute, date=target.replace(hour=0, minute=0, second=0, microsecond=0)), now)

    def _propose_cancel(self, words: str) -> str:
        rows = self._active()
        if not rows:
            return "Não há lembretes agendados."
        if _ALL.search(words) and not _NUMBER.search(words):
            ids = [r["id"] for r in rows]

            def cancel_all() -> str:
                for item in ids:
                    self.db.run("UPDATE reminders SET status='cancelled', next_run=NULL WHERE id=? AND status='active'", (item,))
                return "Agenda limpa."

            return self.gate.propose(f"cancelar todos os {spell(len(ids))} lembretes agendados", cancel_all)
        m = _NUMBER.search(words)
        if not m:
            return "Qual deles? Diga o número, por exemplo: cancelar o lembrete agendado número um."
        number = int(m.group(1) or m.group(2))
        if not 1 <= number <= len(rows):
            return f"Não há o lembrete agendado número {spell(number)}."
        row = rows[number - 1]
        reminder_id, label = row["id"], row["label"]

        def cancel_one() -> str:
            current = self.db.run("SELECT label FROM reminders WHERE id=? AND status='active'", (reminder_id,)).fetchone()
            if current is None or current["label"] != label:  # só cancela o MESMO lembrete que foi lido
                return "A agenda mudou desde a pergunta; não cancelei nada. Pergunte a agenda de novo."
            self.db.run("UPDATE reminders SET status='cancelled', next_run=NULL WHERE id=?", (reminder_id,))
            return "Lembrete cancelado."

        return self.gate.propose(f"cancelar o lembrete agendado número {spell(number)}: {label}", cancel_one)

    # --- avisos ----------------------------------------------------------------------------------------------------
    def pop_due(self) -> str | None:
        """Texto do próximo lembrete vencido (ou None). Marca como avisado e calcula a próxima vez, se repete."""
        if time.monotonic() < self._next_check:
            return None
        self._next_check = time.monotonic() + CHECK_EVERY
        try:
            now = self._clock()
            with self.db.lock:
                row = self.db.run("SELECT * FROM reminders WHERE status='active' AND next_run IS NOT NULL AND next_run<=? "
                                  "ORDER BY next_run, id LIMIT 1", (now.isoformat(),)).fetchone()
                if row is None:
                    return None
                due = datetime.fromisoformat(row["next_run"])
                late = (now - due).total_seconds() > LATE_AFTER
                hour, minute = (int(v) for v in row["at_time"].split(":"))
                if row["kind"] == "once":
                    self.db.run("UPDATE reminders SET status='done', next_run=NULL WHERE id=?", (row["id"],))
                else:
                    nxt = next_run(When(row["kind"], hour, minute, row["weekday"]), now)
                    self.db.run("UPDATE reminders SET next_run=? WHERE id=?", (nxt.isoformat(), row["id"]))
                self.db.run("INSERT INTO reminder_runs (reminder_id, due, fired, late) VALUES (?,?,?,?)",
                            (row["id"], row["next_run"], now.isoformat(), int(late)))
            log.info("lembrete avisado (atrasado: %s)", late)
            if late:
                return f"Senhor, você tinha um lembrete às {spell_hour(hour, minute)}: {row['label']}."
            return f"Senhor, lembrete: {row['label']}."
        except Exception:
            log.exception("falha ao consultar a agenda")
            return None

    def close(self) -> None:
        self.db.close()
