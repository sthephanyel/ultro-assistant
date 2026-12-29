"""Fala -> mensagem no Telegram, atrás da trava de confirmação.

"manda no Telegram: comprar pão"  ->  lê de volta o texto e só envia depois do "sim, pode ir".
"manda isso no Telegram"          ->  envia a ÚLTIMA RESPOSTA do Ultro, também lida de volta (ela pode ter vindo de um site ou
                                      do modelo; por isso nunca sai sem você ouvir o texto).
O destino é o chat fixo do .env: a fala não escolhe para quem vai. Texto com cara de segredo ou documento é recusado antes
mesmo de pedir a confirmação. O envio em si é de ultro/notify (genérico, usado também pelos lembretes e pelo alerta de erro).
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable

from ultro.actions.gate import Gate
from ultro.actions.understand import Field, Intent
from ultro.core.common import sanitize
from ultro.core.redact import sensitive
from ultro.core.ptnum import plain
from ultro.notify import Notifier

_SEND = re.compile(r"\b(?:mand\w+|envi\w+|encaminh\w+|avis\w+|manda)\b")
_TELEGRAM = re.compile(r"\b(?:(?:no|pelo|para o|pro|via|ao|em)\s+)?(?:telegram|telegran|telegrama)\b")
_LEAD = re.compile(r"^(?:(?:por favor|uma mensagem|a mensagem|mensagem|dizendo que|dizendo|escrevendo|com o texto|o texto|que diz|que|"
                   r"para mim|pra mim),?(?:\s+|$))+", re.I)  # só palavras inteiras: "quero" não perde o "que"
_DROP = re.compile(r"^(?:cancela|cancele|cancelar|deixa|deixa pra la|esquece|esqueca|nada|nao|deixe)\b")  # desistiu de enviar
_LATER = re.compile(r"\bme\s+avis\w+")  # "me avisa no telegram quando acabar": aviso futuro, que esta ferramenta não faz
_LAST = re.compile(r"^(?:isso|essa|esta|essa resposta|esta resposta|a resposta|a ultima resposta|ultima resposta|o que voce disse|"
                   r"o que voce falou|aquilo|a resposta anterior|a ultima fala)$")
MAX_SPOKEN = 500

# O que o modelo extrai da fala (ver ultro/actions/understand.py). O código valida: texto fiel à fala, modo dentro da lista.
INTENT = Intent(
    "envio",
    "O usuário quer enviar uma mensagem pelo Telegram. Decida o modo:\n"
    "- text: ele disse o conteúdo. \"text\" é a mensagem final, só com o que ele quer enviar: sem o comando (manda, envia, no "
    "Telegram), sem hesitação e sem palavras de apontar como \"isso,\" ou \"o seguinte\" quando há conteúdo depois delas.\n"
    "- last: ele só pede para enviar a última resposta do assistente (\"manda isso\", \"manda essa resposta\") e não disse conteúdo; "
    "\"text\" vazio. Só vale se o fato \"existe_ultima_resposta\" for \"sim\".\n"
    "- both: ele pede a última resposta E diz algo para acrescentar de forma explícita (\"manda isso e escreve junto que...\"); "
    "\"text\" é só o que ele quer acrescentar.\n"
    "- ask: não dá para saber o que enviar; \"text\" vazio.\n"
    "Se a frase tem conteúdo próprio depois de \"isso\" (\"manda isso no telegram, preciso verificar o projeto\"), o modo é text e a "
    "mensagem é só o conteúdo (\"Preciso verificar o projeto\").",
    (Field("mode", "o modo", "choice", ("text", "last", "both", "ask")), Field("text", "a mensagem, conforme o modo")),
)
WAIT = 30.0  # segundos em que a fala seguinte a "O que devo enviar?" é tomada como a mensagem
_DEICTIC = re.compile(r"^(?:isso|isto|essa|esta|aqui|o seguinte|a seguinte|assim)\b[\s,.:;-]+(?=\S)", re.I)  # "isso, preciso verificar"


class Send:
    def __init__(self, gate: Gate, notifier: Notifier, last_reply: Callable[[], str] | None = None,
                 interpret: Callable | None = None, clock=time.monotonic) -> None:
        self.gate, self.notifier, self.last_reply = gate, notifier, last_reply or (lambda: "")
        self.interpret, self._clock = interpret, clock
        self._waiting_until = 0.0  # depois de "O que devo enviar?", a PRÓXIMA fala é a mensagem (uma vez, por 30 s)

    def handle(self, text: str) -> str | None:
        words = plain(text)
        waiting = self._clock() <= self._waiting_until
        self._waiting_until = 0.0
        asked = bool(_SEND.search(words) and _TELEGRAM.search(words)) and not _LATER.search(words)
        if not asked and not (waiting and self.notifier.configured):
            return None
        if waiting and not asked and _DROP.match(words.strip()):
            return "Certo, não enviei nada."
        if not self.notifier.configured:
            return "O Telegram não está configurado: faltam TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID no arquivo .env."
        # a fala inteira passa antes pela checagem de segredo/documento: nem vai ao modelo nem à trava se tiver
        if (reason := self.notifier.check(text)) is not None and "vazia" not in reason:
            return reason
        content = self._content(text, words, asked)
        if content is None:
            return self._ask()
        if (reason := self.notifier.check(content)) is not None:
            return reason
        notifier = self.notifier

        def action() -> str:
            result = notifier.send(content, kind="user", source="voz")
            return "Enviei no Telegram." if result.ok else result.reason

        return self.gate.propose(f"enviar no Telegram: {content}", action)

    def _ask(self) -> str:
        self._waiting_until = self._clock() + WAIT
        return "O que devo enviar? Diga o texto, ou diga: isso, para enviar a última resposta."

    def _content(self, text: str, words: str, asked: bool) -> str | None:
        """O que enviar (texto), ou None se não dá para saber. Primeiro o modelo, validado; se falhar, a regra de palavras."""
        has_last = bool(self.last_reply().strip())
        data = None
        if self.interpret is not None and not sensitive(text):  # frase com segredo/documento/e-mail nem vai ao modelo
            data = self.interpret(INTENT, text, {"existe_ultima_resposta": "sim" if has_last else "não"})
        if data:
            usable, content = self._from_model(data, has_last)
            if usable:
                return content
        return self._by_words(text, words, asked) or None

    def _from_model(self, data: dict, has_last: bool) -> tuple[bool, str | None]:
        """(aproveitável?, conteúdo). O código confere se o modo combina com o que veio: não confia no modelo para isso."""
        mode, text = data["mode"], data["text"]
        if mode == "ask":
            return True, None
        if mode in ("text", "both") and not text:
            return False, None  # modo sem texto: incoerente, vale a regra de palavras
        last = sanitize(self.last_reply(), MAX_SPOKEN + 1) if has_last else ""
        if mode == "last":
            return True, last or None  # "manda isso" sem nenhuma resposta anterior: pergunta o que enviar
        if mode == "both":
            return True, f"{text} — {last}" if last else text
        return True, text

    def _by_words(self, text: str, words: str, asked: bool) -> str:
        spans = [m.span() for m in (_SEND.search(words), _TELEGRAM.search(words)) if m] if asked else []
        keep, last = [], 0
        for start, end in sorted(spans):  # plain() mantém o tamanho: os índices valem para o texto com acento
            keep.append(text[last:start])
            last = max(last, end)
        keep.append(text[last:])
        rest = " ".join(" ".join(keep).split()).strip(" :,.;-")
        if _LAST.match(plain(rest).strip(" :,.;-")):
            return sanitize(self.last_reply(), MAX_SPOKEN + 1)
        rest = _DEICTIC.sub("", rest)  # "isso, preciso verificar o projeto" -> "preciso verificar o projeto"
        cleaned = re.sub(r"^\W+|\W+$", "", _LEAD.sub("", rest))
        return sanitize(cleaned, MAX_SPOKEN + 1) if cleaned else ""
