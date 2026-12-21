"""Cotação de moedas em reais pela AwesomeAPI (gratuita; sem chave a resposta fica 1 min em cache)."""

from __future__ import annotations

import logging
import re
import time
import urllib.request

from ultro.core.ptnum import plain
from ultro.tools.http import DATA_NOTE, get_json, unavailable

log = logging.getLogger("ultro.quotes")

URL = "https://economia.awesomeapi.com.br/json/last/"
_TRIGGER = re.compile(r"dolar|euro|bitcoin|\bbtc\b|cotacao|libra esterlina|\bmoedas?\b|\biene|peso argentino")
_CURRENCIES = (  # trecho falado -> (código, nome falado)
    (r"dolar", ("USD", "dólar")), (r"euro", ("EUR", "euro")), (r"bitcoin|\bbtc\b", ("BTC", "bitcoin")),
    (r"libra esterlina", ("GBP", "libra esterlina")), (r"\biene", ("JPY", "iene")),
    (r"peso argentino", ("ARS", "peso argentino")),
)
_DEFAULT = (("USD", "dólar"), ("EUR", "euro"))


def quotes_context(text: str, urlopen=urllib.request.urlopen) -> str:
    words = plain(text)
    if not _TRIGGER.search(words):
        return ""
    wanted = [c for pattern, c in _CURRENCIES if re.search(pattern, words)] or list(_DEFAULT)
    started = time.monotonic()
    try:
        data = get_json(URL + ",".join(f"{code}-BRL" for code, _ in wanted), urlopen)
        lines = []
        for code, name in wanted:
            quote = data[f"{code}BRL"]
            change = float(quote["pctChange"])
            lines.append(f"{name}: R$ {float(quote['bid']):,.2f} ({change:+.2f}% no dia, atualizado {quote['create_date'][11:16]})")
    except Exception as exc:
        log.warning("cotação falhou após %.1f s: %r", time.monotonic() - started, exc)
        return unavailable("cotação")
    log.info("cotação consultada em %.1f s", time.monotonic() - started)
    return f"[Cotação agora: {'; '.join(lines)}. {DATA_NOTE}]"
