"""Interromper o Ultro falando, SÓ PARA QUEM USA FONE DE OUVIDO (ULTRO_BARGE_IN=fone).

Por que só fone: com o alto-falante do notebook, o microfone capta a voz do próprio Ultro e o reconhecedor a transcreve
quase inteira (medido nesta máquina: 14 palavras, 71% iguais às do Ultro). Sem cancelamento de eco, "alguém falou
por cima" e "o Ultro ouviu a si mesmo" ficam indistinguíveis, e ele se cortaria sozinho. Com fone o eco some. O
cancelamento de eco do PipeWire foi tentado e não entregou áudio aqui (ver docs/decisoes.md), então o alto-falante continua como
era: o microfone é ignorado enquanto o Ultro fala.

Decisão (esta classe só decide; main.py liga ao microfone e à voz): enquanto ele fala, o reconhecedor segue ouvindo e,
sobre o texto parcial,
- 1 ou 2 palavras só valem se alguma for de parada ("pare", "espera", "calma"...);
- 3 ou mais palavras valem, a menos que sejam quase todas do que o Ultro acabou de falar (vazamento do fone).
Se o Voice ID está ligado, main.py ainda recusa a interrupção quando a voz é claramente de outra pessoa.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

from ultro.core.ptnum import plain

ENV = "ULTRO_BARGE_IN"
MIN_WORDS = 3
ECHO_SHARE = 0.7  # a partir desta fração de palavras do Ultro, é vazamento e não interrupção
STOP_WORDS = frozenset({"pare", "para", "espera", "espere", "calma", "chega", "silencio", "ultro", "outro", "ei", "opa", "cala"})
_OFF = {"", "off", "nao", "não", "0", "false"}


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", plain(text))


@dataclass(frozen=True)
class BargeIn:
    enabled: bool = False

    @classmethod
    def from_env(cls, env=None) -> "BargeIn":
        """ULTRO_BARGE_IN: vazio/off = desligado; "fone" = ligado. Outro valor é erro (um typo não pode ligar em silêncio)."""
        raw = (os.environ if env is None else env).get(ENV, "").strip().lower()
        if raw in _OFF:
            return cls(False)
        if raw == "fone":
            return cls(True)
        raise ValueError(f"{ENV}={raw!r} inválido: use 'fone' (liga, só para fone de ouvido) ou deixe vazio (desliga).")

    def heard(self, partial: str, said: list[str]) -> bool:
        """O texto parcial ouvido enquanto o Ultro fala é o usuário interrompendo?"""
        if not self.enabled:
            return False
        words = _words(partial)
        if not words:
            return False
        if len(words) < MIN_WORDS:
            return any(w in STOP_WORDS for w in words)
        spoken = set(_words(" ".join(said)))
        real = [w for w in words if len(w) > 2]
        if real and sum(w in spoken for w in real) >= ECHO_SHARE * len(real):
            return False
        return True
