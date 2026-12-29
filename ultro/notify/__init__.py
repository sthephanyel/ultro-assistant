"""Envio de mensagens do Ultro para fora (hoje: Telegram), genérico e independente de quem pede.

Quem usa: a fala "manda no Telegram…" (ultro/actions/send.py, atrás da trava), o aviso dos lembretes da agenda e o alerta de
erros do próprio Ultro (ultro/notify/alerts.py). Todos passam por `Notifier.send`, que concentra as regras:

- o DESTINO vem da configuração (.env), nunca da fala nem de um texto lido: nada decide para quem a mensagem vai;
- mensagem pedida por você ou por um lembrete é RECUSADA se parecer conter segredo, CPF/CNPJ, cartão ou telefone (`check`);
  um alerta de erro, que o código monta, sai com o trecho sensível mascarado em vez de se perder;
- limite por hora e por tipo, contado no banco (`notifications`: só horário, tipo, tamanho e resultado, nunca o texto);
- o log registra "enviada (N caracteres)", nunca o texto nem o endereço da API (o token fica na URL).

Para somar outro canal (e-mail, Discord…): uma classe com `send(text, html=None)` que levanta `TransportError(motivo)`. `text` é a versão
simples; `html` é a versão formatada (negrito, ícone, rodapé), toda escapada por `render`.
"""

from __future__ import annotations

import html as htmllib
import logging
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime

from ultro.core.common import TZ, sanitize
from ultro.core.redact import LONG_NUMBER, redact

log = logging.getLogger("ultro.notify")

MAX_CHARS = 500
LIMITS = {"user": 10, "reminder": 20, "alert": 10}  # envios por hora, por tipo
WINDOW = 3600.0


_REMINDER = re.compile(r"^Senhor, lembrete: (.*?)\.?$")
_REMINDER_LATE = re.compile(r"^Senhor, você tinha um lembrete (às .+?|ao .+?): (.*?)\.?$")
_TITLES = {"user": ("💬", "Mensagem"), "reminder": ("⏰", "Lembrete"), "alert": ("⚠️", "Alerta do Ultro")}


def render(kind: str, text: str, source: str = "", detail: str = "", when: datetime | None = None) -> tuple[str, str]:
    """(texto simples, HTML do Telegram) da mensagem. TODO conteúdo é escapado: o texto nunca vira marcação nem link."""
    esc = lambda value: htmllib.escape(str(value), quote=False)  # noqa: E731
    icon, title = _TITLES.get(kind, _TITLES["user"])
    body, note = text, ""
    if kind == "reminder":
        if late := _REMINDER_LATE.match(text):
            title, note, body = "Lembrete perdido", f" ({late.group(1)})", late.group(2)
        elif due := _REMINDER.match(text):
            body = due.group(1)
    stamp = (when or datetime.now(TZ)).strftime("%d/%m %H:%M")
    foot = f"Ultro · {stamp}"
    if kind == "alert":
        lines = [f"{icon} <b>{title}</b>", "", f"<b>Onde:</b> <code>{esc(source or '?')}</code>", f"<b>O que:</b> {esc(body)}"]
        plain = [f"{icon} {title}", f"Onde: {source or '?'}", f"O que: {body}"]
        if detail:
            lines.append(f"<b>Tipo:</b> <code>{esc(detail)}</code>")
            plain.append(f"Tipo: {detail}")
    else:
        lines = [f"{icon} <b>{title}</b>{esc(note)}", "", esc(body)]
        plain = [f"{icon} {title}{note}", "", body]
    lines += ["", f"<i>{foot}</i>"]
    plain += ["", foot]
    return "\n".join(plain), "\n".join(lines)


class TransportError(Exception):
    """Falha ao entregar. A mensagem é um motivo curto e falável, nunca a URL nem o texto."""


@dataclass(frozen=True)
class Result:
    ok: bool
    reason: str = ""


class Notifier:
    def __init__(self, transport=None, db=None, clock=time.time, max_chars: int = MAX_CHARS) -> None:
        self.transport, self.db, self._clock, self.max_chars = transport, db, clock, max_chars
        self._lock = threading.Lock()
        self._memory: list[tuple[float, str]] = []  # sem banco (testes): o mesmo limite, só em memória

    @property
    def configured(self) -> bool:
        return self.transport is not None

    def check(self, text: str) -> str | None:
        """Motivo (falável) para NÃO enviar o texto, ou None se pode."""
        clean = sanitize(text, 100_000)
        if not clean:
            return "A mensagem está vazia."
        if len(clean) > self.max_chars:
            return f"A mensagem tem mais de {self.max_chars} caracteres."
        if redact(clean) != clean or LONG_NUMBER.search(clean):
            return "A mensagem parece conter senha, chave ou número de documento, então não envio."
        return None

    def send(self, text: str, *, kind: str = "user", source: str = "", detail: str = "") -> Result:
        if not self.configured:
            return Result(False, "O envio não está configurado.")
        clean = sanitize(text, 100_000)
        if kind == "alert":  # o código montou o texto: sai mascarado e cortado, não se perde
            clean = sanitize(redact(clean), self.max_chars)
            reason = None if clean else "A mensagem está vazia."
        else:
            reason = self.check(clean)
        if reason:
            log.info("envio recusado (%s): %s", kind, reason)
            return Result(False, reason)
        with self._lock:
            if self._recent(kind) >= LIMITS.get(kind, 10):
                log.warning("envio recusado (%s): limite por hora", kind)
                return Result(False, "Atingi o limite de envios por hora. Tente mais tarde.")
            try:
                plain, html = render(kind, clean, source, detail, datetime.fromtimestamp(self._clock(), TZ))
                self.transport.send(plain, html=html)
                ok, error = True, ""
            except TransportError as exc:
                ok, error = False, str(exc)
            except Exception as exc:  # nunca mostrar a mensagem do erro: pode conter a URL com o token
                ok, error = False, f"falha inesperada ({type(exc).__name__})"
            self._record(kind, source, len(clean), ok, error)
        if ok:
            log.info("mensagem enviada (%s, %s, %d caracteres)", kind, source or "-", len(clean))
            return Result(True)
        log.warning("envio falhou (%s): %s", kind, error)
        return Result(False, f"Não consegui enviar: {error}.")

    def send_async(self, text: str, *, kind: str = "alert", source: str = "", detail: str = "") -> None:
        """Sem travar o loop do microfone (a rede pode levar segundos)."""
        threading.Thread(target=self.send, args=(text,), kwargs={"kind": kind, "source": source, "detail": detail},
                         daemon=True).start()

    # --- limite por hora ---------------------------------------------------------------------------
    def _recent(self, kind: str) -> int:
        since = self._clock() - WINDOW
        if self.db is None:
            return sum(1 for at, k in self._memory if k == kind and at >= since)
        return self.db.run("SELECT COUNT(*) FROM notifications WHERE kind=? AND sent>=?", (kind, since)).fetchone()[0]

    def _record(self, kind: str, source: str, chars: int, ok: bool, error: str) -> None:
        now = self._clock()
        if self.db is None:
            self._memory.append((now, kind))
            return
        self.db.run("INSERT INTO notifications (sent, kind, source, chars, ok, error) VALUES (?,?,?,?,?,?)",
                    (now, kind, source[:30], chars, int(ok), error[:100]))


def from_env(db=None, env=None) -> Notifier:
    """Notifier do ambiente: com Telegram se TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID estiverem corretos; senão, desligado."""
    from ultro.notify.telegram import Telegram

    transport, problem = Telegram.from_env(env)
    if problem:
        log.warning("Telegram desligado: %s", problem)
    return Notifier(transport, db)
