"""Quando o painel abre e fecha (puro: o tempo entra por parâmetro, testável).

Passar o mouse pela borda de cima a caminho de uma aba do navegador não pode abrir o painel:
ele só abre depois de OPEN_DELAY com o mouse em cima. Fecha CLOSE_DELAY depois que o mouse sai,
para uma saída rápida do mouse não fazê-lo piscar. Quem anima o desenho usa `value` (0 a 1).
"""

from __future__ import annotations

OPEN_DELAY = 0.20
CLOSE_DELAY = 0.45
OPEN_SECONDS = 0.22
CLOSE_SECONDS = 0.30
MAX_STEP = 0.1  # um quadro atrasado (janela travada) não pode pular a animação


class Reveal:
    def __init__(self) -> None:
        self.inside = False
        self.forced = False  # modo demo: mantém aberto
        self.pinned = False  # escolha do usuário ("manter aberto"): o painel não fecha sozinho
        self.value = 0.0
        self._changed_at = 0.0
        self._last: float | None = None

    def pointer(self, inside: bool, now: float) -> None:
        if inside != self.inside:
            self.inside, self._changed_at = inside, now

    def wants_open(self, now: float) -> bool:
        if self.forced or self.pinned:
            return True
        elapsed = now - self._changed_at
        if self.inside:
            return self.value > 0 or elapsed >= OPEN_DELAY  # já aberto: voltar ao painel não espera
        return self.value > 0 and elapsed < CLOSE_DELAY

    def step(self, now: float) -> float:
        dt = 0.0 if self._last is None else min(MAX_STEP, max(0.0, now - self._last))
        self._last = now
        if self.wants_open(now):
            self.value = min(1.0, self.value + dt / OPEN_SECONDS)
        else:
            self.value = max(0.0, self.value - dt / CLOSE_SECONDS)
        return self.value
