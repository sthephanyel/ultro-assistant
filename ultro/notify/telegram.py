"""Canal Telegram (Bot API) só para ENVIAR, com a biblioteca padrão.

Não lê mensagens recebidas: receber faria uma mensagem virar comando (risco de injeção). O destino é UM chat fixo, do .env.
O token vai na URL da API; por isso nenhuma exceção ou URL é repassada adiante: só um motivo curto.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request

from ultro.notify import TransportError

API = "https://api.telegram.org/bot{token}/sendMessage"
TIMEOUT = 5.0
_TOKEN = re.compile(r"^\d{5,}:[A-Za-z0-9_-]{30,}$")
_CHAT = re.compile(r"^-?\d{3,}$")
_HTTP = {400: "o chat configurado não é válido (confira TELEGRAM_CHAT_ID)", 401: "o token do bot é inválido",
         403: "o bot foi bloqueado ou nunca recebeu uma mensagem sua (mande /start a ele)", 404: "o token do bot é inválido",
         429: "o Telegram pediu para esperar um pouco"}


class Telegram:
    def __init__(self, token: str, chat_id: str, urlopen=urllib.request.urlopen) -> None:
        self._token, self._chat_id, self._urlopen = token, chat_id, urlopen

    @staticmethod
    def from_env(env=None) -> tuple["Telegram | None", str | None]:
        """(canal, problema). Sem as duas variáveis: (None, None), é opcional. Valores mal formados: (None, motivo)."""
        env = os.environ if env is None else env
        token, chat = (env.get("TELEGRAM_BOT_TOKEN") or "").strip(), (env.get("TELEGRAM_CHAT_ID") or "").strip()
        if not token and not chat:
            return None, None
        if not token or not chat:
            return None, "falta " + ("TELEGRAM_BOT_TOKEN" if not token else "TELEGRAM_CHAT_ID")
        if not _TOKEN.match(token):
            return None, "TELEGRAM_BOT_TOKEN com formato inválido"
        if not _CHAT.match(chat):
            return None, "TELEGRAM_CHAT_ID com formato inválido (é um número)"
        return Telegram(token, chat), None

    def send(self, text: str, html: str | None = None) -> None:
        """`html` (já escapado por ultro.notify.render) deixa a mensagem formatada; sem ele vai o texto simples."""
        payload = {"chat_id": self._chat_id, "text": html or text, "disable_web_page_preview": True}
        if html:
            payload["parse_mode"] = "HTML"
        body = json.dumps(payload).encode()
        request = urllib.request.Request(API.format(token=self._token), data=body, method="POST",
                                         headers={"Content-Type": "application/json"})
        try:
            with self._urlopen(request, timeout=TIMEOUT) as response:
                payload = json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as exc:
            raise TransportError(_HTTP.get(exc.code, f"o Telegram recusou (erro {exc.code})")) from None
        except (urllib.error.URLError, OSError, TimeoutError):
            raise TransportError("sem conexão com o Telegram") from None
        except ValueError:
            raise TransportError("resposta inesperada do Telegram") from None
        if not payload.get("ok"):
            raise TransportError("o Telegram não confirmou o envio")
