"""Executar um comando de uma LISTA que você cadastra (comandos.txt), atrás da trava de confirmação por voz.

Linha do arquivo: `nome falado = programa argumento1 argumento2`. Exemplo: `rodar testes = .venv/bin/python -m unittest`.
Diga: "rode os testes" ou "execute o comando testes".

Válvulas (o ponto mais perigoso do Ultro, por isso é o mais restrito):
- só roda o que está no arquivo, que SÓ VOCÊ edita; o modelo e a fala não montam comandos, e o que a fala traz
  (argumentos) nunca vai para o comando;
- sem shell (`shell=False`): o comando é uma lista de argumentos, então `;`, `&&`, pipes e variáveis não têm efeito;
- sempre pela confirmação por voz, que lê o nome do comando antes de rodar;
- pasta de trabalho fixa (a do projeto), ambiente mínimo (sem as suas chaves), limite de TIMEOUT segundos, e o grupo
  inteiro de processos é encerrado no limite;
- só o resultado (sucesso ou falha e a última linha da saída) é falado.
"""

from __future__ import annotations

import logging
import os
import re
import shlex
import signal
import subprocess
from pathlib import Path

from ultro.common import sanitize
from ultro.config import ROOT
from ultro.gate import Gate
from ultro.ptnum import plain, spell

log = logging.getLogger("ultro.shell")

ALLOW_FILE = ROOT / "comandos.txt"
TIMEOUT = 60.0

_RUN = re.compile(r"\b(?:rode|roda|rodar|execute|executa|executar)\b\s+(?P<rest>.+)")
_NOISE = {"o", "os", "a", "as", "comando", "de", "do", "da", "por", "favor", "pra", "para"}


def _key(spoken: str) -> str:
    return " ".join(t for t in re.split(r"\W+", plain(spoken)) if t and t not in _NOISE)


def load_allowed(path: Path) -> dict[str, tuple[str, list[str]]]:
    """nome normalizado -> (nome como escrito, argv). Linhas inválidas são ignoradas."""
    allowed: dict[str, tuple[str, list[str]]] = {}
    if not path.is_file():
        return allowed
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, command = line.partition("=")
        try:
            argv = shlex.split(command)
        except ValueError:
            continue
        if _key(name) and argv:
            allowed[_key(name)] = (name.strip(), argv)
    return allowed


def run_command(argv: list[str], cwd: Path = ROOT, timeout: float = TIMEOUT) -> str:
    program = argv[0]
    if "/" in program and not os.path.isabs(program):
        program = str(cwd / program)
    env = {k: v for k in ("PATH", "HOME", "LANG") if (v := os.environ.get(k))}
    try:
        proc = subprocess.Popen([program, *argv[1:]], cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, errors="replace", start_new_session=True)
    except OSError:
        return "Não consegui iniciar esse comando. Confira o caminho no arquivo comandos.txt."
    try:
        output, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        return f"O comando passou de {spell(int(timeout))} segundos e foi interrompido."
    lines = [ln for ln in (output or "").splitlines() if ln.strip()]
    last = f" Última linha: {sanitize(lines[-1], 150)}" if lines else ""
    if proc.returncode == 0:
        return f"Terminou sem erro.{last}"
    return f"Falhou com código {spell(abs(proc.returncode))}.{last}"


class Shell:
    def __init__(self, gate: Gate, path: Path = ALLOW_FILE, cwd: Path = ROOT, run=run_command) -> None:
        self.gate, self.path, self.cwd, self._run = gate, path, cwd, run

    def handle(self, text: str) -> str | None:
        """Pergunta de confirmação (ou recusa clara) a falar; None se a fala não é um pedido de comando."""
        words = plain(text)
        match = _RUN.search(words)
        if not match:
            return None
        explicit = "comando" in re.split(r"\W+", match["rest"])
        allowed = load_allowed(self.path)
        found = allowed.get(_key(match["rest"]))
        if found is None:
            if not explicit:
                return None  # "rode isso" solto não é com este módulo
            if not allowed:
                return "Nenhum comando está cadastrado. Cadastre no arquivo comandos.txt."
            names = "; ".join(sanitize(name, 40) for name, _ in list(allowed.values())[:6])
            return f"Não conheço esse comando. Os cadastrados são: {names}."
        name, argv = found
        return self.gate.propose(f"executar o comando {sanitize(name, 40)}", lambda: self._run(argv, self.cwd))
