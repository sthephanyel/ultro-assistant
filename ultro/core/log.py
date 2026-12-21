"""Log de diagnóstico em `logs/ultro.log` (fora do git, com rotação).

Registra tempos e falhas (pedido enviado, primeiro texto, keep-alives, erros,
quanto durou cada resposta) para investigar travamentos depois. **Nunca grava o
que você falou, nem a resposta, nem a chave**: só tamanhos, tempos e mensagens
de erro.
"""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from ultro.core.config import ROOT

LOG_FILE = ROOT / "logs" / "ultro.log"


def setup(path: Path = LOG_FILE) -> Path:
    """Liga o log em arquivo para todo o pacote `ultro`. Chame uma vez, ao iniciar."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logger = logging.getLogger("ultro")
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    return path
