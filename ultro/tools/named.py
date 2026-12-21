"""Listas pessoais "nome falado = valor" (logs.txt, urls.txt), usadas pelas ferramentas de desenvolvimento.

A fala só ESCOLHE entre os nomes escritos no arquivo, que só você edita: nunca monta caminho, unidade ou URL.
Linhas inválidas (sem "=", ou reprovadas por `validate`) são ignoradas.
"""

from __future__ import annotations

import re
from pathlib import Path

from ultro.core.ptnum import plain

MAX_ENTRIES = 50


def tokens(text: str) -> list[str]:
    return [t for t in re.split(r"\W+", plain(text)) if t]


def load_named(path: Path, validate=None) -> dict[str, tuple[str, str]]:
    """nome normalizado -> (nome como escrito, valor)."""
    entries: dict[str, tuple[str, str]] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return entries
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        name, value = name.strip(), value.strip()
        key = " ".join(tokens(name))
        if not key or not value or (validate and not validate(value)):
            continue
        entries[key] = (name, value)
        if len(entries) >= MAX_ENTRIES:
            break
    return entries


def pick(words: str, entries: dict[str, tuple[str, str]]) -> tuple[str, str] | None:
    """Entrada cujo nome inteiro (todas as palavras) aparece na fala; o nome mais longo vence."""
    spoken = set(tokens(words))
    for key in sorted(entries, key=lambda k: (-len(k), k)):
        if all(token in spoken for token in key.split()):
            return entries[key]
    return None

