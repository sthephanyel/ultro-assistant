"""Data, hora e contagem regressiva. Local, sem internet.

O modelo não sabe que dia é: sem esta ferramenta ele chuta. Fuso: America/Fortaleza.
"""

from __future__ import annotations

import re
from datetime import date, datetime

from ultro.core.common import TZ
from ultro.core.ptnum import plain, words_to_digits

_TRIGGER = re.compile(
    r"que horas|horas sao|que hora e|\bhora certa|que dia|que data|data de hoje|dia da semana|dia de hoje"
    r"|em que (mes|ano|dia)|quantos dias|quanto tempo falta|\bfaltam? \d* ?dias|semana do ano|\bamanha e que dia"
)

_WEEKDAYS = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]
_MONTHS = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
           "novembro", "dezembro"]
_MONTH_NUMBER = {plain(m): i + 1 for i, m in enumerate(_MONTHS)}
_NAMED = {"natal": (25, 12), "ano novo": (1, 1), "reveillon": (31, 12), "ano novo ": (1, 1)}


def _target(plain_text: str, today: date) -> date | None:
    """Data-alvo citada ("25 de dezembro", "natal", "10/03"): a próxima que ainda vai acontecer."""
    digits = words_to_digits(plain_text)
    day = month = year = None
    if m := re.search(r"\b(\d{1,2}) de (" + "|".join(_MONTH_NUMBER) + r")(?: de (\d{4}))?", digits):
        day, month, year = int(m[1]), _MONTH_NUMBER[m[2]], int(m[3]) if m[3] else None
    elif m := re.search(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\b", digits):
        day, month, year = int(m[1]), int(m[2]), int(m[3]) if m[3] else None
    else:
        for name, (d, mo) in _NAMED.items():
            if name.strip() in plain_text:
                day, month = d, mo
                break
    if day is None:
        return None
    try:
        if year is not None:
            return date(year, month, day)
        found = date(today.year, month, day)
        return found if found >= today else date(today.year + 1, month, day)
    except ValueError:
        return None


def _long(d: date) -> str:
    return f"{_WEEKDAYS[d.weekday()]}, {d.day} de {_MONTHS[d.month - 1]} de {d.year}"


def clock_context(text: str, now: datetime | None = None) -> str:
    plain_text = plain(text)
    if not _TRIGGER.search(plain_text):
        return ""
    now = now or datetime.now(TZ)
    iso = now.isocalendar()
    body = (
        f"Agora (horário de Fortaleza): {_long(now.date())}, {now:%H:%M}. "
        f"Dia {now.timetuple().tm_yday} do ano, semana {iso[1]}."
    )
    target = _target(plain_text, now.date())
    if target is not None:
        days = (target - now.date()).days
        when = "hoje" if days == 0 else f"em {days} dia{'s' if days != 1 else ''}"
        body += f" Data citada: {_long(target)}, {when}."
    return f"[{body} (calculado pelo sistema; use estes valores, números por extenso)]"
