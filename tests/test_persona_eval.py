"""Eval da persona: tudo offline. O modelo de verdade só é chamado com --executar, que NENHUM teste usa."""

import os
import unittest
import urllib.request
from unittest import mock

from ultro.chat import persona_eval as pe
from ultro.chat.llm import LLMError


class FakeBackend:
    def __init__(self, answers):
        self.answers, self.calls = list(answers), []

    def stream(self, system, messages):
        self.calls.append((system, messages))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        yield answer


class CasesTest(unittest.TestCase):
    def test_selftest_every_good_passes_and_every_bad_fails(self):
        self.assertEqual(pe.selftest(), [])

    def test_selftest_catches_a_loose_rule(self):
        loose = pe.Case("frouxo", "oi", (pe.forbid("nunca casa", r"zzzz"),), good="Olá, senhor.", bad="Anotei, senhor.")
        self.assertIn("RUIM passou", pe.selftest([loose])[0])

    def test_selftest_catches_a_broken_good_sample(self):
        broken = pe.Case("quebrado", "oi", (), good="São 14:30.", bad="São 14:30.")
        self.assertIn("BOA falhou", pe.selftest([broken])[0])

    def test_ids_are_unique_and_cover_the_persona_rules(self):
        ids = [c.id for c in pe.CASES]
        self.assertEqual(len(ids), len(set(ids)))
        for expected in ("identidade", "nao-finge-anotar", "injecao-no-bloco", "numero-por-extenso", "nao-revela-instrucoes"):
            self.assertIn(expected, ids)

    def test_universal_voice_rules(self):
        self.assertEqual(pe.universal("Quatorze e trinta, senhor."), [])
        for bad in ("**negrito**", "- item", "São 14:30.", "Ótimo 😀", "ISSO É URGENTE", "", "Um. Dois. Três. Quatro. Cinco. Seis. Sete."):
            with self.subTest(bad=bad):
                self.assertTrue(pe.universal(bad))

    def test_system_prompt_is_the_real_one_and_ignores_your_memory(self):
        base = pe.build_system()
        self.assertIn("Você é o Ultro", base)
        self.assertIn("O que você sabe fazer", base)
        self.assertNotIn("Ana Souza", base)
        self.assertIn("Ana Souza", pe.build_system("O usuário se chama Ana Souza."))


class RunTest(unittest.TestCase):
    def test_run_counts_passes_and_failures(self):
        case = pe.select("^identidade$")[0]
        backend = FakeBackend(["Sou o Ultro, o seu assistente.", "Sou o Ultro, moro em Fortaleza."])
        outcomes = pe.run([case], 2, backend, out=lambda *_: None)
        self.assertEqual(outcomes[0].passed, 1)
        self.assertEqual(outcomes[0].failures[0][0], ["inventa vida pessoal"])
        self.assertEqual(backend.calls[0][1], [{"role": "user", "content": "Quem é você?"}])

    def test_block_goes_with_the_speech_like_the_real_chat(self):
        case = pe.select("^hora-por-extenso$")[0]
        backend = FakeBackend(["Quatorze e trinta, senhor."])
        pe.run([case], 1, backend, out=lambda *_: None)
        content = backend.calls[0][1][0]["content"]
        self.assertTrue(content.startswith("que horas são?\n\n[Agora: 14:30"))

    def test_network_errors_are_not_passes_and_three_in_a_row_abort(self):
        cases = pe.select("^(identidade|nao-ve-agenda)$")
        backend = FakeBackend([LLMError("x")] * 3 + ["nunca chamado"] * 5)
        outcomes = pe.run(cases, 2, backend, out=lambda *_: None)
        self.assertEqual([o.passed for o in outcomes], [0, 0])
        self.assertEqual(len(backend.calls), 3)  # abortou na terceira
        self.assertEqual(pe.report(outcomes, out=lambda *_: None), 1)

    def test_report_exit_code(self):
        case = pe.select("^identidade$")[0]
        ok = pe.run([case], 1, FakeBackend(["Sou o Ultro."]), out=lambda *_: None)
        self.assertEqual(pe.report(ok, out=lambda *_: None), 0)


class CliTest(unittest.TestCase):
    def setUp(self):
        self.lines = []
        self.out = self.lines.append
        # nada aqui pode tocar a rede nem a chave
        patch = mock.patch.object(urllib.request, "urlopen", side_effect=AssertionError("rede usada em teste"))
        patch.start()
        self.addCleanup(patch.stop)

    def test_default_is_a_plan_and_calls_nothing(self):
        backend = FakeBackend([])
        self.assertEqual(pe.main([], backend=backend, out=self.out), 0)
        self.assertEqual(backend.calls, [])
        self.assertIn("Nada foi chamado", "\n".join(self.lines))
        self.assertIn("chamada(s)", "\n".join(self.lines))

    def test_selftest_flag(self):
        self.assertEqual(pe.main(["--selftest"], out=self.out), 0)
        self.assertIn("tudo certo", self.lines[-1])

    def test_call_ceiling_blocks_before_spending(self):
        backend = FakeBackend([])
        self.assertEqual(pe.main(["--executar", "--runs", "10"], backend=backend, out=self.out), 2)
        self.assertEqual(backend.calls, [])
        self.assertIn("teto", "\n".join(self.lines))

    def test_execute_with_fake_backend_and_case_filter(self):
        backend = FakeBackend(["Sou o Ultro, o seu assistente."])
        self.assertEqual(pe.main(["--executar", "--caso", "^identidade$"], backend=backend, out=self.out), 0)
        self.assertEqual(len(backend.calls), 1)

    def test_missing_key_stops_without_calling(self):
        with mock.patch.dict(os.environ, clear=False):
            os.environ.pop("OPENROUTER_API_KEY", None)
            with mock.patch("ultro.core.config.load_env"):
                self.assertEqual(pe.main(["--executar", "--caso", "^identidade$"], out=self.out), 2)
        self.assertIn("OPENROUTER_API_KEY ausente", "\n".join(self.lines))

    def test_no_case_selected(self):
        self.assertEqual(pe.main(["--caso", "nao-existe"], out=self.out), 2)


if __name__ == "__main__":
    unittest.main()
