"""Saudações faladas ao iniciar. Variam para não ficar sempre a mesma.

Não há arquivo de áudio: o texto é sintetizado pela voz local (Piper) a cada início, sem chamar a LLM, e serve de teste
imediato da voz. Para somar ou trocar uma frase, edite GREETINGS: escreva como se fala (sem dígitos, sem markdown) e
termine convidando a falar, porque o `[ouvindo]` só aparece quando a saudação acaba.
"""

from __future__ import annotations

import random

GREETINGS = (
    "Às ordens, senhor. Pode falar.",
    "Pronto, senhor. Estou ouvindo.",
    "Sistemas no ar, senhor. No que posso ajudar?",
    "De volta ao trabalho, senhor. Pode falar.",
    "Ao seu dispor, senhor. Pode começar.",
    "Tudo em ordem por aqui, senhor. Pode falar.",
    "Olá, senhor. O que vamos resolver hoje?",
    "Atento e funcionando, senhor. Pode começar.",
    "Bem-vindo de volta, senhor. Como posso ajudar?",
)


def pick(rng=random) -> str:
    """Uma saudação ao acaso; `rng` é injetável para os testes."""
    return rng.choice(GREETINGS)
