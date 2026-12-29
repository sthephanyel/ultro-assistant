"""Fala -> mensagem no Telegram, atrás da trava de confirmação.

"manda no Telegram: comprar pão"  ->  lê de volta o texto e só envia depois do "sim, pode ir".
"manda isso no Telegram"          ->  envia a ÚLTIMA RESPOSTA do Ultro, também lida de volta (ela pode ter vindo de um site ou
                                      do modelo; por isso nunca sai sem você ouvir o texto).
O destino é o chat fixo do .env: a fala não escolhe para quem vai. Texto com cara de segredo ou documento é recusado antes
mesmo de pedir a confirmação. O envio em si é de ultro/notify (genérico, usado também pelos lembretes e pelo alerta de erro).
"""

from __future__ import annotations

import re
from collections.abc import Callable

from ultro.actions.gate import Gate
from ultro.core.common import sanitize
from ultro.core.ptnum import plain
from ultro.notify import Notifier

_SEND = re.compile(r"\b(?:mand\w+|envi\w+|encaminh\w+|avis\w+|manda)\b")
_TELEGRAM = re.compile(r"\b(?:(?:no|pelo|para o|pro|via|ao|em)\s+)?(?:telegram|telegran|telegrama)\b")
_LEAD = re.compile(r"^(?:(?:por favor|uma mensagem|a mensagem|mensagem|dizendo que|dizendo|escrevendo|com o texto|o texto|que diz|que|"
                   r"para mim|pra mim),?(?:\s+|$))+", re.I)  # só palavras inteiras: "quero" não perde o "que"
_LATER = re.compile(r"\bme\s+avis\w+")  # "me avisa no telegram quando acabar": aviso futuro, que esta ferramenta não faz
_LAST = re.compile(r"^(?:isso|essa|esta|essa resposta|esta resposta|a resposta|a ultima resposta|ultima resposta|o que voce disse|"
                   r"o que voce falou|aquilo|a resposta anterior|a ultima fala)$")
MAX_SPOKEN = 500


class Send:
    def __init__(self, gate: Gate, notifier: Notifier, last_reply: Callable[[], str] | None = None) -> None:
        self.gate, self.notifier, self.last_reply = gate, notifier, last_reply or (lambda: "")

    def handle(self, text: str) -> str | None:
        words = plain(text)
        if not (_SEND.search(words) and _TELEGRAM.search(words)) or _LATER.search(words):
            return None
        if not self.notifier.configured:
            return "O Telegram não está configurado: faltam TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID no arquivo .env."
        content = self._content(text, words)
        if not content:
            return "O que devo enviar? Diga, por exemplo: manda no Telegram comprar pão. Ou: manda isso no Telegram."
        if (reason := self.notifier.check(content)) is not None:
            return reason
        notifier = self.notifier

        def action() -> str:
            result = notifier.send(content, kind="user", source="voz")
            return "Enviei no Telegram." if result.ok else result.reason

        return self.gate.propose(f"enviar no Telegram: {content}", action)

    def _content(self, text: str, words: str) -> str:
        """O que enviar: o texto dito (com a grafia original) ou a última resposta do Ultro."""
        spans = [m.span() for m in (_SEND.search(words), _TELEGRAM.search(words)) if m]
        keep, last = [], 0
        for start, end in sorted(spans):  # plain() mantém o tamanho: os índices valem para o texto com acento
            keep.append(text[last:start])
            last = max(last, end)
        keep.append(text[last:])
        rest = " ".join(" ".join(keep).split()).strip(" :,.;-")
        if _LAST.match(plain(rest).strip(" :,.;-")):
            return sanitize(self.last_reply(), MAX_SPOKEN + 1)
        cleaned = _LEAD.sub("", rest)
        cleaned = re.sub(r"^\W+|\W+$", "", cleaned)
        return sanitize(cleaned, MAX_SPOKEN + 1) if cleaned else ""
