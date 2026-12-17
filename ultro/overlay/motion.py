"""Suavização do medidor (pura, sem numpy): roda também no Python do venv da barra."""

from __future__ import annotations


def smooth(current: float, target: float, attack: float = 0.5, decay: float = 0.12) -> float:
    """Sobe rápido e desce devagar, como um medidor de verdade."""
    step = attack if target > current else decay
    return current + (target - current) * step
