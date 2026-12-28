"""Executor genérico de tarefas em segundo plano: roda um comando, lê a saída linha a linha e guarda o resultado.

Não sabe nada de Claude: quem entende o formato da saída é o *adaptador* (ver adapter.py). Aqui ficam só as regras
que valem para qualquer programa externo:

- uma tarefa por vez (o notebook também roda o reconhecimento de voz em tempo real);
- o processo filho roda com prioridade baixa (`nice`) e morre junto com o Ultro (`setpriv --pdeathsig`, o grupo de
  processos é encerrado em `close`): nunca deixa órfão;
- só encerramos o processo que ESTE executor iniciou (por pid/grupo);
- o texto do resultado fica só em memória. O log recebe nome, estado, duração e custo, NUNCA o conteúdo, e o erro do
  programa (stderr) é descartado: pode trazer dados do que ele leu.
"""

from __future__ import annotations

import logging
import os
import shutil
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable, Protocol

log = logging.getLogger("ultro.claude")

RUNNING, DONE, ERROR, CANCELLED = "running", "done", "error", "cancelled"
KILL_GRACE = 3.0  # segundos entre pedir para sair (SIGTERM) e forçar (SIGKILL) ao cancelar


@dataclass
class Event:
    """O que o adaptador entende de uma linha de saída: `step` (andamento), `result` (fim) ou nada."""

    kind: str  # "step" | "result"
    text: str = ""
    detail: str = ""  # linha curta do que está executando (comando, skill, arquivo), para a "janela de terminal" do painel
    error: bool = False
    cost: float | None = None


class Adapter(Protocol):
    def command(self, prompt: str, tools: tuple[str, ...], locked: bool = False, session: str | None = None,
                resume: bool = False) -> list[str]: ...
    def env(self, base: dict[str, str]) -> dict[str, str]: ...
    def parse(self, line: str) -> Event | None: ...


@dataclass
class Job:
    id: int
    name: str
    status: str = RUNNING
    step: str = ""
    result: str = ""
    started: float = field(default_factory=time.monotonic)
    seconds: float = 0.0
    cost: float | None = None
    talk: bool = False  # turno de conversa: o resultado é falado direto, sem o aviso "terminou"
    announced: bool = False  # o aviso de "terminou" já foi falado
    log: list[str] = field(default_factory=list)  # últimas linhas de atividade (sem a saída das ferramentas)

    def seconds_now(self) -> float:
        return self.seconds if self.status != RUNNING else time.monotonic() - self.started


def wrap(command: list[str]) -> list[str]:
    """Prioridade baixa e morte junto com o pai, quando o sistema tem as ferramentas (util-linux/coreutils)."""
    prefix: list[str] = []
    if shutil.which("setpriv"):
        prefix += ["setpriv", "--pdeathsig", "SIGTERM"]
    if shutil.which("nice"):
        prefix += ["nice", "-n", "10"]
    return prefix + command


