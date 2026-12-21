"""Última versão de pacotes no PyPI e no npm (APIs públicas, sem chave)."""

from __future__ import annotations

import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from ultro.core.ptnum import plain
from ultro.tools.http import DATA_NOTE, get_json, sanitize, unavailable

log = logging.getLogger("ultro.packages")

PYPI = "https://pypi.org/pypi/{}/json"
NPM = "https://registry.npmjs.org/{}/latest"

_TRIGGER = re.compile(r"\b(ultima|nova|atual|mais recente)\b.{0,12}\bversao\b|\bversao\b.{0,12}\b(ultima|atual|mais recente)\b"
                      r"|qual (a )?versao (do|da|de)\b")
_NAME = re.compile(r"\bversao (?:mais recente |atual |ultima )?(?:do|da|de|dos|das)\s+(?:pacote\s+|biblioteca\s+|lib\s+)?(.+)")
_STOP = {"no", "na", "do", "pelo", "pip", "npm", "pypi", "python", "node", "nodejs", "javascript", "hoje", "agora",
         "por", "favor", "senhor", "para", "e", "que", "esta", "est"}
_VALID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,60}$")  # o nome vai na URL: nada fora disto passa


def extract_name(words: str) -> list[str]:
    """Candidatos a nome de pacote citados na fala ("fast api" -> fastapi, fast-api)."""
    match = _NAME.search(words) or re.search(r"\b(?:ultima|nova|atual) versao\s+(?:do|da|de)\s+(.+)", words)
    if not match:
        return []
    kept = []
    for word in match.group(1).split():
        word = word.strip(".,;:!?")
        if word in _STOP:
            break
        kept.append(word)
    kept = kept[:3]
    if not kept:
        return []
    candidates = ["".join(kept), "-".join(kept)] if len(kept) > 1 else kept
    return [c for c in dict.fromkeys(candidates) if _VALID.match(c)]


def _registries(words: str) -> list[str]:
    if re.search(r"\bnpm\b|\bnode(js)?\b|javascript|\byarn\b", words):
        return ["npm"]
    if re.search(r"\bpip\b|pypi|python", words):
        return ["pypi"]
    return ["pypi", "npm"]


def _lookup(registry: str, name: str, urlopen) -> str | None:
    url = (PYPI if registry == "pypi" else NPM).format(urllib.parse.quote(name, safe=""))
    try:
        data = get_json(url, urlopen)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    version = data["info"]["version"] if registry == "pypi" else data["version"]
    return f"{sanitize(name, 60)} {sanitize(version, 30)} no {'PyPI' if registry == 'pypi' else 'npm'}"


def packages_context(text: str, urlopen=urllib.request.urlopen) -> str:
    words = plain(text)
    if not _TRIGGER.search(words):
        return ""
    names = extract_name(words)
    if not names:
        return "[Não entendi de qual pacote o senhor quer a versão. Peça para repetir o nome.]"
    started = time.monotonic()
    try:
        for registry in _registries(words):
            for name in names:
                found = _lookup(registry, name, urlopen)
                if found:
                    log.info("pacote consultado em %.1f s (%s)", time.monotonic() - started, registry)
                    return f"[Última versão publicada: {found}. {DATA_NOTE}]"
    except Exception as exc:
        log.warning("consulta de pacote falhou após %.1f s: %r", time.monotonic() - started, exc)
        return unavailable("versão do pacote")
    return f"[Não encontrei o pacote \"{sanitize(names[0], 40)}\" nos registros consultados. Diga isso e não invente versão.]"
