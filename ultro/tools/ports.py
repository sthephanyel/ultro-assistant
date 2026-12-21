"""Portas TCP em escuta e o processo dono: "o que está na porta 8000?". Só leitura (`ss`, argumentos fixos, sem shell).

Diga: "o que está usando a porta oito mil?" ou "quais portas estão abertas?".

Válvulas: `ss -H -ltnp` com prazo de 5 s; só nome do processo e PID (nunca a linha de comando, que pode ter senha);
processos de outros usuários aparecem sem nome, porque o `ss` não os mostra.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess

from ultro.core.ptnum import plain, words_to_digits
from ultro.tools.http import sanitize

log = logging.getLogger("ultro.ports")

TIMEOUT = 5.0
MAX_LIST = 10

_PORT = re.compile(r"\bporta\s+(\d{1,5})\b")
_LIST = re.compile(r"\bportas\b.*\b(abertas|escuta|escutando|ouvindo|em uso|ocupadas)\b|\bquais portas\b|\bportas (abertas|em uso)\b")
_ASK = re.compile(r"\b(o que|quem|qual|que|processo|usando|usa|ouvindo|escutando|ocupando|rodando|aberta|livre|ocupada|em uso)\b")
_PROC = re.compile(r'\("([^"]+)",pid=(\d+)')


def listening(run=subprocess.run) -> list[tuple[int, str, str, int | None]]:
    """(porta, endereço, processo, pid) de cada porta TCP em escuta."""
    result = run(["ss", "-H", "-ltnp"], capture_output=True, text=True, timeout=TIMEOUT, shell=False, errors="replace",
                 env={"PATH": os.environ.get("PATH", ""), "LC_ALL": "C"})
    if result.returncode != 0:
        raise RuntimeError("ss falhou")
    rows: dict[tuple[int, bool], tuple[str, str, int | None]] = {}  # IPv4 e IPv6 da mesma porta viram uma linha só
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) < 5 or ":" not in fields[3]:
            continue
        address, _, port = fields[3].rpartition(":")
        if not port.isdigit():
            continue
        match = _PROC.search(line)
        address = address.strip("[]")
        owner = (match.group(1), int(match.group(2))) if match else ("", None)
        key = (int(port), address in ("127.0.0.1", "::1"))
        rows.setdefault(key, (address, *owner))
    return sorted((port, *rest) for (port, _), rest in rows.items())


def _scope(address: str) -> str:
    return "só local" if address in ("127.0.0.1", "::1") else "exposta na rede"


def _row(port: int, address: str, name: str, pid: int | None) -> str:
    who = f"{sanitize(name, 40)} (pid {pid})" if name else "processo de outro usuário"
    return f"porta {port}: {who}, {_scope(address)}"


def ports_context(text: str, run=subprocess.run) -> str:
    words = words_to_digits(plain(text))
    wanted = _PORT.search(words)
    if wanted is None and not _LIST.search(words):
        return ""
    if wanted is not None and not _ASK.search(words):
        return ""
    try:
        rows = listening(run)
    except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
        log.warning("ss indisponível: %r", exc)
        return "[A consulta às portas FALHOU agora. Diga que não conseguiu e não invente.]"
    if wanted is not None:
        port = int(wanted.group(1))
        found = [_row(*r) for r in rows if r[0] == port]
        body = "; ".join(found) if found else f"porta {port}: ninguém escutando (livre)"
    else:
        body = "; ".join(_row(*r) for r in rows[:MAX_LIST]) or "nenhuma porta TCP em escuta"
        if len(rows) > MAX_LIST:
            body += f"; e mais {len(rows) - MAX_LIST}"
    return f"[Portas TCP: {body}. (dados do sistema, números por extenso)]"
