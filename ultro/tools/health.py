"""Healthcheck das URLs que VOCÊ cadastra em urls.txt: "o site X está no ar?". Só leitura (um GET, sem ler o corpo).

Linha do arquivo: `nome falado = https://exemplo.com/health` (http ou https; pode ser localhost ou rede interna).
Diga: "o api está no ar?" ou "meus sites estão no ar?" (todos os cadastrados, até MAX_CHECKS).

Válvulas:
- a fala só escolhe ENTRE os nomes do arquivo; nunca vira URL, e a URL nunca é falada;
- GET sem cabeçalhos de credencial, sem seguir redirecionamentos (3xx conta como no ar), sem proxy do ambiente, prazo
  de 4 s por URL (em paralelo), e o corpo da resposta nunca é lido.
"""

from __future__ import annotations

import logging
import re
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

from ultro.core.config import ROOT
from ultro.core.ptnum import plain, spell
from ultro.tools.http import sanitize
from ultro.tools.named import load_named, pick

log = logging.getLogger("ultro.health")

URLS_FILE = ROOT / "urls.txt"
TIMEOUT = 4.0
MAX_CHECKS = 8

_TRIGGER = re.compile(
    r"no ar\b|fora do ar|fora de ar|\bonline\b|\boffline\b|health ?check|esta (respondendo|funcionando|vivo|caido|de pe)|"
    r"\bcaiu\b|\bcaido\b|responde\b|respondendo"
)
_ALL = re.compile(r"\b(todos|todas|meus|minhas)\b.*\b(sites?|servicos?|urls?|apis?|servidores)\b")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _valid(value: str) -> bool:
    parts = urlsplit(value)
    return parts.scheme in ("http", "https") and bool(parts.hostname)


def check_url(url: str, opener=None) -> tuple[str, int | None, int]:
    """(resultado, status HTTP ou None, milissegundos); resultado: 'up', 'error' ou 'down'."""
    opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
    request = urllib.request.Request(url, method="GET", headers={"User-Agent": "ultro-healthcheck"})
    start = time.monotonic()
    try:
        with opener.open(request, timeout=TIMEOUT) as response:
            status = response.status
    except urllib.error.HTTPError as exc:
        status = exc.code
        exc.close()
    except (OSError, ValueError) as exc:
        log.info("healthcheck sem resposta: %s", type(exc).__name__)
        return "down", None, int((time.monotonic() - start) * 1000)
    elapsed = int((time.monotonic() - start) * 1000)
    return ("up" if status < 400 else "error"), status, elapsed


def describe(name: str, result: tuple[str, int | None, int]) -> str:
    kind, status, ms = result
    label = sanitize(name, 40)
    if kind == "down":
        return f"{label}: sem resposta (recusou a conexão ou passou de {spell(int(TIMEOUT))} segundos)"
    if kind == "error":
        return f"{label}: respondeu com erro, código {status}, em {spell(ms)} milissegundos"
    return f"{label}: no ar, código {status}, em {spell(ms)} milissegundos"


def health_context(text: str, path=None, opener=None) -> str:
    words = plain(text)
    if not _TRIGGER.search(words):
        return ""
    entries = load_named(URLS_FILE if path is None else path, _valid)
    if not entries:
        return ""
    one = pick(words, entries)
    if one is not None:
        chosen = [one]
    elif _ALL.search(words):
        chosen = list(entries.values())[:MAX_CHECKS]
    else:
        return ""
    with ThreadPoolExecutor(max_workers=len(chosen)) as pool:
        results = list(pool.map(lambda item: check_url(item[1], opener), chosen))
    lines = "; ".join(describe(name, result) for (name, _), result in zip(chosen, results))
    return f"[Healthcheck agora: {lines}. (verificado agora pelo sistema, números por extenso)]"
