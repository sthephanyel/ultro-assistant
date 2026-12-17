"""Matemática do medidor de áudio da barra (pura: sem Qt, sem som, testável)."""

from __future__ import annotations

import numpy as np

from ultro.overlay.motion import smooth  # noqa: F401  (reexportado)

NOISE_FLOOR = 0.004  # RMS abaixo disto é ruído de fundo: a barra fica parada
FULL_SCALE = 0.15  # RMS que enche a barra (fala normal fica entre 0,03 e 0,2)


def rms(samples: np.ndarray) -> float:
    if samples is None or len(samples) == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(np.asarray(samples, dtype=np.float32)))))


def to_level(value: float) -> float:
    """RMS -> nível de 0 a 1 (curva suave: voz baixa ainda aparece)."""
    if value <= NOISE_FLOOR:
        return 0.0
    return min(1.0, (value / FULL_SCALE) ** 0.6)


def level_of(samples: np.ndarray) -> float:
    return to_level(rms(samples))


def envelope(samples: np.ndarray, rate: int, window: float = 0.05) -> list[float]:
    """Nível de cada janela de `window` segundos, para acompanhar a fala enquanto toca."""
    size = max(1, int(rate * window))
    return [level_of(samples[i : i + size]) for i in range(0, len(samples), size)]
