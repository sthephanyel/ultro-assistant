"""Trava de confirmação por voz para ações com efeito colateral.

A regra vive AQUI, no código, e não no prompt do modelo: pedir ao modelo que
"confirme antes" não é confiável. Como funciona:

- `propose(texto, ação)` guarda a ação EXATA que será executada e devolve a pergunta
  a falar. A confirmação fica presa a essa ação: o "sim" executa o que foi lido em
  voz alta, nunca algo reinterpretado depois.
- `answer(fala)` tem de ser chamada ANTES de qualquer outro tratamento da fala. Com
  uma ação pendente, a fala só pode ser sim ou não; nada vai para a LLM.
- Sim = "sim, pode ir" ou "confirmo". (O reconhecedor perde "sim" sozinho, então a
  pergunta pede a frase completa.) "Não" vence se aparecer junto com "sim".
- Sem entender: pergunta de novo uma vez e então cancela. A pergunta expira em 60 s.
- Uma ação só roda uma vez, e uma nova proposta substitui a pendente (com aviso).

Use só para ações reversíveis e de baixo impacto, como anotar uma tarefa.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from typing import Callable

from ultro.ptnum import plain

log = logging.getLogger("ultro.gate")

TTL = 60.0  # segundos

_NO = re.compile(r"\b(nao|cancel\w*|esquece\w*|deixa\w*|para\w*|desist\w*)\b")
_YES = re.compile(r"\b(sim\b.*\b(pode|vai|ir|confirm\w*|manda|faz)|confirm(o|a|ado)|pode ir|pode confirmar)\b")

ASK = "Confirma? Diga: sim, pode ir. Ou: não, cancela."
REPEAT = "Não entendi. Diga: sim, pode ir. Ou: não, cancela."


@dataclass
class _Pending:
    description: str
    action: Callable[[], str]
    expires: float
    retried: bool = False


class Gate:
    def __init__(self, clock=time.monotonic, ttl: float = TTL) -> None:
        self._clock = clock
        self._ttl = ttl
        self._pending: _Pending | None = None

    @property
    def waiting(self) -> bool:
        return self._pending is not None

    def live(self) -> bool:
        """Há uma confirmação esperando E ainda dentro do prazo (a barra de estado usa isto)."""
        return self._pending is not None and self._clock() <= self._pending.expires

    def propose(self, description: str, action: Callable[[], str]) -> str:
        """Guarda a ação e devolve a pergunta a falar."""
        replaced = self._pending is not None
        self._pending = _Pending(description, action, self._clock() + self._ttl)
        log.info("ação proposta (substituiu outra: %s)", replaced)
        prefix = "Descartei o pedido anterior. " if replaced else ""
        return f"{prefix}Vou {description}. {ASK}"

    def answer(self, text: str) -> str | None:
        """Resposta falada se havia uma ação pendente; None se não havia (trate a fala normalmente)."""
        pending = self._pending
        if pending is None:
            return None
        if self._clock() > pending.expires:
            self._pending = None
            log.info("confirmação expirou")
            return "O pedido anterior expirou e foi cancelado. Pode repetir, se quiser."

        words = plain(text)
        if _NO.search(words):
            self._pending = None
            log.info("ação cancelada pelo usuário")
            return "Certo, cancelado."
        if _YES.search(words):
            self._pending = None  # antes de executar: nunca roda duas vezes
            log.info("ação confirmada")
            try:
                return pending.action()
            except Exception as exc:
                log.exception("a ação confirmada falhou")
                return f"Não consegui concluir: {exc}"
        if pending.retried:
            self._pending = None
            log.info("sem resposta entendida; ação cancelada")
            return "Não entendi de novo, então cancelei o pedido."
        pending.retried = True
        return REPEAT