class JobRunner:
    def __init__(self, adapter: Adapter, cwd: str | None = None, popen=subprocess.Popen,
                 on_change: Callable[[bool], None] | None = None,
                 on_activity: Callable[[str], None] | None = None) -> None:
        self.adapter, self.cwd, self._popen = adapter, cwd, popen
        self.on_change = on_change  # on_change(running): quem quiser acompanhar
        self.on_activity = on_activity  # on_activity(linha): cada comando/skill/arquivo que a tarefa usa
        self._lock = threading.Lock()
        self._jobs: list[Job] = []
        self._proc: subprocess.Popen | None = None
        self._cancelling = False
        self._counter = 0

    # --- consulta ------------------------------------------------------------------------------------------
    def current(self) -> Job | None:
        """A tarefa em andamento, ou a última que terminou."""
        with self._lock:
            return self._jobs[-1] if self._jobs else None

    def running(self) -> bool:
        job = self.current()
        return job is not None and job.status == RUNNING

    def pop_finished(self) -> Job | None:
        """Tarefa que terminou e ainda não foi avisada (cancelada pelo usuário não gera aviso)."""
        with self._lock:
            for job in self._jobs:
                if job.status in (DONE, ERROR) and not job.announced:
                    job.announced = True
                    return job
        return None

    # --- ação ----------------------------------------------------------------------------------------------
    def start(self, name: str, prompt: str, tools: tuple[str, ...] = (), locked: bool = False, session: str | None = None,
              resume: bool = False, talk: bool = False) -> Job | None:
        """Inicia a tarefa. Devolve None se já há uma rodando. Levanta OSError se o programa não existe.

        `locked`: pedido de texto livre (veio da fala): o adaptador aplica as restrições máximas.
        `session`/`resume`: turno de uma conversa (a sessão é guardada para o próximo turno retomar)."""
        with self._lock:
            if self._jobs and self._jobs[-1].status == RUNNING:
                return None
            self._counter += 1
            job = Job(self._counter, name, talk=talk)
            self._jobs = [*self._jobs[-1:], job]  # guarda só a anterior (para "me lê" depois de uma nova falhar)
            self._cancelling = False
        try:
            proc = self._popen(
                wrap(self.adapter.command(prompt, tools, locked, session, resume)),
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                env=self.adapter.env(dict(os.environ)), cwd=self.cwd, start_new_session=True,
            )
        except OSError:
            job.status = ERROR
            raise
        self._proc = proc
        log.info("tarefa %d iniciada (%s)", job.id, name)
        self._notify()
        threading.Thread(target=self._read, args=(job, proc), daemon=True).start()
        return job

    def forget_talk(self) -> None:
        """Esquece os turnos de conversa (job.talk): acabada a conversa, nenhum deles vale como "resultado" pendente."""
        with self._lock:
            self._jobs = [job for job in self._jobs if not job.talk]

    def cancel(self) -> bool:
        """Cancela a tarefa em andamento, se houver. Só mexe no processo que este executor criou."""
        proc = self._proc
        if proc is None or not self.running():
            return False
        self._cancelling = True
        self._kill(proc)
        return True

    def close(self) -> None:
        """Ao encerrar o Ultro: nada fica rodando."""
        self.cancel()

    # --- interno -------------------------------------------------------------------------------------------
    def _kill(self, proc: subprocess.Popen) -> None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            return
        try:
            proc.wait(timeout=KILL_GRACE)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass

    def _read(self, job: Job, proc: subprocess.Popen) -> None:
        final: Event | None = None
        try:
            for line in _lines(proc.stdout):
                event = self.adapter.parse(line)
                if event is None:
                    continue
                if event.kind == "step":
                    job.step = event.text
                    if event.detail:
                        job.log = [*job.log[-19:], event.detail]
                        self._activity(event.detail)
                elif event.kind == "result":
                    final = event
        except Exception:  # um erro lendo/interpretando não pode derrubar o Ultro
            log.exception("erro ao ler a saída da tarefa %d", job.id)
        finally:
            code = proc.wait()
            job.seconds = time.monotonic() - job.started
            if self._cancelling:
                job.status = CANCELLED
            elif final is not None and not final.error:
                job.status, job.result, job.cost = DONE, final.text, final.cost
            else:
                job.status, job.cost = ERROR, (final.cost if final else None)
            log.info("tarefa %d terminou: %s em %.1f s (código %s, custo %s)", job.id, job.status, job.seconds, code, job.cost)
            self._proc = None
            self._notify()

    def _activity(self, line: str) -> None:
        if self.on_activity:
            try:
                self.on_activity(line)
            except Exception:
                log.exception("on_activity falhou")

    def _notify(self) -> None:
        if self.on_change:
            try:
                self.on_change(self.running())
            except Exception:
                log.exception("on_change falhou")


def _lines(stream) -> Iterable[str]:
    for line in iter(stream.readline, ""):
        yield line
