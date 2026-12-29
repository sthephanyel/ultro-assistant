import os
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from ultro import tools
from ultro.actions.abilities import ABILITIES, abilities_prompt, help_reply, is_help
from ultro.actions.agenda import Agenda
from ultro.actions.commands import Commands
from ultro.actions.timers import Timers
from ultro.actions.gate import Gate
from ultro.core.db import Database
from ultro.actions.tasks import Tasks
from ultro.tools import health, logs, web

COMMANDS = {"timers", "agenda", "telegram", "filewrite", "shell"}  # capacidades tratadas por ultro/actions/commands.py, não por TOOLS


def _offline(*args, **kwargs):
    raise OSError("sem rede nos testes")


class AbilitiesTest(unittest.TestCase):
    def test_every_tool_has_an_ability_and_vice_versa(self):
        names = {name for name, _ in tools.TOOLS} | COMMANDS
        self.assertEqual(names, set(ABILITIES))

    def test_every_example_triggers_its_own_capability(self):
        """A frase ensinada ao usuário (e ao modelo) tem de acionar mesmo a capacidade."""
        by_name = dict(tools.TOOLS)
        web.reset()
        self.addCleanup(web.reset)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(urllib.request, "urlopen", _offline), \
                mock.patch.dict(os.environ):
            (Path(tmp) / "logs.txt").write_text("api = file:/dev/null\n")  # listas pessoais: só estas entradas, nunca as suas
            (Path(tmp) / "urls.txt").write_text("api = http://127.0.0.1:9/\n")
            for module, name, file in ((logs, "LOGS_FILE", "logs.txt"), (health, "URLS_FILE", "urls.txt")):
                patch = mock.patch.object(module, name, Path(tmp) / file)
                patch.start()
                self.addCleanup(patch.stop)
            os.environ.pop("TAVILY_API_KEY", None)  # nunca gastar a cota da busca num teste
            gate = Gate()
            commands = Commands(gate, Timers(), Tasks(gate, Path(tmp) / "tasks.md"),
                                agenda=Agenda(gate, Database(Path(tmp) / "ultro.db")))
            for key, (_, examples) in ABILITIES.items():
                for phrase in examples:
                    with self.subTest(key=key, phrase=phrase):
                        if key in COMMANDS or "anote" in phrase:
                            self.assertIsNotNone(commands.handle(phrase))
                        else:
                            self.assertTrue(by_name[key](phrase), "a ferramenta não reconheceu a frase")

    def test_prompt_lists_every_capability_and_tells_to_teach_the_phrase(self):
        prompt = abilities_prompt()
        for what, examples in ABILITIES.values():
            self.assertIn(what, prompt)
            self.assertIn(examples[0], prompt)
        self.assertIn("NÃO diga que não consegue", prompt)

    def test_help_phrases(self):
        for phrase in ("O que você sabe fazer?", "o que você consegue fazer", "quais são as suas ferramentas?",
                       "quais comandos você tem", "me ajuda", "para que você serve?"):
            with self.subTest(phrase=phrase):
                self.assertTrue(is_help(phrase))

    def test_help_does_not_swallow_real_commands(self):
        for phrase in ("faça um timer de cinco minutos", "que horas são?", "anote a tarefa ajudar o João",
                       "me avise daqui a dez minutos", "o que você acha do dólar?"):
            with self.subTest(phrase=phrase):
                self.assertFalse(is_help(phrase))

    def test_help_is_answered_locally_and_speakable(self):
        with tempfile.TemporaryDirectory() as tmp:
            commands = Commands(Gate(), Timers(), Tasks(Gate(), Path(tmp) / "tasks.md"))
            reply = commands.handle("o que você sabe fazer?")
        self.assertEqual(reply, help_reply())
        self.assertFalse(any(ch.isdigit() for ch in reply), "a voz erra dígitos")

    def test_pending_confirmation_wins_over_help(self):
        with tempfile.TemporaryDirectory() as tmp:
            gate = Gate()
            commands = Commands(gate, Timers(), Tasks(gate, Path(tmp) / "tasks.md"))
            commands.handle("anote a tarefa comprar pão")
            self.assertNotEqual(commands.handle("o que você sabe fazer?"), help_reply())


if __name__ == "__main__":
    unittest.main()
