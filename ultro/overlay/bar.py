"""Processo da barra: linha fina no topo da tela que abre num painel quando o mouse passa (Wayland, layer-shell).

Uso interno: python -m ultro.overlay.bar <socket> <pid do Ultro>   |   --probe   |   --demo [open] [job] [main|menu|integrations] [segundos]

Por que layer-shell: é o protocolo que o KDE/Hyprland/Sway oferecem para barras e painéis
(sempre por cima, sem moldura, sem foco, fora da barra de tarefas). Qt não expõe isso em
Python, então chamamos a API C++ do layer-shell-qt (símbolos exportados) por ctypes.
"""

from __future__ import annotations

import ctypes
import collections
import math
import os
import signal
import socket
import sys
import time

from ultro.overlay import QUIT, layout, parse
from ultro.overlay.hover import Reveal
from ultro.overlay.motion import smooth

COLORS = {  # estado -> (R, G, B)
    "idle": (120, 130, 140),
    "listening": (61, 220, 132),
    "thinking": (255, 190, 40),
    "speaking": (0, 200, 255),
    "error": (255, 70, 70),
    "confirming": (90, 140, 255),  # há uma ação esperando o seu "sim, pode ir"
    "alert": (190, 110, 255),  # timer/lembrete venceu
}
LABELS = {
    "idle": "Em espera", "listening": "Ouvindo", "thinking": "Pensando", "speaking": "Falando",
    "error": "Erro", "confirming": "Aguardando o seu \"sim\"", "alert": "Lembrete",
}
NOT_CONFIGURED_SECONDS = 3.0  # quanto tempo o aviso "ainda não foi configurado" fica no painel
METER_BARS = 14
LOOP_SECONDS = 2.2  # uma volta do trecho de luz na borda do painel (estado "pensando")
LOOP_TAIL = 0.28  # tamanho da cauda, em fração do perímetro
FADE_SECONDS = 0.18  # a forma de um estado novo aparece em fade-in e a cor desliza até a nova
COLOR_RATE = 0.22  # fração do caminho até a cor-alvo por quadro (~150 ms para chegar)
BREATH_SECONDS = 4.0  # ciclo da "respiração" da linha em repouso
CONFIRM_SECONDS = 1.6  # pulso lento: esperando você
ALERT_SECONDS = 0.6  # pulso rápido: chamando sua atenção
ERROR_HOLD = 1.5  # segundos que o vermelho fica visível antes de outro estado assumir
MIN_METER = 0.015  # fração da largura sempre acesa: mostra que está vivo mesmo em silêncio
ANCHOR_TOP = 1
KEYBOARD_NONE = 0
LAYER_OVERLAY = 3

_LIB = "libLayerShellQtInterface.so.6"
_GET = "_ZN12LayerShellQt6Window3getEP7QWindow"
_SET_ANCHORS = "_ZN12LayerShellQt6Window10setAnchorsE6QFlagsINS0_6AnchorEE"
_SET_LAYER = "_ZN12LayerShellQt6Window8setLayerENS0_5LayerE"
_SET_ZONE = "_ZN12LayerShellQt6Window16setExclusiveZoneEi"
_SET_KEYBOARD = "_ZN12LayerShellQt6Window24setKeyboardInteractivityENS0_21KeyboardInteractivityE"


def configure_layer_shell(window, shiboken) -> None:
    """Ancora a janela só no topo (o compositor a centraliza), acima de tudo, sem reservar espaço nem pedir teclado."""
    lib = ctypes.CDLL(_LIB)
    get = getattr(lib, _GET)
    get.restype, get.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
    target = get(shiboken.getCppPointer(window)[0])
    if not target:
        raise RuntimeError("layer-shell não está ativo neste Qt")
    for name, value in ((_SET_ANCHORS, ANCHOR_TOP), (_SET_LAYER, LAYER_OVERLAY), (_SET_ZONE, -1), (_SET_KEYBOARD, KEYBOARD_NONE)):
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


