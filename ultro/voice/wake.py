"""Palavra de ativação (opcional): o Ultro só trata a frase se você o chamar.

Por que: o reconhecimento de voz é LOCAL e fica sempre ligado, mas tudo que vira texto vai ao comando ou à LLM
(OpenRouter). Com a palavra de ativação, uma conversa ao lado ("outro dia eu fui ao mercado...") é descartada no
computador e nada dela é enviado.

Como: o reconhecedor que já roda (Sherpa-ONNX, pt-BR) transcreve o começo da frase e o código confere o primeiro
nome. Sem modelo extra, sem CPU extra.

Medido com voz sintética (Piper) no reconhecedor real: "Ultro" é transcrito como "Outro" ou "Otro", e "Ei Ultro" como
"E outro". Por isso os apelidos padrão incluem "outro" e "otro". Consequência INEVITÁVEL com esse nome: uma frase que
comece com "outro ..." (por exemplo "outro dia eu fui ao mercado") ativa o Ultro. Se isso incomodar, escolha um nome
menos comum no `.env` (ULTRO_WAKE_WORD). Um detector acústico (KeywordSpotter do sherpa-onnx) foi testado e não serve: os
modelos existentes são de inglês e de chinês (ver docs/ferramentas.md).

Quando a frase passa SEM a palavra:
- há uma confirmação pendente (`Gate.live()`): "sim, pode ir" não pode exigir o nome;
- o Ultro acabou de falar, dentro de FOLLOW_UP segundos: a conversa continua sem repetir o nome (isto é por tempo, mas é
  só conforto de uso; nenhuma ação depende dele).
"""

from __future__ import annotations

import os
import re
import time

from ultro.core.ptnum import plain

DEFAULT_ALIASES = ("ultro", "ultron", "outro", "otro")
LEAD = ("ei", "e", "oi", "ola", "ok", "hey", "foi", "eh")  # ruído antes do nome ("Ei Ultro" saiu como "E outro")
FOLLOW_UP = 20.0  # segundos depois da fala do Ultro em que não precisa chamá-lo de novo
_TRAILING = r"[\s,.:;!?\-]*"


class WakeWord:
    def __init__(self, aliases=DEFAULT_ALIASES, follow_up: float = FOLLOW_UP, clock=time.monotonic) -> None:
        names = sorted({plain(a).strip() for a in aliases if a.strip()}, key=lambda a: (-len(a), a))
        if not names:
            raise ValueError("a palavra de ativação não pode ser vazia")
        self.aliases = tuple(names)
        self.primary = next(a.strip() for a in aliases if a.strip())  # o nome que se diz (os outros são só como o reconhecedor o escreve)
        self._follow_up, self._clock = follow_up, clock
        self._last_reply: float | None = None
        self._pattern = re.compile(rf"^\s*(?:(?:{'|'.join(LEAD)})\s+)?(?:{'|'.join(map(re.escape, names))})\b{_TRAILING}")

    @classmethod
    def from_env(cls, env=None) -> "WakeWord | None":
        """ULTRO_WAKE_WORD vazio = desligado. `ultro` = apelidos padrão; ou uma lista separada por vírgulas."""
        raw = (os.environ if env is None else env).get("ULTRO_WAKE_WORD", "").strip()
        if not raw:
            return None
        if plain(raw) == "ultro":
            return cls()
        return cls([part for part in raw.split(",") if part.strip()])

    def reply_finished(self) -> None:
        """O Ultro acabou de falar: abre a janela de conversa."""
        self._last_reply = self._clock()

    def _in_conversation(self) -> bool:
        return self._last_reply is not None and self._clock() - self._last_reply <= self._follow_up

    def accept(self, text: str, pending: bool = False) -> str | None:
        """A frase sem o nome de chamada, ou None se deve ser ignorada. "" = só o nome (chamou e não disse nada)."""
        match = self._pattern.match(plain(text))
        if match:
            return text[match.end():].strip()
        if pending or self._in_conversation():
            return text
        return None
