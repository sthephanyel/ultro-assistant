"""Estado da máquina: memória, CPU, disco, bateria e uptime. Só leitura, lendo /proc e /sys (Linux).

O Docker tem ferramenta própria (ultro/tools/docker.py).
"""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

from ultro.core.ptnum import plain, spell

_TRIGGER = re.compile(
    r"como esta (o |a |meu |minha )*(computador|maquina|pc|sistema|notebook|servidor)|memoria ram|uso de memoria"
    r"|memoria do (computador|sistema|pc)|\bcpu\b|processador|espaco (em|no|do) disco|\bdisco\b|bateria"
    r"|\buptime\b|ligado ha|esta ligado"
)


def _meminfo(proc: Path) -> str | None:
    try:
        values = {line.split(":")[0]: int(line.split()[1]) for line in (proc / "meminfo").read_text().splitlines()}
        total, free = values["MemTotal"] / 1048576, values["MemAvailable"] / 1048576
    except (OSError, KeyError, ValueError, IndexError):
        return None
    return f"memória: {total - free:.1f} de {total:.1f} gigabytes em uso, {free:.1f} livres"


def _load(proc: Path) -> str | None:
    try:
        one, five, _ = (proc / "loadavg").read_text().split()[:3]
    except (OSError, ValueError):
        return None
    return f"carga do processador: {one} (um minuto), {five} (cinco minutos), com {os.cpu_count()} núcleos"


def _disk() -> str | None:
    try:
        usage = shutil.disk_usage(Path.home())
    except OSError:
        return None
    return f"disco: {usage.used / 2**30:.0f} de {usage.total / 2**30:.0f} gigabytes usados, {usage.free / 2**30:.0f} livres"


def _uptime(proc: Path) -> str | None:
    try:
        seconds = int(float((proc / "uptime").read_text().split()[0]))
    except (OSError, ValueError, IndexError):
        return None
    days, rest = divmod(seconds, 86400)
    hours = rest // 3600
    parts = [f"{spell(days)} dia{'s' if days != 1 else ''}"] if days else []
    parts.append("uma hora" if hours == 1 else f"{spell(hours)} horas")
    return "ligado há " + " e ".join(parts)


def _battery(sys_dir: Path) -> str | None:
    for supply in sorted(sys_dir.glob("BAT*")):
        try:
            capacity = (supply / "capacity").read_text().strip()
            status = (supply / "status").read_text().strip()
        except OSError:
            continue
        names = {"Charging": "carregando", "Discharging": "na bateria", "Full": "cheia", "Not charging": "conectada"}
        return f"bateria: {capacity} por cento, {names.get(status, status)}"
    return None


def system_context(text: str, proc: Path = Path("/proc"), sys_dir: Path = Path("/sys/class/power_supply")) -> str:
    words = plain(text)
    if not _TRIGGER.search(words):
        return ""
    parts = [p for p in (_meminfo(proc), _load(proc), _disk(), _uptime(proc), _battery(sys_dir)) if p]
    if not parts:
        return "[Não consegui ler o estado da máquina agora. Diga isso e não invente números.]"
    return "[Estado da máquina: " + "; ".join(parts) + ". (dados do sistema, números por extenso)]"
