"""Leitura do arquivo .env (só biblioteca padrão).

Regras:
- variável já exportada no terminal vence o arquivo;
- valor vazio (`CHAVE=`) é ignorado;
- formato aceito: `CHAVE=valor`, `export CHAVE="valor"` e linhas de comentário com `#`.
"""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
ENV_FILE = ROOT / ".env"


def load_env(path: Path = ENV_FILE) -> None:
    """Aplica o .env ao ambiente do processo, sem sobrescrever o que já existe."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip().removeprefix("export ").strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        value = value.strip().strip("\"'")
        if value:
            os.environ.setdefault(name.strip(), value)
