"""Banco local do Ultro: um arquivo SQLite (`ultro.db`), só da biblioteca padrão. Sem servidor, sem Docker.

Regras:
- guarda ESTADO que o código grava e consulta (agenda, e no futuro aprovações lembradas e registros). O que você edita à
  mão continua em texto (memory.md, tasks.md, comandos.txt);
- NUNCA guarda conteúdo de e-mail ou de mensagem, nem o que o Claude Code leu: só metadados;
- o arquivo é seu e fica fora do Git (permissão 600 ao criar);
- o esquema evolui por MIGRATIONS (lista de passos numerados, versão em `PRAGMA user_version`): um banco antigo é
  atualizado sozinho ao abrir, nunca recriado;
- uma conexão por processo, protegida por trava (o loop do microfone e as threads do Ultro podem chamar).
"""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
from pathlib import Path

from ultro.core.config import ROOT

log = logging.getLogger("ultro.db")

DB_FILE = ROOT / "ultro.db"
ENV = "ULTRO_DB"  # caminho alternativo do arquivo

MIGRATIONS: tuple[str, ...] = (
    # 1: agenda (lembretes agendados)
    """
    CREATE TABLE reminders (
        id        INTEGER PRIMARY KEY AUTOINCREMENT,
        label     TEXT    NOT NULL,
        kind      TEXT    NOT NULL,               -- once | daily | weekdays | weekly
        at_time   TEXT    NOT NULL,               -- HH:MM (horário local)
        weekday   INTEGER,                        -- 0=segunda ... 6=domingo (só weekly)
        next_run  TEXT,                           -- ISO com fuso, NULL quando não há próxima
        status    TEXT    NOT NULL DEFAULT 'active',  -- active | done | cancelled
        created   TEXT    NOT NULL
    );
    CREATE INDEX reminders_due ON reminders (status, next_run);
    CREATE TABLE reminder_runs (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        reminder_id INTEGER NOT NULL,
        due         TEXT    NOT NULL,             -- quando deveria avisar
        fired       TEXT    NOT NULL,             -- quando avisou
        late        INTEGER NOT NULL DEFAULT 0    -- 1 = avisou atrasado (o Ultro estava fechado ou ocupado)
    );
    """,
    # 2: envios de notificação (só metadados: nunca o texto da mensagem)
    """
    CREATE TABLE notifications (
        id      INTEGER PRIMARY KEY AUTOINCREMENT,
        sent    REAL    NOT NULL,                 -- instante do envio (segundos desde 1970)
        kind    TEXT    NOT NULL,                 -- user | reminder | alert
        source  TEXT    NOT NULL DEFAULT '',      -- quem pediu (ex.: voz, agenda, claude)
        chars   INTEGER NOT NULL,
        ok      INTEGER NOT NULL,
        error   TEXT    NOT NULL DEFAULT ''
    );
    CREATE INDEX notifications_recent ON notifications (kind, sent);
    """,
)


class Database:
    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path or os.environ.get(ENV) or DB_FILE).expanduser()
        self.lock = threading.RLock()
        new = not self.path.exists()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None)  # commit explícito
        self.conn.row_factory = sqlite3.Row
        if new:
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                log.warning("não consegui restringir a permissão do banco")
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self._migrate()

    @property
    def version(self) -> int:
        return self.conn.execute("PRAGMA user_version").fetchone()[0]

    def _migrate(self) -> None:
        with self.lock:
            current = self.version
            if current > len(MIGRATIONS):
                raise RuntimeError(f"o banco {self.path.name} é de uma versão mais nova do Ultro ({current})")
            for number in range(current, len(MIGRATIONS)):
                self.conn.execute("BEGIN")
                try:
                    for statement in filter(None, (s.strip() for s in MIGRATIONS[number].split(";"))):
                        self.conn.execute(statement)
                    self.conn.execute(f"PRAGMA user_version={number + 1}")
                    self.conn.execute("COMMIT")
                except Exception:
                    self.conn.execute("ROLLBACK")
                    raise
                log.info("banco atualizado para a versão %d", number + 1)

    def run(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        """Uma instrução (com commit automático). Sempre com parâmetros `?`, nunca texto montado."""
        with self.lock:
            return self.conn.execute(sql, params)

    def close(self) -> None:
        with self.lock:
            self.conn.close()
