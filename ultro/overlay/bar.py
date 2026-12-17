"""Processo da barra: janela fina colada no topo da tela (Wayland, layer-shell). Só desenha.

Uso interno: python -m ultro.overlay.bar <socket> <pid do Ultro>   |   --probe

Por que layer-shell: é o protocolo que o KDE/Hyprland/Sway oferecem para barras e painéis
(sempre por cima, sem moldura, sem foco, fora da barra de tarefas). Qt não expõe isso em
Python, então chamamos a API C++ do layer-shell-qt (símbolos exportados) por ctypes.
"""

from __future__ import annotations

import ctypes
import math
import os
import signal
import socket
import sys
import time

from ultro.overlay import QUIT, parse
from ultro.overlay.motion import smooth

BAR_HEIGHT = 6
COLORS = {  # estado -> (R, G, B)
    "idle": (120, 130, 140),
    "listening": (61, 220, 132),
    "thinking": (255, 190, 40),
    "speaking": (0, 200, 255),
    "error": (255, 70, 70),
    "confirming": (90, 140, 255),  # há uma ação esperando o seu "sim, pode ir"
    "alert": (190, 110, 255),  # timer/lembrete venceu
}
FADE_SECONDS = 0.18  # a forma de um estado novo aparece em fade-in e a cor desliza até a nova
COLOR_RATE = 0.22  # fração do caminho até a cor-alvo por quadro (~150 ms para chegar)
BREATH_SECONDS = 4.0  # ciclo da "respiração" da linha em repouso
CONFIRM_SECONDS = 1.6  # pulso lento: esperando você
ALERT_SECONDS = 0.6  # pulso rápido: chamando sua atenção
ERROR_HOLD = 1.5  # segundos que o vermelho fica visível antes de outro estado assumir
MIN_METER = 0.015  # fração da largura sempre acesa: mostra que está vivo mesmo em silêncio
ANCHOR_TOP, ANCHOR_LEFT, ANCHOR_RIGHT = 1, 4, 8
LAYER_OVERLAY = 3

_LIB = "libLayerShellQtInterface.so.6"
_GET = "_ZN12LayerShellQt6Window3getEP7QWindow"
_SET_ANCHORS = "_ZN12LayerShellQt6Window10setAnchorsE6QFlagsINS0_6AnchorEE"
_SET_LAYER = "_ZN12LayerShellQt6Window8setLayerENS0_5LayerE"
_SET_ZONE = "_ZN12LayerShellQt6Window16setExclusiveZoneEi"


def configure_layer_shell(window, shiboken) -> None:
    """Ancora a janela no topo, em largura total, na camada acima de tudo, sem reservar espaço."""
    lib = ctypes.CDLL(_LIB)
    get = getattr(lib, _GET)
    get.restype, get.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
    target = get(shiboken.getCppPointer(window)[0])
    if not target:
        raise RuntimeError("layer-shell não está ativo neste Qt")
    for name, value in ((_SET_ANCHORS, ANCHOR_TOP | ANCHOR_LEFT | ANCHOR_RIGHT), (_SET_LAYER, LAYER_OVERLAY), (_SET_ZONE, -1)):
        func = getattr(lib, name)
        func.argtypes = [ctypes.c_void_p, ctypes.c_int]
        func(target, value)


def probe() -> int:
    """Confere que este PySide6 consegue carregar o layer-shell do sistema (versões de Qt iguais)."""
    import PySide6
    from PySide6.QtCore import QRectF

    ctypes.CDLL(_LIB)
    # PySide6 6.12 em Python < 3.12 decrementa a contagem de None a cada método que retorna
    # vazio e derruba o processo minutos depois; a barra desenha 60 vezes por segundo.
    rect, before = QRectF(), sys.getrefcount(None)
    for _ in range(1000):
        rect.setWidth(1.0)
    if sys.getrefcount(None) != before:
        print(f"PySide6 vaza referência de None no Python {sys.version.split()[0]}: use Python 3.12 ou mais novo",
              file=sys.stderr)
        return 1
    print(f"ok: PySide6 {PySide6.__version__} + layer-shell, Python {sys.version.split()[0]}")
    return 0


