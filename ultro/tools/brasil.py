"""CEP, CNPJ e feriados nacionais pela BrasilAPI (gratuita, sem chave, mantida pela comunidade).

CNPJ: só dados cadastrais da empresa (nome, situação, cidade, atividade). O sócio e os
CPFs parciais que a API devolve NUNCA são lidos nem enviados ao modelo.
"""

from __future__ import annotations

import logging
import re
import time
import urllib.error
import urllib.request
from datetime import date, datetime

from ultro.core.ptnum import plain, words_to_digits
from ultro.tools.clock import TZ
from ultro.tools.http import DATA_NOTE, get_json, sanitize, unavailable

log = logging.getLogger("ultro.brasil")

BASE = "https://brasilapi.com.br/api"
_CEP = re.compile(r"\bcep\b")
_CNPJ = re.compile(r"\bcnpj\b")
_HOLIDAY = re.compile(r"feriado")


def _digits(spoken: str) -> str:
    """Todos os dígitos da fala em sequência (aceita "60.000-000" e dígito a dígito por extenso)."""
    return re.sub(r"\D", "", words_to_digits(spoken))


def _cep(words: str, urlopen) -> str:
    code = _digits(words)
    if len(code) != 8:
        return "[Não entendi o CEP: precisa ter oito dígitos. Peça para o senhor repetir, dígito por dígito.]"
    try:
        data = get_json(f"{BASE}/cep/v2/{code}", urlopen)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return f"[O CEP {code} não foi encontrado. Diga isso e não invente endereço.]"
        raise
    street = sanitize(data.get("street"), 80)
    parts = [p for p in (street, sanitize(data.get("neighborhood"), 60),
                         f"{sanitize(data.get('city'), 60)} ({sanitize(data.get('state'), 2)})") if p]
    return f"[CEP {code}: {', '.join(parts)}. {DATA_NOTE}]"


def _cnpj(words: str, urlopen) -> str:
    code = _digits(words)
    if len(code) != 14:
        return "[Não entendi o CNPJ: precisa ter catorze dígitos. Peça para o senhor repetir, dígito por dígito.]"
    try:
        data = get_json(f"{BASE}/cnpj/v1/{code}", urlopen)
    except urllib.error.HTTPError as exc:
        if exc.code in (400, 404):
            return f"[O CNPJ {code} não foi encontrado ou é inválido. Diga isso e não invente.]"
        raise
    fields = [  # lista fixa: nada além disto sai da resposta
        ("razão social", data.get("razao_social"), 80), ("nome fantasia", data.get("nome_fantasia"), 60),
        ("situação", data.get("descricao_situacao_cadastral"), 30),
        ("município", f"{data.get('municipio') or ''} ({data.get('uf') or ''})", 60),
        ("atividade principal", data.get("cnae_fiscal_descricao"), 80), ("porte", data.get("porte"), 30),
    ]
    body = "; ".join(f"{label}: {sanitize(value, limit)}" for label, value, limit in fields if value)
    return f"[CNPJ {code}: {body}. {DATA_NOTE}]"


def _holidays(words: str, urlopen, today: date) -> str:
    year = int(m[0]) if (m := re.search(r"\b20\d\d\b", words_to_digits(words))) else today.year
    data = get_json(f"{BASE}/feriados/v1/{year}", urlopen)
    upcoming = [h for h in data if h["date"] >= today.isoformat()] if year == today.year else data
    if not upcoming and year == today.year:  # fim do ano: olha o próximo
        upcoming = get_json(f"{BASE}/feriados/v1/{year + 1}", urlopen)
    if re.search(r"semana|proximos dias|essa semana|nesta semana", words):
        limit = date.fromordinal(today.toordinal() + 7).isoformat()
        picked = [h for h in upcoming if h["date"] <= limit]
        if not picked:
            return f"[Nenhum feriado nacional nos próximos sete dias. {DATA_NOTE}]"
    else:
        picked = upcoming[:1] if year == today.year else upcoming[:12]
    lines = "; ".join(f"{sanitize(h['name'], 50)} em {h['date']} ({sanitize(h['weekday'], 20)})" for h in picked[:12])
    return f"[Feriados nacionais: {lines}. {DATA_NOTE}]"


def brasil_context(text: str, urlopen=urllib.request.urlopen, today: date | None = None) -> str:
    words = plain(text)
    started = time.monotonic()
    try:
        if _CEP.search(words):
            result = _cep(words, urlopen)
        elif _CNPJ.search(words):
            result = _cnpj(words, urlopen)
        elif _HOLIDAY.search(words):
            result = _holidays(words, urlopen, today or datetime.now(TZ).date())
        else:
            return ""
    except Exception as exc:
        log.warning("BrasilAPI falhou após %.1f s: %r", time.monotonic() - started, exc)
        return unavailable("dados da BrasilAPI")
    log.info("BrasilAPI consultada em %.1f s", time.monotonic() - started)
    return result
