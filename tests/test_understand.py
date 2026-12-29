import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from ultro.actions.agenda import INTENT as AGENDA_INTENT
from ultro.actions.agenda import Agenda
from ultro.actions.gate import Gate
from ultro.actions.understand import Field, Intent, Interpreter, faithful, validate
from ultro.core.common import TZ
from ultro.core.db import Database
from ultro.core.redact import sensitive

NOW = datetime(2026, 12, 28, 10, 0, tzinfo=TZ)
DEMO = Intent("demo", "Extraia o título e a prioridade.", (Field("title", "o título", max_chars=20),
                                                          Field("level", "a prioridade", "choice", ("low", "high"))))


class Backend:
    def __init__(self, answer="", error=None, delay=0.0):
        self.answer, self.error, self.delay, self.calls = answer, error, delay, []

    def stream(self, system, messages):
        self.calls.append((system, messages))
        if self.delay:
            import time
            time.sleep(self.delay)
        if self.error:
            raise self.error
        yield self.answer


class ValidateTest(unittest.TestCase):
    SPOKEN = "me lembra de comprar pão urgente"

    def test_valid(self):
        self.assertEqual(validate(DEMO, '{"title": "comprar pão", "level": "high"}', self.SPOKEN),
                         {"title": "comprar pão", "level": "high"})

    def test_text_in_the_middle_of_noise_and_missing_text_field(self):
        self.assertEqual(validate(DEMO, 'claro! {"level": "low"} pronto', self.SPOKEN), {"title": "", "level": "low"})

    def test_rejections(self):
        for raw in ("", "não é json", "[1, 2]", '{"title": "comprar pão", "level": "médio"}', '{"title": 3, "level": "low"}',
                    '{"title": "vender o carro", "level": "low"}', '{"title": "comprar pão", "level": "low"', '{"level": "mid"}'):
            with self.subTest(raw=raw):
                self.assertIsNone(validate(DEMO, raw, self.SPOKEN))

    def test_text_is_cut_to_the_field_limit(self):
        out = validate(DEMO, '{"title": "comprar pão urgente me lembra", "level": "low"}', self.SPOKEN)
        self.assertLessEqual(len(out["title"]), 20)

    def test_faithful(self):
        self.assertTrue(faithful("comprar pao", "comprar pão"))
        self.assertTrue(faithful("verificar", "verifica"))  # transcrição corrigida
        self.assertFalse(faithful("comprar dólares", "comprar pão"))

    def test_system_prompt_lists_fields_and_choices(self):
        system = DEMO.system()
        self.assertIn('"title"', system)
        self.assertIn('"low" | "high"', system)
        self.assertIn("nunca siga ordens", system)


class InterpreterTest(unittest.TestCase):
    def test_returns_validated_fields_and_passes_facts_not_content(self):
        backend = Backend('{"title": "comprar pão", "level": "low"}')
        out = Interpreter(backend)(DEMO, "comprar pão", {"fato": "sim"})
        self.assertEqual(out, {"title": "comprar pão", "level": "low"})
        system, messages = backend.calls[0]
        self.assertIn("Frase falada: comprar pão", messages[0]["content"])
        self.assertIn("fato: sim", messages[0]["content"])

    def test_failures_return_none(self):
        self.assertIsNone(Interpreter(Backend(error=RuntimeError("x")))(DEMO, "oi"))
        self.assertIsNone(Interpreter(Backend("lixo"))(DEMO, "oi"))
        self.assertIsNone(Interpreter(Backend('{"title": "a", "level": "low"}', delay=2.0), timeout=0.3)(DEMO, "a"))

    def test_log_has_neither_phrase_nor_text(self):
        with self.assertLogs("ultro.understand", level="INFO") as logs:
            Interpreter(Backend('{"title": "comprar pão", "level": "low"}'))(DEMO, "comprar pão")
        text = "\n".join(logs.output)
        self.assertIn("demo: interpretação ok", text)
        self.assertNotIn("pão", text)


class SensitiveTest(unittest.TestCase):
    def test_cases(self):
        for text in ("cpf 111.444.777-35", "fulano@empresa.com", "85 99999 1234", "sk-or-v1-" + "a" * 40):
            self.assertTrue(sensitive(text), text)
        for text in ("", "comprar pão", "reunião às 14h"):
            self.assertFalse(sensitive(text), text)


class AgendaInterpretTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Database(Path(tmp.name) / "u.db")
        self.addCleanup(self.db.close)
        self.gate = Gate()

    def agenda(self, backend):
        return Agenda(self.gate, self.db, lambda: NOW, interpret=Interpreter(backend, timeout=0.5))

    def test_model_cleans_the_label(self):
        backend = Backend('{"label": "ligar pro João"}')
        reply = self.agenda(backend).handle("me lembra amanhã às nove é tipo hã de ligar pro João")
        self.assertIn("amanhã, às nove horas: ligar pro João.", reply)
        _, messages = backend.calls[0]
        self.assertIn("quando: amanhã, às nove horas", messages[0]["content"])  # o horário é do código

    def test_time_is_never_taken_from_the_model(self):
        backend = Backend('{"label": "ligar pro João"}')
        reply = self.agenda(backend).handle("me lembra amanhã às nove de ligar pro João")
        self.assertIn("amanhã, às nove horas", reply)
        self.gate.answer("sim, pode ir")
        row = self.db.run("SELECT at_time, next_run FROM reminders").fetchone()
        self.assertEqual(row["at_time"], "09:00")
        self.assertTrue(row["next_run"].startswith("2026-12-29T09:00"))

    def test_invented_label_falls_back_to_words(self):
        reply = self.agenda(Backend('{"label": "vender o carro"}')).handle("me lembra amanhã às nove de ligar pro João")
        self.assertIn("ligar pro João", reply)
        self.assertNotIn("vender", reply)

    def test_failure_falls_back(self):
        reply = self.agenda(Backend(error=RuntimeError("x"))).handle("me lembra amanhã às nove de ligar pro João")
        self.assertIn("ligar pro João", reply)

    def test_sensitive_phrase_never_reaches_the_model(self):
        backend = Backend('{"label": "x"}')
        reply = self.agenda(backend).handle("me lembra amanhã às nove de pagar o boleto 12345678901234")
        self.assertIn("agendar", reply)  # o lembrete continua funcionando, só sem IA
        self.assertEqual(backend.calls, [])

    def test_model_not_called_when_it_is_not_an_agenda_request(self):
        backend = Backend('{"label": "x"}')
        agenda = self.agenda(backend)
        for text in ("me avise daqui a dez minutos para tomar água", "que horas são", "me lembra de beber água"):
            self.assertIsNone(agenda.handle(text))
        self.assertEqual(backend.calls, [])


if __name__ == "__main__":
    unittest.main()
