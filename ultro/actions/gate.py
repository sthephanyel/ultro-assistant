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

- Voice ID opcional (`speaker_check`, ultro/voice/voiceid.py): só o "sim" exige a voz do dono; "não" vale de qualquer voz. Qualquer
  resultado que não seja "dono" (outra voz, pouca fala, erro, sem áudio) RECUSA e mantém a ação pendente; na 2ª recusa cancela.

Use só para ações reversíveis e de baixo impacto, como anotar uma tarefa.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from typing import Callable

from ultro.core.ptnum import plain

log = logging.getLogger("ultro.gate")

TTL = 60.0  # segundos

_NO = re.compile(r"\b(nao|cancel\w*|esquece\w*|deixa\w*|para\w*|desist\w*)\b")
_YES = re.compile(r"\b(sim\b.*\b(pode|vai|ir|confirm\w*|manda|faz)|confirm(o|a|ado)|pode ir|pode confirmar)\b")

ASK = "Confirma? Diga: sim, pode ir. Ou: não, cancela."
REPEAT = "Não entendi. Diga: sim, pode ir. Ou: não, cancela."
# Com o Voice ID ligado a frase é mais longa (cerca de dois segundos): o reconhecimento da voz é pouco confiável abaixo disso.
ASK_VOICE = "Confirma? Diga: sim, eu confirmo, pode ir. Ou: não, cancela."
REPEAT_VOICE = "Não entendi. Diga: sim, eu confirmo, pode ir. Ou: não, cancela."
_VOICE_REFUSAL = {
    "other": "Não reconheci a sua voz, então não executei.",
    "short": "Essa frase foi curta demais para reconhecer a sua voz, então não executei.",
    "error": "Não consegui verificar a sua voz, então não executei.",
}


@dataclass
class _Pending:
    description: str
    action: Callable[[], str]
    expires: float
    retried: bool = False
    voice_failures: int = 0


class Gate:
    def __init__(self, clock=time.monotonic, ttl: float = TTL) -> None:
        self._clock = clock
        self._ttl = ttl
        self._pending: _Pending | None = None
        # Voice ID: função (áudio da frase) -> "owner" | "other" | "short" | "error". None = desligado.
        self.speaker_check: Callable[[object], str] | None = None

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
        return f"{prefix}Vou {description}. {ASK_VOICE if self.speaker_check else ASK}"

    def answer(self, text: str, audio=None) -> str | None:
        """Resposta falada se havia uma ação pendente; None se não havia (trate a fala normalmente).

        `audio` é o áudio da própria frase, usado só pelo Voice ID (para confirmar)."""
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
            if self.speaker_check is not None:
                verdict = self.speaker_check(audio)
                if verdict != "owner":
                    return self._refuse_voice(pending, verdict)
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
        return REPEAT_VOICE if self.speaker_check else REPEAT

    def _refuse_voice(self, pending: _Pending, verdict: str) -> str:
        pending.voice_failures += 1
        log.info("confirmação recusada pelo Voice ID (%s), tentativa %d", verdict, pending.voice_failures)
        if pending.voice_failures >= 2:
            self._pending = None
            return "Não consegui confirmar a sua voz duas vezes, então cancelei o pedido."
        return f"{_VOICE_REFUSAL.get(verdict, _VOICE_REFUSAL['error'])} Diga: sim, eu confirmo, pode ir. Ou: não, cancela."
