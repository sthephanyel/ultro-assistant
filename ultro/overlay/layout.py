"""Geometria do painel de topo (pura: sem Qt, testável).

A janela tem sempre o tamanho do painel aberto e fica ancorada só no topo (o compositor a
centraliza). O que se vê muda de tamanho dentro dela: linha fina fechada, painel aberto.
A região de entrada (onde o mouse conta) acompanha o desenho, então o resto da tela recebe
os cliques normalmente.
"""

from __future__ import annotations

from dataclasses import dataclass

GAP = 8  # vão entre a borda da tela e o desenho; faz parte da região do mouse (a borda é fácil de alcançar)
LINE_H = 9  # espessura da linha fechada
WIDTH_SHARE = 0.40  # fração da largura da tela que o painel aberto ocupa
MIN_WIDTH, MAX_WIDTH = 520, 900
CLOSED_SHARE = 0.62  # largura da linha fechada, em fração da do painel
HOT_EXTRA = 4  # a região do mouse fechada passa um pouco da linha, para ficar fácil de acertar
RADIUS_CLOSED, RADIUS_OPEN = 4.0, 14.0
HEADER_H = 56  # cabeçalho do painel: estado, medidor e engrenagem
PAD = 20
GEAR = 26  # lado do botão da engrenagem
ROW_H = 36  # altura de uma linha do menu
BUTTON_W, BUTTON_H, BUTTON_GAP = 132, 32, 10
INTEGRATIONS = (("spotify", "Spotify"), ("whatsapp", "WhatsApp"))
# altura do painel aberto em cada tela: principal (só o cabeçalho), menu de configurações, integrações
ROW_GAP = 4
MENU_ROWS = (("pin", "Manter aberto"), ("integrations", "Integrações"))
VIEW_HEIGHT = {"main": HEADER_H, "menu": HEADER_H + 8 + len(MENU_ROWS) * ROW_H + (len(MENU_ROWS) - 1) * ROW_GAP + 12, "integrations": HEADER_H + 40 + BUTTON_H + 26}
TERM_LINES, TERM_LINE_H, TERM_PAD = 4, 17, 10  # "janela de terminal" do Claude Code no painel principal
TERMINAL_H = TERM_LINES * TERM_LINE_H + 2 * TERM_PAD + 8
MAX_HEIGHT = max(*VIEW_HEIGHT.values(), HEADER_H + TERMINAL_H)


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    w: float
    h: float

    def contains(self, px: float, py: float) -> bool:
        return self.x <= px < self.x + self.w and self.y <= py < self.y + self.h


def ease(t: float) -> float:
    """Suaviza o começo e o fim (smoothstep) de 0..1."""
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def panel_width(screen_width: int) -> int:
    return max(MIN_WIDTH, min(MAX_WIDTH, round(screen_width * WIDTH_SHARE)))


def view_height(view: str, job: bool = False) -> int:
    """Altura do painel numa tela; o principal ganha a janela de terminal enquanto o Claude Code trabalha."""
    return VIEW_HEIGHT[view] + (TERMINAL_H if job and view == "main" else 0)


def terminal_rect(width: int) -> Rect:
    return Rect(PAD, GAP + HEADER_H, width - 2 * PAD, TERMINAL_H - 8)


def window_size(width: int) -> tuple[int, int]:
    """A janela tem sempre o tamanho do maior painel; o que não é desenhado não recebe o mouse."""
    return width, GAP + MAX_HEIGHT


def pill_rect(width: int, reveal: float, height: float = HEADER_H) -> Rect:
    """O que está desenhado agora, de acordo com o quanto o painel abriu (0 a 1) e a altura da tela atual."""
    t = ease(reveal)
    w = lerp(width * CLOSED_SHARE, width, t)
    h = lerp(LINE_H, height, t)
    return Rect((width - w) / 2, GAP, w, h)


def input_rect(width: int, reveal: float, height: float = HEADER_H) -> Rect:
    """Onde o mouse conta: o painel (e o vão acima dele) enquanto aberto ou abrindo; fechado, a linha e o vão."""
    if reveal > 0:
        return Rect(0, 0, width, GAP + height)
    closed = round(width * CLOSED_SHARE)
    return Rect((width - closed) / 2, 0, closed, GAP + LINE_H + HOT_EXTRA)


def gear_rect(width: int) -> Rect:
    return Rect(width - PAD - GEAR, GAP + (HEADER_H - GEAR) / 2, GEAR, GEAR)


def menu_rows(width: int) -> list[tuple[str, str, Rect]]:
    """Linhas do menu de configurações, nas coordenadas da janela."""
    top = GAP + HEADER_H + 8
    return [
        (key, label, Rect(PAD, top + i * (ROW_H + ROW_GAP), width - 2 * PAD, ROW_H))
        for i, (key, label) in enumerate(MENU_ROWS)
    ]


def checkbox_rect(row: Rect) -> Rect:
    """Caixa de seleção, no fim da linha."""
    return Rect(row.x + row.w - 14 - 16, row.y + (row.h - 16) / 2, 16, 16)


def back_rect() -> Rect:
    return Rect(PAD - 6, GAP + HEADER_H + 4, 150, 28)


def integration_buttons() -> list[tuple[str, str, Rect]]:
    """(chave, rótulo, retângulo) de cada integração, nas coordenadas da janela."""
    top = GAP + HEADER_H + 40
    return [
        (key, label, Rect(PAD + i * (BUTTON_W + BUTTON_GAP), top, BUTTON_W, BUTTON_H))
        for i, (key, label) in enumerate(INTEGRATIONS)
    ]


def hit(view: str, width: int, px: float, py: float) -> str | None:
    """O que está sob o ponto, em cada tela: "gear", "back", "row:<chave>" ou "button:<chave>"."""
    if gear_rect(width).contains(px, py):
        return "gear"
    if view == "menu":
        for key, _label, row in menu_rows(width):
            if row.contains(px, py):
                return f"row:{key}"
    elif view == "integrations":
        if back_rect().contains(px, py):
            return "back"
        for key, _label, rect in integration_buttons():
            if rect.contains(px, py):
                return f"button:{key}"
    return None
