"""Memória manual: fatos que o usuário escreve em `memory.md`.

O arquivo inteiro vai no prompt de sistema, a cada conversa. Só o usuário edita:
o modelo nunca grava, porque um erro do reconhecimento de voz viraria "fato"
guardado. Lido uma vez ao iniciar (reinicie depois de editar).

Formato livre em markdown; sugestão de seções: Identidade, Preferências,
Projetos, Pessoas, Notas. Comentários `<!-- ... -->` são ignorados.
"""

from __future__ import annotations

import re
from pathlib import Path

from ultro.config import ROOT

MEMORY_FILE = ROOT / "memory.md"

# Acima disso o --check avisa. Nada é cortado em silêncio: o que está no arquivo
# vai inteiro, e o custo em tokens de cada chamada é seu.
MAX_CHARS = 2000

HEADER = """\
# Memória

Fatos que o usuário registrou sobre si e sobre o contexto. Use-os com naturalidade \
e nunca os recite como lista. São a única fonte confiável sobre ele: se algo não \
estiver aqui nem na conversa, você não sabe."""

_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


def read_memory(path: Path = MEMORY_FILE) -> str:
    """Conteúdo do arquivo sem comentários. Vazio se não existe ou não tem fatos."""
    if not path.is_file():
        return ""
    return _COMMENT.sub("", path.read_text(encoding="utf-8")).strip()


def memory_block(path: Path = MEMORY_FILE) -> str:
    """Bloco para o prompt de sistema ("" se não há memória)."""
    facts = read_memory(path)
    return f"{HEADER}\n\n{facts}" if facts else ""
