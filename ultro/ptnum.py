"""Números em português: por extenso para dígitos (e de volta), e texto sem acento.

O reconhecedor pode entregar "vinte e cinco" ou "25"; as ferramentas aceitam os
dois. As respostas FALADAS pelo código (timers, tarefas) usam `spell`, porque a
voz sintética erra dígitos.
"""

from __future__ import annotations

import re
import unicodedata


def plain(text: str) -> str:
    """Minúsculas e sem acentos, com o MESMO tamanho do original (índices alinhados)."""
    out = []
    for char in text.lower():
        base = "".join(c for c in unicodedata.normalize("NFD", char) if unicodedata.category(c) != "Mn")
        out.append(base if len(base) == 1 else char)
    return "".join(out)


_UNITS = ["zero", "um", "dois", "tres", "quatro", "cinco", "seis", "sete", "oito", "nove", "dez", "onze", "doze",
          "treze", "quatorze", "quinze", "dezesseis", "dezessete", "dezoito", "dezenove"]
_TENS = ["", "", "vinte", "trinta", "quarenta", "cinquenta", "sessenta", "setenta", "oitenta", "noventa"]
_HUNDREDS = ["", "cento", "duzentos", "trezentos", "quatrocentos", "quinhentos", "seiscentos", "setecentos",
             "oitocentos", "novecentos"]

_WORD_VALUE = {w: i for i, w in enumerate(_UNITS)}
_WORD_VALUE.update({"uma": 1, "duas": 2, "catorze": 14, "dezasseis": 16})
_WORD_VALUE.update({w: i * 10 for i, w in enumerate(_TENS) if w})
_WORD_VALUE.update({w: i * 100 for i, w in enumerate(_HUNDREDS) if w})
_WORD_VALUE.update({"cem": 100, "duzentas": 200, "trezentas": 300, "quatrocentas": 400, "quinhentas": 500})


def _kind(word: str) -> str | None:
    if word in ("mil",):
        return "mil"
    if word in ("milhao", "milhoes"):
        return "milhao"
    value = _WORD_VALUE.get(word)
    if value is None:
        return None
    if value == 0:
        return "zero"
    if value < 10:
        return "unit"
    if value < 20:
        return "teen"
    if value < 100:
        return "tens"
    return "hundred"


_FOLLOWS = {  # o que pode vir depois de cada tipo, dentro do mesmo número
    "zero": set(),
    "unit": {"mil", "milhao"},
    "teen": {"mil", "milhao"},
    "tens": {"unit", "mil", "milhao"},
    "hundred": {"tens", "teen", "unit", "mil", "milhao"},
    "mil": {"hundred", "tens", "teen", "unit", "milhao"},
    "milhao": {"hundred", "tens", "teen", "unit", "mil"},
}


def _can_follow(last: str | None, kind: str) -> bool:
    return last is None or kind in _FOLLOWS[last]


def _read_number(parts: list[str], i: int) -> tuple[int, int]:
    """Lê um número por extenso a partir da palavra `i`; devolve (valor, índice seguinte)."""
    total = current = 0
    last = None
    j = i
    while True:
        word, kind = parts[j], _kind(parts[j])
        value = _WORD_VALUE.get(word, 0)
        if kind == "mil":
            total, current = total + (current or 1) * 1000, 0
        elif kind == "milhao":
            total, current = total + (current or 1) * 1_000_000, 0
        else:
            current += value
        last = kind
        # próxima palavra do mesmo número, com ou sem "e" no meio
        nxt = j + 2
        if nxt < len(parts) and parts[nxt] == "e" and parts[j + 1].isspace() and nxt + 2 < len(parts):
            nxt += 2
        if nxt < len(parts) and (k := _kind(parts[nxt])) and _can_follow(last, k) and parts[nxt - 1].isspace():
            j = nxt
            continue
        return total + current, j + 1


def words_to_digits(text: str) -> str:
    """"vinte e cinco vezes quatro" -> "25 vezes 4" (também sem acentos e em minúsculas)."""
    # "por cento" não é "cem": protege a expressão da conversão e a restaura no fim
    protected = re.sub(r"\bpor cento\b", "porcento", plain(text))
    parts = re.split(r"(\W+)", protected)  # palavras nos índices pares
    out, i = [], 0
    while i < len(parts):
        if i % 2 == 0 and _kind(parts[i]):
            value, i = _read_number(parts, i)
            out.append(str(value))
        else:
            out.append(parts[i])
            i += 1
    return "".join(out).replace("porcento", "por cento")


def spell(n: int) -> str:
    """12 -> "doze"; 125 -> "cento e vinte e cinco"; 1500 -> "mil e quinhentos"."""
    if n < 0:
        return "menos " + spell(-n)
    if n < 20:
        return _UNITS[n].replace("tres", "três")
    if n < 100:
        rest = n % 10
        return _TENS[n // 10] + (f" e {spell(rest)}" if rest else "")
    if n == 100:
        return "cem"
    if n < 1000:
        rest = n % 100
        return _HUNDREDS[n // 100] + (f" e {spell(rest)}" if rest else "")
    if n < 1_000_000:
        thousands, rest = divmod(n, 1000)
        head = "mil" if thousands == 1 else f"{spell(thousands)} mil"
        if not rest:
            return head
        return f"{head} e {spell(rest)}" if rest < 100 or rest % 100 == 0 else f"{head} {spell(rest)}"
    return str(n)  # grande demais para falar por extenso


def spell_duration(seconds: int) -> str:
    """90 -> "um minuto e trinta segundos"; 3600 -> "uma hora"."""
    hours, rest = divmod(int(seconds), 3600)
    minutes, secs = divmod(rest, 60)
    parts = []
    for value, one, many in ((hours, "uma hora", "horas"), (minutes, "um minuto", "minutos"),
                             (secs, "um segundo", "segundos")):
        if value == 1:
            parts.append(one)
        elif value:
            parts.append(f"{spell(value)} {many}")
    if not parts:
        return "zero segundos"
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " e " + parts[-1]
