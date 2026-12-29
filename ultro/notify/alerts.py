"""Avisa por mensagem quando o Ultro erra sozinho (um processo que "do nada dá erro").

Liga-se ao log do pacote `ultro`: todo registro ERROR/CRITICAL (inclusive exceção de thread e queda do programa) vira um alerta.
O texto leva só o módulo, a mensagem do nosso próprio log (que, por regra do projeto, nunca tem o que você falou) e o TIPO
da exceção, sem traceback. Regras:
- 1 alerta por causa (módulo + tipo de exceção ou texto do log) por execução, para um erro em laço não virar enxurrada; os
  repetidos só entram na contagem do log. Determinista: não depende de relógio;
- o limite por hora do Notifier continua valendo por cima;
- o log do próprio envio (`ultro.notify`) nunca gera alerta, senão uma falha de rede criaria um laço.
"""

from __future__ import annotations

import logging
import sys
import threading

from ultro.core.common import sanitize
from ultro.notify import Notifier

log = logging.getLogger("ultro.notify.alerts")


class AlertHandler(logging.Handler):
    def __init__(self, notifier: Notifier) -> None:
        super().__init__(level=logging.ERROR)
        self.notifier = notifier
        self._seen: dict[str, int] = {}
        self._guard = threading.local()

    def emit(self, record: logging.LogRecord) -> None:
        if record.name.startswith("ultro.notify") or getattr(self._guard, "busy", False):
            return
        self._guard.busy = True
        try:
            source = record.name.removeprefix("ultro.")
            kind = record.exc_info[0].__name__ if record.exc_info and record.exc_info[0] else ""
            key = f"{record.name}|{kind or record.msg}"
            self._seen[key] = self._seen.get(key, 0) + 1
            if self._seen[key] > 1:
                log.info("alerta repetido não reenviado (%s, %d vezes)", source, self._seen[key])
                return
            text = f"Alerta do Ultro [{source}]: {sanitize(record.getMessage(), 200)}" + (f" ({kind})" if kind else "")
            if record.levelno >= logging.CRITICAL:
                self.notifier.send(text, kind="alert", source=source)  # o programa pode estar caindo: envia antes de sair
            else:
                self.notifier.send_async(text, kind="alert", source=source)
        except Exception:  # o alerta nunca pode derrubar quem registrou o erro
            pass
        finally:
            self._guard.busy = False


def install(notifier: Notifier, logger: logging.Logger | None = None) -> AlertHandler | None:
    """Liga o alerta. Sem canal configurado não faz nada."""
    if not notifier.configured:
        return None
    handler = AlertHandler(notifier)
    (logger or logging.getLogger("ultro")).addHandler(handler)
    previous_thread, previous_main = threading.excepthook, sys.excepthook

    def thread_hook(args):
        logging.getLogger("ultro.thread").error("exceção não tratada em thread", exc_info=(args.exc_type, args.exc_value, None))
        previous_thread(args)

    def main_hook(exc_type, exc, tb):
        if not issubclass(exc_type, KeyboardInterrupt):
            logging.getLogger("ultro.main").critical("o Ultro caiu", exc_info=(exc_type, exc, None))
        previous_main(exc_type, exc, tb)

    threading.excepthook, sys.excepthook = thread_hook, main_hook
    return handler
