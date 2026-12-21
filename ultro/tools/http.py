"""Auxiliares das ferramentas que consultam a internet."""

from __future__ import annotations

import json
import urllib.request

from ultro.core.common import DATA_NOTE, sanitize  # noqa: F401  (reexportados para as ferramentas)

TIMEOUT = 4.0  # por consulta; soma-se ao tempo do modelo (voz)
MAX_BYTES = 2_000_000  # resposta maior que isso é lida só até aqui

def get_json(url: str, urlopen=urllib.request.urlopen, headers: dict | None = None, timeout: float = TIMEOUT):
    request = urllib.request.Request(
        url, headers={"User-Agent": "ultro-assistente/1.0", "Accept": "application/json", **(headers or {})}
    )
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read(MAX_BYTES))


def post_json(url: str, body: dict, urlopen=urllib.request.urlopen, headers: dict | None = None, timeout: float = TIMEOUT):
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={"User-Agent": "ultro-assistente/1.0", "Accept": "application/json",
                 "Content-Type": "application/json", **(headers or {})},
    )
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read(MAX_BYTES))


def unavailable(what: str) -> str:
    return (
        f"[A consulta de {what} FALHOU agora. Diga que não conseguiu consultar "
        "e não invente dados.]"
    )