def run(socket_path: str, parent_pid: int) -> int:
    import shiboken6
    from PySide6.QtCore import QRectF, Qt, QSocketNotifier, QTimer
    from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainter
    from PySide6.QtWidgets import QApplication, QWidget

    def wave(period: float) -> float:
        """Senoide de 0 a 1 com o período dado, em segundos."""
        return 0.5 + 0.5 * math.sin(2 * math.pi * time.monotonic() / period)

    class Bar(QWidget):
        def __init__(self) -> None:
            super().__init__()
            self.state, self.state_since, self.error_until = "idle", time.monotonic(), 0.0
            self.target = self.shown = 0.0
            self.color = [float(c) for c in COLORS["idle"]]
            self.fade = 1.0
            self.last_tick = time.monotonic()
            self.setAttribute(Qt.WA_TranslucentBackground)
            self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
            self.resize(100, BAR_HEIGHT)

        def apply(self, kind: str, value) -> None:
            if kind == "level":
                self.target = value
            elif kind == "state":
                now = time.monotonic()
                if self.state == "error" and now < self.error_until:
                    return  # o vermelho não pode piscar e sumir sem ninguém ver
                if value == self.state:
                    return
                if value == "error":
                    self.error_until = now + ERROR_HOLD
                self.state, self.state_since, self.target, self.fade = value, now, 0.0, 0.0

        def tick(self) -> None:
            now = time.monotonic()
            self.fade = min(1.0, self.fade + (now - self.last_tick) / FADE_SECONDS)
            self.last_tick = now
            goal = COLORS[self.state]
            self.color = [c + (g - c) * COLOR_RATE for c, g in zip(self.color, goal)]
            self.shown = smooth(self.shown, self.target)
            if self.state in ("thinking", "idle", "error", "alert"):
                self.target = 0.0
            self.update()

        def paintEvent(self, _event) -> None:
            # drawRect com brush: o fillRect(QRectF, gradiente) do PySide6 6.12.0 derrubou o processo
            # com "none_dealloc" (contagem de referência); este caminho de código não tem o problema.
            painter = QPainter(self)
            try:
                self._paint(painter)
            finally:
                painter.end()

        def _paint(self, painter) -> None:
            painter.setPen(Qt.NoPen)
            width, height = self.width(), self.height()
            red, green, blue = (int(c) for c in self.color)
            fade = self.fade * self.fade * (3 - 2 * self.fade)  # suaviza o começo e o fim do fade

            # linha de base: em repouso (ocioso/ouvindo em silêncio) "respira" devagar, mostrando que está vivo
            rest = (1.0 - self.shown) if self.state in ("idle", "listening") else 0.0
            alpha = 45 + (70 * wave(BREATH_SECONDS) * rest if rest else 35)
            painter.setBrush(QBrush(QColor(red, green, blue, int(alpha))))
            painter.drawRect(QRectF(0, 0, width, 2))

            mod = 1.0  # modulação do brilho do trecho principal
            if self.state == "thinking":  # trecho que vai e volta
                seg = width * 0.22
                phase = ((time.monotonic() - self.state_since) * 0.8) % 2
                x = (phase if phase <= 1 else 2 - phase) * (width - seg)
                left, right = x, x + seg
            elif self.state == "error":
                left, right = 0.0, float(width)
            elif self.state == "alert":  # faixa cheia pulsando rápido
                left, right = 0.0, float(width)
                mod = 0.35 + 0.65 * wave(ALERT_SECONDS)
            elif self.state == "confirming":  # trecho central pulsando devagar; cresce se você falar
                half = width * max(0.3, self.shown) / 2
                left, right = width / 2 - half, width / 2 + half
                mod = 0.45 + 0.55 * wave(CONFIRM_SECONDS)
            elif self.state == "idle":
                return
            else:  # ouvindo/falando: medidor central que cresce com o volume
                half = width * max(MIN_METER, self.shown) / 2
                left, right = width / 2 - half, width / 2 + half

            gradient = QLinearGradient(left, 0, right, 0)
            edge, core = QColor(red, green, blue, 0), QColor(red, green, blue, int(235 * fade * mod))
            gradient.setColorAt(0.0, edge)
            gradient.setColorAt(0.25, core)
            gradient.setColorAt(0.75, core)
            gradient.setColorAt(1.0, edge)
            painter.setBrush(QBrush(gradient))
            painter.drawRect(QRectF(left, 0, right - left, height))

    app = QApplication(sys.argv[:1])
    bar = Bar()
    bar.winId()  # cria a janela nativa; o layer-shell lê as opções ao mostrar
    configure_layer_shell(bar.windowHandle(), shiboken6)
    bar.show()

    if os.path.exists(socket_path):
        os.unlink(socket_path)  # sobra de uma execução anterior do MESMO pid
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    sock.bind(socket_path)
    sock.setblocking(False)

    def drain() -> None:
        while True:
            try:
                data = sock.recv(256)
            except BlockingIOError:
                return
            message = parse(data)
            if message is None:
                continue
            if message[0] == QUIT:
                app.quit()
                return
            bar.apply(*message)

    notifier = QSocketNotifier(sock.fileno(), QSocketNotifier.Read)
    notifier.activated.connect(drain)

    timer = QTimer()
    timer.timeout.connect(bar.tick)
    timer.start(16)
    watchdog = QTimer()  # o Ultro morreu sem avisar (kill, queda): a barra não fica órfã na tela
    watchdog.timeout.connect(lambda: app.quit() if os.getppid() != parent_pid else None)
    watchdog.start(1000)

    # Ctrl+C no terminal chega à barra também (mesmo grupo de processos), e o kill/timeout manda SIGTERM:
    # em ambos fecha limpo, apagando o socket em vez de morrer na hora.
    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, lambda *_: app.quit())

    try:
        return app.exec()
    finally:
        sock.close()
        if os.path.exists(socket_path):
            os.unlink(socket_path)


if __name__ == "__main__":
    if sys.argv[1:] == ["--probe"]:
        sys.exit(probe())
    if len(sys.argv) != 3:
        sys.exit("uso interno: python -m ultro.overlay.bar <socket> <pid>")
    sys.exit(run(sys.argv[1], int(sys.argv[2])))
