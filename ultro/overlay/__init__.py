"""Barra fina no topo da tela que mostra o estado do Ultro (opcional: --barra).

Dois lados, em processos separados:
- este módulo (cliente): o Ultro manda estado e nível de áudio por um socket Unix. Nunca
  bloqueia e nunca levanta erro: se a barra não existe ou caiu, o Ultro segue normal;
- ultro/overlay/bar.py (servidor): janela Qt colada no topo (layer-shell), só desenha.

A barra só recebe mensagens de formato fixo (ver `parse`): estado, nível de 0 a 1, se há tarefa do Claude Code e
uma linha curta do que ele executa (comando, skill, arquivo; nunca a saída). Nada do que o Ultro ouve ou fala trafega.
"""

from __future__ import annotations

import logging
import os
import socket
import subprocess
import sys
from pathlib import Path

from ultro.core.config import ROOT

log = logging.getLogger("ultro.overlay")

STATES = ("idle", "listening", "thinking", "speaking", "error", "confirming", "alert")
QUIT = "quit"
ACTIVITY_MAX = 120  # tamanho máximo de uma linha de atividade
LOG_FILE = ROOT / "logs" / "overlay.log"
BAR_PYTHON = ROOT / ".venv-barra" / "bin" / "python"  # criado por scripts/setup-barra.sh
SHELL_PLUGIN = "wayland-shell-integration/liblayer-shell.so"
PLUGIN_DIRS = ("/usr/lib/qt6/plugins", "/usr/lib64/qt6/plugins", "/usr/lib/x86_64-linux-gnu/qt6/plugins")


class OverlayUnavailable(RuntimeError):
    """A barra não pode rodar neste ambiente (a mensagem diz o motivo)."""


def encode(kind: str, value: str | float | None = None) -> bytes:
    if kind == "level":
        return f"level:{float(value):.3f}".encode()
    if kind == "state":
        return f"state:{value}".encode()
    if kind == "job":
        return f"job:{1 if value else 0}".encode()
    if kind == "act":
        return f"act:{value}".encode()
    return kind.encode()


def parse(data: bytes) -> tuple[str, str | float | None] | None:
    """Mensagem -> (tipo, valor), ou None se não for exatamente uma das esperadas."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if text == QUIT:
        return (QUIT, None)
    kind, _, value = text.partition(":")
    if kind == "act":  # linha de atividade do Claude Code: só texto de exibição, limitado e sem caracteres de controle
        line = "".join(ch for ch in value if ch.isprintable())[:ACTIVITY_MAX]
        return ("act", line) if line else None
    if not text.isascii():
        return None
    if kind == "state" and value in STATES:
        return ("state", value)
    if kind == "job" and value in ("0", "1"):
        return ("job", int(value))
    if kind == "level":
        try:
            number = float(value)
        except ValueError:
            return None
        if number == number:  # descarta NaN
            return ("level", max(0.0, min(1.0, number)))
    return None


class NullOverlay:
    """Barra desligada: mesma interface, não faz nada."""

    def state(self, name: str) -> None: ...
    def level(self, value: float) -> None: ...
    def job(self, running: bool) -> None: ...
    def activity(self, line: str) -> None: ...
    def close(self) -> None: ...


class Overlay:
    def __init__(self, path: Path, process: subprocess.Popen | None = None) -> None:
        self.path = str(path)
        self._process = process
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self._sock.setblocking(False)

    def _send(self, data: bytes) -> None:
        try:
            self._sock.sendto(data, self.path)
        except OSError:  # barra ainda subindo, fechada ou fila cheia: o Ultro não pode parar por isso
            pass

    def state(self, name: str) -> None:
        self._send(encode("state", name))

    def level(self, value: float) -> None:
        self._send(encode("level", value))

    def job(self, running: bool) -> None:
        """Há uma tarefa do Claude Code em segundo plano (só um aviso de ligado/desligado, sem conteúdo)."""
        self._send(encode("job", running))

    def activity(self, line: str) -> None:
        """Uma linha do que o Claude Code está executando (comando, skill, arquivo). Nunca a saída das ferramentas."""
        self._send(encode("act", line[:ACTIVITY_MAX]))

    def close(self) -> None:
        """Pede para a barra fechar e, só se ela não fechar, encerra o processo que ESTE Ultro criou."""
        self._send(encode(QUIT))
        if self._process is not None:
            try:
                self._process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self._process.terminate()
        self._sock.close()
        try:  # se a barra caiu sem limpar, o socket (nosso, com o pid deste Ultro no nome) não fica
            os.unlink(self.path)
        except OSError:
            pass


def bar_python() -> str:
    if not BAR_PYTHON.is_file():
        raise OverlayUnavailable("ambiente da barra não existe: rode ./scripts/setup-barra.sh")
    return str(BAR_PYTHON)


def qt_environment() -> dict[str, str]:
    """Ambiente do processo da barra: Wayland + plugin layer-shell do sistema.

    O PySide6 traz o próprio Qt e não inclui o plugin layer-shell; usamos o do sistema
    (pacote layer-shell-qt) por um diretório de plugins só nosso, com um link para ele.
    """
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if not runtime or not os.environ.get("WAYLAND_DISPLAY"):
        raise OverlayUnavailable("a barra precisa de uma sessão Wayland (WAYLAND_DISPLAY/XDG_RUNTIME_DIR ausentes)")
    plugin = next((Path(d) / SHELL_PLUGIN for d in PLUGIN_DIRS if (Path(d) / SHELL_PLUGIN).is_file()), None)
    if plugin is None:
        raise OverlayUnavailable("plugin layer-shell não encontrado: instale o pacote layer-shell-qt")
    plugins = Path(runtime) / "ultro-qt-plugins"
    link = plugins / SHELL_PLUGIN
    link.parent.mkdir(parents=True, exist_ok=True)
    if link.is_symlink() and Path(os.readlink(link)) != plugin:
        link.unlink()
    if not link.is_symlink():
        link.symlink_to(plugin)
    return {
        **os.environ,
        "QT_QPA_PLATFORM": "wayland",
        "QT_WAYLAND_SHELL_INTEGRATION": "layer-shell",
        "QT_PLUGIN_PATH": str(plugins),
    }


def probe() -> str | None:
    """Roda a verificação do ambiente num processo à parte. Devolve o erro, ou None se está tudo certo."""
    try:
        env, python = qt_environment(), bar_python()
    except OverlayUnavailable as exc:
        return str(exc)
    result = subprocess.run(
        [python, "-m", "ultro.overlay.bar", "--probe"],
        env=env, cwd=ROOT, capture_output=True, text=True, timeout=30,
    )
    if result.returncode == 0:
        return None
    lines = (result.stderr or result.stdout).strip().splitlines()
    return lines[-1] if lines else f"código {result.returncode}"


def start() -> Overlay:
    """Abre a barra e devolve o cliente. Levanta OverlayUnavailable se não der."""
    env, python = qt_environment(), bar_python()
    path = Path(env["XDG_RUNTIME_DIR"]) / f"ultro-overlay-{os.getpid()}.sock"
    LOG_FILE.parent.mkdir(exist_ok=True)
    with LOG_FILE.open("ab") as errors:
        process = subprocess.Popen(
            [python, "-m", "ultro.overlay.bar", str(path), str(os.getpid())],
            env=env, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors,
        )
    log.info("barra iniciada (pid %d)", process.pid)
    return Overlay(path, process)
