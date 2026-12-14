"""Dados externos que o código consulta e anexa à fala do turno.

Cada ferramenta tem um gatilho local e determinístico (sem LLM) e só acessa a
fonte escrita no próprio módulo. Para somar uma nova: crie o módulo, com uma
função `xxx_context(text) -> str` que devolve "" quando a fala não é com ela, e
inclua-a em `context_for`.
"""

from __future__ import annotations

from ultro.tools.weather import weather_context


def context_for(text: str) -> str:
    """Blocos de dados externos relevantes para a fala ("" se nenhum)."""
    return "\n\n".join(block for block in (weather_context(text),) if block)
