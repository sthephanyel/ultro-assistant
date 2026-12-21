"""Estado de serviços (GitHub e Cloudflare) pelas páginas públicas de status (Statuspage).

Útil para separar "o problema é meu" de "o provedor caiu". O OpenRouter não entra: a
página de status dele nega acesso automatizado (HTTP 403).
"""

from __future__ import annotations

import logging
import re
import time
import urllib.request

from ultro.core.ptnum import plain
from ultro.tools.http import DATA_NOTE, get_json, sanitize

log = logging.getLogger("ultro.status")

SERVICES = {
    "GitHub": ("github", "https://www.githubstatus.com/api/v2/status.json"),
    "Cloudflare": ("cloudflare", "https://www.cloudflarestatus.com/api/v2/status.json"),
}
_TRIGGER = re.compile(r"fora do ar|\bcaiu\b|esta (funcionando|instavel|fora|com problema)|status do|esta (off|down)|instabilidade")
_INDICATORS = {"none": "operando normalmente", "minor": "com instabilidade leve", "major": "com problema grave",
               "critical": "com problema crítico", "maintenance": "em manutenção"}


def status_context(text: str, urlopen=urllib.request.urlopen) -> str:
    words = plain(text)
    if not _TRIGGER.search(words):
        return ""
    named = [name for name, (key, _) in SERVICES.items() if key in words]
    if not named:
        return ""  # "caiu"/"fora do ar" sem citar o serviço: não vale consultar às cegas
    lines = []
    for name in named:
        started = time.monotonic()
        try:
            data = get_json(SERVICES[name][1], urlopen)["status"]
            state = _INDICATORS.get(data.get("indicator"), sanitize(data.get("description"), 60))
            lines.append(f"{name}: {state}")
        except Exception as exc:
            log.warning("status de %s falhou após %.1f s: %r", name, time.monotonic() - started, exc)
            lines.append(f"{name}: não consegui consultar")
    return f"[Estado dos serviços agora: {'; '.join(lines)}. {DATA_NOTE}]"