def run(socket_path: str | None, parent_pid: int | None, demo: str | None = None, demo_seconds: float = 0.0,
        demo_view: str = "main", demo_job: bool = False) -> int:
    """Abre a barra. `socket_path=None` é o modo demo (sem Ultro): cicla os estados sozinho."""
    import shiboken6
    from PySide6.QtCore import QPointF, QRectF, Qt, QSocketNotifier, QTimer
    from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen, QRegion
    from PySide6.QtWidgets import QApplication, QWidget

    def wave(period: float, offset: float = 0.0) -> float:
        """Senoide de 0 a 1 com o período dado, em segundos."""
        return 0.5 + 0.5 * math.sin(2 * math.pi * (time.monotonic() + offset) / period)

    class Bar(QWidget):
        def __init__(self, width: int) -> None:
            super().__init__()
            self.pw = width
            self.reveal = Reveal()
            self.state, self.state_since, self.error_until = "idle", time.monotonic(), 0.0
            self.target = self.shown = 0.0
            self.color = [float(c) for c in COLORS["idle"]]
            self.fade = 1.0
            self.last_tick = time.monotonic()
            self.mask_rect = None
            self.activity: collections.deque = collections.deque(maxlen=layout.TERM_LINES)  # o que o Claude está executando
            self.job = False  # tarefa do Claude Code em segundo plano (ULTRO_CLAUDE): aparece uma faísca laranja girando
            self.view, self.panel_h = "main", float(layout.HEADER_H)  # tela do painel e a altura animada dela
            self.hovered: str | None = None
            self.notice, self.notice_until = "", 0.0
            self.setAttribute(Qt.WA_TranslucentBackground)
            self.setMouseTracking(True)
            self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
            self.resize(*layout.window_size(width))

        # --- estado vindo do Ultro -------------------------------------------------------------
        def apply(self, kind: str, value) -> None:
            if kind == "level":
                self.target = value
            elif kind == "job":
                if value and not self.job:
                    self.activity.clear()  # tarefa nova: terminal limpo
                self.job = bool(value)
            elif kind == "act":
                self.activity.append(value)
            elif kind == "state":
                now = time.monotonic()
                if self.state == "error" and now < self.error_until:
                    return  # o vermelho não pode piscar e sumir sem ninguém ver
                if value == self.state:
                    return
                if value == "error":
                    self.error_until = now + ERROR_HOLD
                self.state, self.state_since, self.target, self.fade = value, now, 0.0, 0.0

        # --- mouse -----------------------------------------------------------------------------
        def enterEvent(self, _event) -> None:
            self.reveal.pointer(True, time.monotonic())

        def leaveEvent(self, _event) -> None:
            self.reveal.pointer(False, time.monotonic())
            self.hovered = None

        def mouseMoveEvent(self, event) -> None:
            self.reveal.pointer(True, time.monotonic())
            self.hovered = self._target_at(event)

        def _target_at(self, event) -> str | None:
            point = event.position()
            return layout.hit(self.view, self.pw, point.x(), point.y()) if self.reveal.value >= 0.9 else None

        def mousePressEvent(self, event) -> None:
            target = self._target_at(event)
            if target == "gear":  # engrenagem: abre o menu de configurações, ou volta ao painel principal
                self.view = "main" if self.view != "main" else "menu"
            elif target == "row:pin":  # manter aberto: o painel não fecha quando o mouse sai
                self.reveal.pinned = not self.reveal.pinned
            elif target == "row:integrations":
                self.view = "integrations"
            elif target == "back":
                self.view = "menu"
            elif target and target.startswith("button:"):  # as integrações ainda não existem: o botão só avisa
                label = dict(layout.INTEGRATIONS)[target.split(":", 1)[1]]
                self.notice, self.notice_until = f"{label} ainda não foi configurado.", time.monotonic() + NOT_CONFIGURED_SECONDS

        # --- quadro ----------------------------------------------------------------------------
        def tick(self) -> None:
            now = time.monotonic()
            self.fade = min(1.0, self.fade + (now - self.last_tick) / FADE_SECONDS)
            self.last_tick = now
            goal = COLORS[self.state]
            self.color = [c + (g - c) * COLOR_RATE for c, g in zip(self.color, goal)]
            self.shown = smooth(self.shown, self.target)
            if self.state in ("thinking", "idle", "error", "alert"):
                self.target = 0.0
            self.reveal.step(now)
            if self.reveal.value == 0.0 and not self.reveal.forced:  # fechou: a próxima abertura volta ao painel principal
                self.view, self.panel_h, self.notice = "main", float(layout.HEADER_H), ""
            else:
                goal = layout.view_height(self.view, self.job)
                self.panel_h += (goal - self.panel_h) * 0.3
                if abs(goal - self.panel_h) < 0.5:
                    self.panel_h = float(goal)
            self.update_mask()
            self.update()

        def update_mask(self) -> None:
            """A região de entrada acompanha o desenho: o resto do topo da tela continua clicável."""
            handle = self.windowHandle()
            rect = layout.input_rect(self.pw, self.reveal.value, self.panel_h)
            if handle is None or rect == self.mask_rect:
                return
            self.mask_rect = rect
            handle.setMask(QRegion(round(rect.x), round(rect.y), round(rect.w), round(rect.h)))

        def paintEvent(self, _event) -> None:
            # drawRect com brush: o fillRect(QRectF, gradiente) do PySide6 6.12.0 derrubou o processo
            # com "none_dealloc" (contagem de referência); este caminho de código não tem o problema.
            painter = QPainter(self)
            try:
                painter.setRenderHint(QPainter.Antialiasing)
                self._paint(painter)
            finally:
                painter.end()

        def _paint(self, painter) -> None:
            painter.setPen(Qt.NoPen)
            red, green, blue = (int(c) for c in self.color)
            opened = layout.ease(self.reveal.value)
            pill = layout.pill_rect(self.pw, self.reveal.value, self.panel_h)
            if opened > 0:
                radius = layout.lerp(layout.RADIUS_CLOSED, layout.RADIUS_OPEN, opened)
                painter.setBrush(QBrush(QColor(16, 18, 24, int(238 * min(1.0, opened * 1.6)))))
                painter.setPen(QPen(QColor(red, green, blue, int(90 * opened)), 1))
                painter.drawRoundedRect(QRectF(pill.x, pill.y, pill.w, pill.h), radius, radius)
                painter.setPen(Qt.NoPen)
                if self.state == "thinking":  # pensando: um trecho de luz corre pela borda do painel, em volta
                    self._paint_loop(painter, QRectF(pill.x, pill.y, pill.w, pill.h), radius, opened)
            self._paint_line(painter, pill.x, pill.y, pill.w, layout.LINE_H, 1.0 - opened)
            if self.job and opened < 1.0:  # fechado: a faísca fica ao lado da linha
                self._paint_spark(painter, pill.x + pill.w + 14, pill.y + layout.LINE_H / 2, 7.0, 1.0 - opened)
            if opened > 0.55:
                painter.setOpacity(layout.ease((opened - 0.55) / 0.45))
                clip = QPainterPath()
                clip.addRoundedRect(QRectF(pill.x, pill.y, pill.w, pill.h), 14, 14)
                painter.setClipPath(clip)  # a tela nova não pode vazar enquanto o painel ainda está crescendo
                self._paint_panel(painter, pill)
                painter.setClipping(False)
                painter.setOpacity(1.0)

        def _paint_loop(self, painter, rect, radius: float, strength: float) -> None:
            """Trecho brilhante com cauda que dá a volta na borda (uma volta a cada LOOP_SECONDS)."""
            red, green, blue = (int(c) for c in self.color)
            path = QPainterPath()
            path.addRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
            head = ((time.monotonic() - self.state_since) / LOOP_SECONDS) % 1.0
            steps = 36
            previous = path.pointAtPercent(head)
            for i in range(1, steps + 1):
                current = path.pointAtPercent((head - LOOP_TAIL * i / steps) % 1.0)
                alpha = 255 * strength * self.fade * (1.0 - i / steps) ** 1.5
                painter.setPen(QPen(QColor(red, green, blue, int(alpha)), 2.2, Qt.SolidLine, Qt.RoundCap))
                painter.drawLine(previous, current)
                previous = current
            painter.setPen(Qt.NoPen)

        def _paint_line(self, painter, left0: float, top: float, width: float, height: float, strength: float) -> None:
            """A linha fina de antes (estado + medidor), dentro do retângulo dado."""
            if strength <= 0.01:
                return
            red, green, blue = (int(c) for c in self.color)
            fade = self.fade * self.fade * (3 - 2 * self.fade)  # suaviza o começo e o fim do fade

            # linha de base: em repouso (ocioso/ouvindo em silêncio) "respira" devagar, mostrando que está vivo
            rest = (1.0 - self.shown) if self.state in ("idle", "listening") else 0.0
            alpha = 45 + (70 * wave(BREATH_SECONDS) * rest if rest else 35)
            painter.setBrush(QBrush(QColor(red, green, blue, int(alpha * strength))))
            painter.drawRect(QRectF(left0, top, width, 2))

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

            gradient = QLinearGradient(left0 + left, 0, left0 + right, 0)
            edge, core = QColor(red, green, blue, 0), QColor(red, green, blue, int(235 * fade * mod * strength))
            gradient.setColorAt(0.0, edge)
            gradient.setColorAt(0.25, core)
            gradient.setColorAt(0.75, core)
            gradient.setColorAt(1.0, edge)
            painter.setBrush(QBrush(gradient))
            painter.drawRect(QRectF(left0 + left, top, right - left, height))

        def _paint_panel(self, painter, pill) -> None:
            """Conteúdo do painel aberto: cabeçalho (estado, medidor, engrenagem) e a tela escolhida."""
            red, green, blue = (int(c) for c in self.color)
            top, left = pill.y, pill.x
            mid = top + layout.HEADER_H / 2

            # estado: bolinha que pulsa + nome
            pulse = wave(1.2) if self.state in ("listening", "speaking", "confirming", "alert") else 0.0
            painter.setBrush(QBrush(QColor(red, green, blue, 255)))
            painter.drawEllipse(QPointF(left + 26, mid), 5 + 1.5 * pulse, 5 + 1.5 * pulse)
            painter.setPen(QColor(235, 238, 245))
            font = QFont(); font.setPointSize(11); font.setBold(True)
            painter.setFont(font)
            painter.drawText(QPointF(left + 42, mid + 5), LABELS[self.state])
            if self.job:  # aberto: "Claude Code" ao lado do estado, com a faísca girando
                chip_x = left + 42 + QFontMetrics(font).horizontalAdvance(LABELS[self.state]) + 16
                chip = QFont(); chip.setPointSize(9); chip.setBold(True)
                chip_w = QFontMetrics(chip).horizontalAdvance("Claude Code") + 34
                painter.setPen(Qt.NoPen)
                painter.setBrush(QBrush(QColor(217, 119, 87, 38)))
                painter.drawRoundedRect(QRectF(chip_x, mid - 12, chip_w, 24), 12, 12)
                self._paint_spark(painter, chip_x + 15, mid, 6.5, 1.0)
                painter.setFont(chip)
                painter.setPen(QColor(240, 170, 140))
                painter.drawText(QPointF(chip_x + 28, mid + 4), "Claude Code")

            # engrenagem (configurações) e, à esquerda dela, o medidor que acompanha o volume
            gear = layout.gear_rect(self.pw)
            self._paint_gear(painter, gear.x + gear.w / 2, mid, self.hovered == "gear" or self.view != "main")
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(QColor(red, green, blue, 215)))
            bar_w, step = 3.0, 6.0
            x0 = gear.x - 18 - METER_BARS * step
            for i in range(METER_BARS):
                variation = 0.45 + 0.55 * wave(0.9 + 0.13 * i, i * 0.31)
                height = 4 + self.shown * 24 * variation
                painter.drawRoundedRect(QRectF(x0 + i * step, mid - height / 2, bar_w, height), 1.5, 1.5)

            if self.view == "main":
                if self.job:
                    self._paint_terminal(painter)
                return
            painter.setBrush(QBrush(QColor(255, 255, 255, 28)))
            painter.drawRect(QRectF(left + layout.PAD, top + layout.HEADER_H - 1, pill.w - 2 * layout.PAD, 1))
            if self.view == "menu":
                self._paint_menu(painter)
            else:
                self._paint_integrations(painter)

        def _paint_terminal(self, painter) -> None:
            """O que o Claude Code está executando, como num terminal: comando, skill, arquivo (nunca a saída lida)."""
            rect = layout.terminal_rect(self.pw)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(QColor(6, 8, 12, 225)))
            painter.drawRoundedRect(QRectF(rect.x, rect.y, rect.w, rect.h), 8, 8)
            font = QFont("monospace"); font.setStyleHint(QFont.Monospace); font.setPointSize(9)
            painter.setFont(font)
            metrics = QFontMetrics(font)
            lines = list(self.activity) or ["$ iniciando o Claude Code…"]
            for i, line in enumerate(lines):
                last = i == len(lines) - 1
                base = QColor(240, 170, 140) if line.startswith(("$", "◆")) else QColor(165, 171, 184)
                base.setAlpha(int(110 + 145 * (i + 1) / len(lines)))
                painter.setPen(base)
                y = rect.y + layout.TERM_PAD + (i + 1) * layout.TERM_LINE_H - 4
                text = metrics.elidedText(line, Qt.ElideRight, int(rect.w - 36))
                painter.drawText(QPointF(rect.x + 12, y), text)
                if last and wave(1.0) > 0.5:  # cursor piscando na última linha
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(QBrush(QColor(240, 170, 140, 220)))
                    painter.drawRect(QRectF(rect.x + 12 + metrics.horizontalAdvance(text) + 4, y - 11, 7, 13))

        def _paint_menu(self, painter) -> None:
            name_font = QFont(); name_font.setPointSize(10)
            for key, label, row in layout.menu_rows(self.pw):
                hot = self.hovered == f"row:{key}"
                painter.setPen(Qt.NoPen)
                painter.setBrush(QBrush(QColor(255, 255, 255, 40 if hot else 18)))
                painter.drawRoundedRect(QRectF(row.x, row.y, row.w, row.h), 8, 8)
                painter.setFont(name_font)
                painter.setPen(QColor(225, 228, 236))
                painter.drawText(QPointF(row.x + 14, row.y + row.h / 2 + 4), label)
                if key == "pin":
                    self._paint_checkbox(painter, layout.checkbox_rect(row), self.reveal.pinned)
                else:
                    painter.setPen(QColor(140, 146, 158))
                    painter.drawText(QPointF(self.pw - layout.PAD - 20, row.y + row.h / 2 + 4), "›")

        def _paint_integrations(self, painter) -> None:
            now = time.monotonic()
            back = layout.back_rect()
            small = QFont(); small.setPointSize(9); small.setBold(True)
            painter.setFont(small)
            painter.setPen(QColor(235, 238, 245) if self.hovered == "back" else QColor(160, 166, 178))
            painter.drawText(QPointF(back.x + 6, back.y + back.h / 2 + 4), "‹  Integrações")
            name_font = QFont(); name_font.setPointSize(10)
            for key, label, rect in layout.integration_buttons():
                hot = self.hovered == f"button:{key}"
                painter.setPen(Qt.NoPen)
                painter.setBrush(QBrush(QColor(255, 255, 255, 40 if hot else 18)))
                painter.drawRoundedRect(QRectF(rect.x, rect.y, rect.w, rect.h), 8, 8)
                self._paint_glyph(painter, key, rect.x + 20, rect.y + rect.h / 2)
                painter.setFont(name_font)
                painter.setPen(QColor(225, 228, 236))
                painter.drawText(QPointF(rect.x + 38, rect.y + rect.h / 2 + 4), label)
            if self.notice and now < self.notice_until:
                note = QFont(); note.setPointSize(8); note.setBold(True)
                painter.setFont(note)
                painter.setPen(QColor(255, 190, 40))
                painter.drawText(QPointF(layout.PAD, layout.GAP + layout.VIEW_HEIGHT["integrations"] - 8), self.notice)

        def _paint_checkbox(self, painter, box, checked: bool) -> None:
            rect = QRectF(box.x, box.y, box.w, box.h)
            painter.setBrush(QBrush(QColor(0, 200, 255) if checked else QColor(255, 255, 255, 14)))
            painter.setPen(QPen(QColor(0, 200, 255) if checked else QColor(140, 146, 158), 1.4))
            painter.drawRoundedRect(rect, 4, 4)
            if checked:
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(QColor(16, 18, 24), 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                painter.drawPolyline([QPointF(box.x + 3.5, box.y + 8.5), QPointF(box.x + 6.8, box.y + 11.8),
                                      QPointF(box.x + 12.5, box.y + 4.8)])
            painter.setPen(Qt.NoPen)

        def _paint_spark(self, painter, cx: float, cy: float, radius: float, alpha: float) -> None:
            """Faísca de 8 raios girando, na cor do Claude Code. Desenhada aqui: não é a logomarca oficial."""
            if alpha <= 0.01:
                return
            painter.save()
            painter.translate(cx, cy)
            painter.rotate((time.monotonic() * 70.0) % 360.0)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(QColor(217, 119, 87, int(255 * alpha * (0.7 + 0.3 * wave(1.4))))))
            for i in range(8):
                painter.save()
                painter.rotate(i * 45)
                length = radius if i % 2 == 0 else radius * 0.68
                painter.drawRoundedRect(QRectF(-radius * 0.14, -length, radius * 0.28, length - radius * 0.2), radius * 0.14, radius * 0.14)
                painter.restore()
            painter.restore()

        def _paint_gear(self, painter, cx: float, cy: float, active: bool) -> None:
            """Engrenagem desenhada aqui: anel com 8 dentes."""
            gray = QColor(235, 238, 245) if active else QColor(150, 156, 168)
            painter.save()
            painter.translate(cx, cy)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(gray))
            painter.drawEllipse(QPointF(0, 0), 6.5, 6.5)
            for i in range(8):
                painter.save()
                painter.rotate(i * 45)
                painter.drawRoundedRect(QRectF(-1.9, -9.2, 3.8, 4.4), 1, 1)
                painter.restore()
            painter.setBrush(QBrush(QColor(16, 18, 24)))
            painter.drawEllipse(QPointF(0, 0), 2.8, 2.8)
            painter.restore()

        def _paint_glyph(self, painter, key: str, cx: float, cy: float) -> None:
            """Ícones simples feitos aqui (não são as logomarcas oficiais)."""
            if key == "spotify":
                color = QColor(30, 215, 96)
                painter.setBrush(QBrush(color))
                painter.drawEllipse(QPointF(cx, cy), 8, 8)
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(QColor(16, 18, 24), 1.6, Qt.SolidLine, Qt.RoundCap))
                for i, half in enumerate((5.0, 4.0, 3.0)):
                    y = cy - 3 + i * 3
                    painter.drawArc(QRectF(cx - half, y - 1.5, half * 2, 3), 30 * 16, 120 * 16)
            else:
                color = QColor(37, 211, 102)
                painter.setBrush(QBrush(color))
                painter.drawEllipse(QPointF(cx, cy), 8, 8)
                tail = QPainterPath()
                tail.moveTo(cx - 6, cy + 4); tail.lineTo(cx - 9, cy + 9); tail.lineTo(cx - 2, cy + 7)
                painter.drawPath(tail)
                painter.setBrush(QBrush(QColor(16, 18, 24)))
                painter.drawEllipse(QPointF(cx, cy), 3.2, 3.2)

    app = QApplication(sys.argv[:1])
    screen = app.primaryScreen().geometry()
    bar = Bar(layout.panel_width(screen.width()))
    bar.winId()  # cria a janela nativa; o layer-shell lê as opções ao mostrar
    configure_layer_shell(bar.windowHandle(), shiboken6)
    bar.show()
    bar.update_mask()

    timer = QTimer()
    timer.timeout.connect(bar.tick)
    timer.start(16)

    if socket_path is None:  # demo: sem Ultro, cicla os estados para ver o visual
        bar.reveal.forced = demo == "open"
        bar.view = demo_view
        bar.job = demo_job
        bar.panel_h = float(layout.VIEW_HEIGHT[demo_view])
        steps = ["listening", "speaking", "thinking", "confirming", "alert", "error", "idle"]
        index = {"n": 0}

        def advance() -> None:
            bar.apply("state", steps[index["n"] % len(steps)])
            index["n"] += 1

        sample = ["$ daily-report.py --dias 1", "◆ skill daily-summary", "· lendo daily.json",
                  "· procurando em arquivos", "· escrevendo a resposta"]
        counter = {"n": 0}

        def feed() -> None:
            counter["n"] += 1
            if bar.job and counter["n"] % 24 == 1:  # a cada ~1,2 s uma linha nova no "terminal"
                bar.apply("act", sample[(counter["n"] // 24) % len(sample)])
            if bar.state in ("listening", "speaking"):
                bar.apply("level", 0.25 + 0.6 * wave(0.7))

        demo_timer, feed_timer = QTimer(), QTimer()
        demo_timer.timeout.connect(advance); demo_timer.start(2500); advance()
        feed_timer.timeout.connect(feed); feed_timer.start(50)
        if demo_seconds:
            QTimer.singleShot(int(demo_seconds * 1000), app.quit)
        for number in (signal.SIGINT, signal.SIGTERM):
            signal.signal(number, lambda *_: app.quit())
        return app.exec()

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
    if sys.argv[1:2] == ["--demo"]:  # --demo [open] [job] [main|menu|integrations] [segundos]: vê o visual sem o Ultro
        rest = sys.argv[2:]
        mode = "open" if rest[:1] == ["open"] else None
        view = next((v for v in rest if v in layout.VIEW_HEIGHT), "main")
        seconds = float(rest[-1]) if rest and rest[-1].replace(".", "").isdigit() else 0.0
        sys.exit(run(None, None, mode, seconds, view, "job" in rest))
    if len(sys.argv) != 3:
        sys.exit("uso interno: python -m ultro.overlay.bar <socket> <pid>")
    sys.exit(run(sys.argv[1], int(sys.argv[2])))
