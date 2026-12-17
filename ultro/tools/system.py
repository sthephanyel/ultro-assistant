"""Estado da máquina: memória, CPU, disco, bateria, uptime e contêineres Docker. Só leitura.

Lê /proc e /sys (Linux) e, só se a fala citar Docker, roda `docker ps` com argumentos
fixos, sem shell e com prazo curto.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
from pathlib import Path

from ultro.ptnum import plain, spell

log = logging.getLogger("ultro.system")

_TRIGGER = re.compile(
    r"como esta (o |a |meu |minha )*(computador|maquina|pc|sistema|notebook|servidor)|memoria ram|uso de memoria"
    r"|memoria do (computador|sistema|pc)|\bcpu\b|processador|espaco (em|no|do) disco|\bdisco\b|bateria"
    r"|\buptime\b|ligado ha|esta ligado|docker|conteiner|container"
)
_DOCKER = re.compile(r"docker|conteiner|container")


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


def _docker(run=subprocess.run) -> str:
    try:
        result = run(["docker", "ps", "--format", "{{.Names}}: {{.Status}}"], capture_output=True, text=True,
                     timeout=3, shell=False, env={"PATH": os.environ.get("PATH", "")})
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("docker indisponível: %r", exc)
        return "docker: não consegui consultar"
    if result.returncode != 0:
        return "docker: não consegui consultar (o serviço pode estar parado)"
    lines = [re.sub(r"[\[\]]", "", l)[:80] for l in result.stdout.splitlines() if l.strip()]
    if not lines:
        return "docker: nenhum contêiner rodando"
    return f"docker: {len(lines)} contêiner(es) rodando: " + "; ".join(lines[:8])


def system_context(text: str, proc: Path = Path("/proc"), sys_dir: Path = Path("/sys/class/power_supply"),
                   run=subprocess.run) -> str:
    words = plain(text)
    if not _TRIGGER.search(words):
        return ""
    if _DOCKER.search(words):
        return f"[Estado da máquina: {_docker(run)}. (dados do sistema, números por extenso)]"
    parts = [p for p in (_meminfo(proc), _load(proc), _disk(), _uptime(proc), _battery(sys_dir)) if p]
    if not parts:
        return "[Não consegui ler o estado da máquina agora. Diga isso e não invente números.]"
    return "[Estado da máquina: " + "; ".join(parts) + ". (dados do sistema, números por extenso)]"
