"""Criar um arquivo de texto novo na pasta ULTRO_FILES_DIR, atrás da trava de confirmação por voz.

"crie o arquivo ideias com o texto comprar um domínio". Válvulas:
- só cria, NUNCA sobrescreve, apaga nem edita (pedidos desse tipo recebem resposta clara aqui; se fossem à LLM, ela
  poderia inventar "feito" sem gravar nada);
- o nome falado vira um nome seguro (letras e números, hífen) com extensão .md ou .txt, sempre dentro da pasta;
- o texto lido em voz alta é exatamente o gravado, e só grava depois do "sim, pode ir";
- escrita atômica, permissão 600, no máximo MAX_CHARS caracteres;
- sem ULTRO_FILES_DIR a escrita fica desligada.
"""

from __future__ import annotations

import logging
import re

from ultro.core.common import files_dir, sanitize
from ultro.actions.files import atomic_write
from ultro.actions.gate import Gate
from ultro.core.ptnum import plain

log = logging.getLogger("ultro.filewriter")

MAX_CHARS = 2000
MAX_NAME = 60
EXTENSIONS = ("md", "txt")

_CREATE = re.compile(
    r"\b(?:crie|cria|criar|salve|salva|salvar|grave|grava|gravar|escreva|escreve|escrever)\b\s+(?:um\s+|uma\s+|o\s+|a\s+)?"
    r"(?:novo\s+|nova\s+)?(?:arquivo|nota)\b\s*(?:chamado\s+|chamada\s+|com o nome\s+|de nome\s+|nomeado\s+)?"
    r"(?P<name>.+?)\s+(?:com o texto|com o conteudo|dizendo|contendo|com)\s+(?P<body>.+)", re.S)
_CREATE_VERB = re.compile(r"\b(?:cri\w*|salv\w*|grav\w*|escrev\w*)\b.{0,30}\b(?:arquivo|nota)\b")
_UNSUPPORTED = re.compile(r"\b(?:apag\w*|delet\w*|remov\w*|exclu\w*|edit\w*|alter\w*|renome\w*|sobrescrev\w*|mud\w*)\b.{0,40}\barquivo\b")
_NOISE = {"chamado", "chamada", "o", "a", "de", "do", "da"}


def _safe_name(spoken: str) -> str:
    """"ideias de viagem ponto md" -> "ideias-de-viagem.md" ("" se não sobrou nome)."""
    tokens = [t for t in re.split(r"\W+", plain(spoken)) if t]
    extension = "md"
    if "ponto" in tokens:
        at = tokens.index("ponto")
        tail = tokens[at + 1:at + 2]
        tokens = tokens[:at]
        extension = tail[0] if tail and tail[0] in EXTENSIONS else "md"
    elif tokens and tokens[-1] in EXTENSIONS:
        extension = tokens.pop()
    while tokens and tokens[0] in _NOISE:  # "chamado", "o"... só sobram no começo; "ideias de viagem" mantém o "de"
        tokens.pop(0)
    stem = "-".join(tokens)[:MAX_NAME].strip("-")
    return f"{stem}.{extension}" if stem else ""


class FileWriter:
    def __init__(self, gate: Gate) -> None:
        self.gate = gate

    def handle(self, text: str) -> str | None:
        """Devolve a PERGUNTA de confirmação (ou uma recusa clara) a falar; None se a fala não é com este módulo."""
        words = plain(text)
        if _UNSUPPORTED.search(words):
            return "Eu só crio arquivos novos por voz. Não apago, edito nem sobrescrevo arquivos."
        match = _CREATE.search(words)
        if not match:
            if _CREATE_VERB.search(words):
                return "Não entendi. Para criar, diga: crie o arquivo, o nome, com o texto, e o conteúdo."
            return None
        root = files_dir()
        if root is None:
            return "A criação de arquivos não está configurada. Defina ULTRO_FILES_DIR no arquivo .env."
        name = _safe_name(match["name"])
        body = sanitize(text[match.start("body"):match.end("body")].strip(" .,;:"), MAX_CHARS)
        if not name or not body:
            return "Não entendi o nome ou o texto. Diga: crie o arquivo, o nome, com o texto, e o conteúdo."
        path = root / name
        if path.exists():
            return "Já existe um arquivo com esse nome. Escolha outro nome."

        def action() -> str:
            if path.exists():  # relê: pode ter sido criado desde a pergunta
                return "Já existe um arquivo com esse nome. Não criei nada."
            atomic_write(path, body + "\n")
            log.info("arquivo criado (%d caracteres)", len(body))
            return "Arquivo criado."

        return self.gate.propose(f"criar o arquivo {name.rsplit('.', 1)[0]}, ponto {name.rsplit('.', 1)[1]}, com o texto: {sanitize(body, 120)}", action)
