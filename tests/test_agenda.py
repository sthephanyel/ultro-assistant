import os
import stat
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from ultro.actions import agenda as agenda_module
from ultro.actions.agenda import Agenda, When, next_run, parse_when, spell_hour
from ultro.actions.gate import Gate
from ultro.core.common import TZ
from ultro.core.db import Database
from ultro.core.ptnum import plain, words_to_digits

NOW = datetime(2026, 12, 28, 10, 0, tzinfo=TZ)  # segunda-feira


class Clock:
    def __init__(self, now=NOW):
        self.now = now

    def __call__(self):
        return self.now


def words(text):
    return words_to_digits(plain(text))


class ParseTests(unittest.TestCase):
    def test_variants(self):
        cases = {
            "amanhã às nove horas": ("once", 9, 0),
            "às nove e meia da noite": ("once", 21, 30),
            "às oito e quinze": ("once", 8, 15),
            "todo dia às oito": ("daily", 8, 0),
            "de segunda a sexta às seis e quarenta e cinco": ("weekdays", 6, 45),
            "toda segunda às dez horas": ("weekly", 10, 0),
            "depois de amanhã às sete": ("once", 7, 0),
            "ao meio-dia": ("once", 12, 0),
        }
        for text, (kind, hour, minute) in cases.items():
            with self.subTest(text=text):
                when = parse_when(words(text), NOW)
                self.assertIsInstance(when, When)
                self.assertEqual((when.kind, when.hour, when.minute), (kind, hour, minute))

    def test_without_clock_or_date_is_not_agenda(self):
        self.assertIsNone(parse_when(words("me lembra de beber água"), NOW))

    def test_date_without_clock_asks(self):
        self.assertIsInstance(parse_when(words("me lembra amanhã de ligar"), NOW), str)

    def test_invalid_clock(self):
        self.assertIsInstance(parse_when(words("às vinte e cinco horas"), NOW), str)

    def test_day_of_month_and_weekday(self):
        self.assertEqual(next_run(parse_when(words("dia 30 às nove"), NOW), NOW).day, 30)
        self.assertEqual(next_run(parse_when(words("na sexta às nove"), NOW), NOW).weekday(), 4)

    def test_past_time_today_goes_tomorrow(self):
        self.assertEqual(next_run(When("once", 8, 0), NOW).day, 29)

    def test_weekdays_skip_weekend(self):
        friday_evening = datetime(2027, 1, 1, 20, 0, tzinfo=TZ)
        self.assertEqual(next_run(When("weekdays", 9, 0), friday_evening).weekday(), 0)

    def test_spell_hour(self):
        self.assertEqual(spell_hour(9, 0), "nove horas")
        self.assertEqual(spell_hour(1, 0), "uma hora")
        self.assertEqual(spell_hour(21, 30), "vinte e uma e meia")
        self.assertEqual(spell_hour(12, 0), "meio-dia")


class AgendaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "ultro.db"
        self.clock = Clock()
        self.gate = Gate()
        self.db = Database(self.path)
        self.addCleanup(self.db.close)
        self.agenda = Agenda(self.gate, self.db, self.clock)

    def say(self, text):
        return self.agenda.handle(text)

    def confirm(self):
        return self.gate.answer("sim, pode ir")

    def due(self):
        self.agenda._next_check = 0
        return self.agenda.pop_due()

    def test_nothing_saved_before_confirmation(self):
        reply = self.say("me lembra amanhã às nove de ligar para o João")
        self.assertIn("amanhã, às nove horas", reply)
        self.assertIn("ligar para o João", reply)
        self.assertEqual(self.db.run("SELECT COUNT(*) FROM reminders").fetchone()[0], 0)
        self.assertEqual(self.confirm(), "Lembrete agendado.")
        self.assertEqual(self.db.run("SELECT COUNT(*) FROM reminders").fetchone()[0], 1)

    def test_refusal_saves_nothing(self):
        self.say("me lembra amanhã às nove de ligar para o João")
        self.gate.answer("não")
        self.assertEqual(self.db.run("SELECT COUNT(*) FROM reminders").fetchone()[0], 0)

    def test_not_agenda_goes_on(self):
        for text in ("me avise daqui a dez minutos para tomar água", "que horas são?", "você lembra o que aconteceu às nove?"):
            with self.subTest(text=text):
                self.assertIsNone(self.say(text))

    def test_fires_once_then_done(self):
        self.say("me lembra amanhã às nove de ligar para o João")
        self.confirm()
        self.assertIsNone(self.due())
        self.clock.now = NOW + timedelta(days=1)  # amanhã 10:00: 1h de atraso
        self.assertIn("você tinha um lembrete às nove horas", self.due())
        self.assertIsNone(self.due())  # nunca avisa duas vezes
        self.assertEqual(self.db.run("SELECT status FROM reminders").fetchone()[0], "done")

    def test_on_time_message(self):
        self.say("me lembra amanhã às nove de ligar para o João")
        self.confirm()
        self.clock.now = datetime(2026, 12, 29, 9, 0, 30, tzinfo=TZ)
        self.assertEqual(self.due(), "Senhor, lembrete: ligar para o João.")

    def test_daily_repeats(self):
        self.say("me lembra todo dia às oito de tomar o remédio")
        self.confirm()
        self.clock.now = datetime(2026, 12, 29, 8, 0, 5, tzinfo=TZ)
        self.assertIn("tomar o remédio", self.due())
        row = self.db.run("SELECT status, next_run FROM reminders").fetchone()
        self.assertEqual(row["status"], "active")
        self.assertTrue(row["next_run"].startswith("2026-12-30T08:00"))

    def test_survives_restart(self):
        self.say("me lembra amanhã às nove de ligar para o João")
        self.confirm()
        self.db.close()
        db = Database(self.path)
        self.addCleanup(db.close)
        agenda = Agenda(self.gate, db, Clock(NOW + timedelta(days=1)))
        agenda._next_check = 0
        self.assertIn("ligar para o João", agenda.pop_due())

    def test_list_and_cancel(self):
        self.assertEqual(self.say("quais são os meus compromissos?"), "Não há lembretes agendados.")
        self.say("me lembra amanhã às nove de ligar para o João")
        self.confirm()
        self.assertIn("ligar para o João", self.say("quais são os meus compromissos?"))
        self.assertIn("cancelar", self.say("cancelar o compromisso número um"))
        self.assertEqual(self.db.run("SELECT status FROM reminders").fetchone()[0], "active")
        self.assertEqual(self.confirm(), "Lembrete cancelado.")
        self.assertEqual(self.db.run("SELECT status FROM reminders").fetchone()[0], "cancelled")
        self.assertIsNone(self.due())

    def test_limit(self):
        for _ in range(agenda_module.MAX_ACTIVE):
            self.say("me lembra amanhã às nove de ligar para o João")
            self.confirm()
        self.assertIn("Cancele algum", self.say("me lembra amanhã às dez de ligar para o João"))

    def test_label_is_sanitized_and_capped(self):
        self.say("me lembra amanhã às nove de " + "palavra " * 30)
        self.confirm()
        self.assertLessEqual(len(self.db.run("SELECT label FROM reminders").fetchone()[0]), agenda_module.MAX_LABEL)

    def test_sql_injection_is_inert(self):
        self.say("me lembra amanhã às nove de x'); DROP TABLE reminders;--")
        self.confirm()
        self.assertEqual(self.db.run("SELECT COUNT(*) FROM reminders").fetchone()[0], 1)


class IntegrationTests(unittest.TestCase):
    def test_agenda_wins_over_timers_for_clock_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            from ultro.actions.commands import Commands
            from ultro.actions.tasks import Tasks
            from ultro.actions.timers import Timers
            gate = Gate()
            db = Database(Path(tmp) / "ultro.db")
            self.addCleanup(db.close)
            commands = Commands(gate, Timers(), Tasks(gate, Path(tmp) / "tasks.md"), agenda=Agenda(gate, db, Clock()))
            self.assertIn("agendar um lembrete", commands.handle("me avisa às nove horas de ligar para o João"))
            self.assertNotIn("agendar", commands.handle("me avise daqui a nove horas para ligar") or "")

    def test_next_notice_speaks_due_reminder(self):
        with tempfile.TemporaryDirectory() as tmp:
            from ultro.actions.commands import Commands
            from ultro.actions.tasks import Tasks
            from ultro.actions.timers import Timers
            gate, clock = Gate(), Clock()
            db = Database(Path(tmp) / "ultro.db")
            self.addCleanup(db.close)
            agenda = Agenda(gate, db, clock)
            commands = Commands(gate, Timers(), Tasks(gate, Path(tmp) / "tasks.md"), agenda=agenda)
            commands.handle("me lembra amanhã às nove de ligar para o João")
            commands.handle("sim, pode ir")
            clock.now = datetime(2026, 12, 29, 9, 0, 5, tzinfo=TZ)
            agenda._next_check = 0
            self.assertEqual(commands.next_notice(), ("Senhor, lembrete: ligar para o João.", "alert"))


class DatabaseTests(unittest.TestCase):
    def test_migrations_have_no_semicolon_in_comments(self):
        from ultro.core.db import MIGRATIONS
        for number, sql in enumerate(MIGRATIONS, 1):
            for line in sql.splitlines():
                if "--" in line:
                    self.assertNotIn(";", line.split("--", 1)[1], f"migração {number}")

    def test_permissions_and_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ultro.db"
            db = Database(path)
            self.addCleanup(db.close)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            self.assertEqual(db.version, len(__import__("ultro.core.db", fromlist=["MIGRATIONS"]).MIGRATIONS))
            db.close()
            Database(path).close()  # reabrir não refaz a migração

    def test_newer_database_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ultro.db"
            db = Database(path)
            db.run("PRAGMA user_version=99")
            db.close()
            with self.assertRaises(Exception):
                Database(path)


if __name__ == "__main__":
    unittest.main()
