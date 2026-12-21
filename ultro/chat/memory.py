"""Memória manual: fatos que o usuário escreve em `memory.md`.

O arquivo inteiro vai no prompt de sistema, a cada conversa. Só o usuário edita:
o modelo nunca grava, porque um erro do reconhecimento de voz viraria "fato"
guardado. Lido uma vez ao iniciar (reinicie depois de editar).

Formato livre em markdown. Escreva na terceira pessoa ("O usuário se chama Ana"):
em primeira pessoa ("Meu nome é Ana") o modelo pode confundir o usuário com ele mesmo.
Sugestão de seções: Identidade, Preferências,
Projetos, Pessoas, Notas. Comentários `<!-- ... -->` são ignorados.
"""

from __future__ import annotations

import re
from pathlib import Path

from ultro.core.config import ROOT

MEMORY_FILE = ROOT / "memory.md"

# Acima disso o --check avisa. Nada é cortado em silêncio: o que está no arquivo
# vai inteiro, e o custo em tokens de cada chamada é seu.
MAX_CHARS = 2000

HEADER = """\
# Memória sobre o usuário

As notas abaixo foram escritas pelo USUÁRIO e descrevem o USUÁRIO, não você. \
Você é o Ultro: nome, sobrenome, cidade e demais dados das notas nunca são seus. \
Quando uma nota disser "eu", "meu" ou "minha", quem fala é o usuário. \
Use os fatos com naturalidade e nunca os recite como lista. São a única fonte \
confiável sobre ele: se algo não estiver aqui nem na conversa, você não sabe."""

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
