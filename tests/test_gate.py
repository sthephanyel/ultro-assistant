"""Trava de confirmação por voz: sem rede, sem modelo e sem som."""

import unittest

from ultro.actions.gate import Gate


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class GateTest(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.gate = Gate(clock=self.clock, ttl=60)
        self.ran = []

    def action(self, name="x"):
        def run():
            self.ran.append(name)
            return "feito"
        return run

    def test_without_pending_the_speech_is_not_handled(self):
        self.assertIsNone(self.gate.answer("sim, pode ir"))

    def test_proposal_reads_back_the_exact_text(self):
        question = self.gate.propose("anotar a tarefa: comprar pão", self.action())
        self.assertIn("anotar a tarefa: comprar pão", question)
        self.assertIn("sim, pode ir", question)
        self.assertEqual(self.ran, [])  # nada executa antes do sim

    def test_yes_runs_once(self):
        self.gate.propose("x", self.action())
        self.assertEqual(self.gate.answer("Sim, pode ir."), "feito")
        self.assertIsNone(self.gate.answer("sim, pode ir"))  # não há mais nada pendente
        self.assertEqual(self.ran, ["x"])

    def test_confirmo_also_works(self):
        self.gate.propose("x", self.action())
        self.assertEqual(self.gate.answer("Confirmo"), "feito")

    def test_no_cancels(self):
        self.gate.propose("x", self.action())
        self.assertEqual(self.gate.answer("Não, cancela."), "Certo, cancelado.")
        self.assertEqual(self.ran, [])

    def test_no_wins_over_yes(self):
        self.gate.propose("x", self.action())
        self.gate.answer("sim, pode ir, não, cancela")
        self.assertEqual(self.ran, [])

    def test_live_is_true_only_while_pending_and_within_the_deadline(self):
        self.assertFalse(self.gate.live())
        self.gate.propose("x", self.action())
        self.assertTrue(self.gate.live())
        self.clock.now = 61
        self.assertFalse(self.gate.live())  # venceu: a barra volta a "ouvindo"
        self.assertTrue(self.gate.waiting)  # a pendência só é limpa na próxima fala

    def test_unclear_asks_again_once_then_cancels(self):
        self.gate.propose("x", self.action())
        self.assertIn("Não entendi", self.gate.answer("hum talvez"))
        self.assertTrue(self.gate.waiting)
        self.assertIn("cancelei", self.gate.answer("sei lá"))
        self.assertFalse(self.gate.waiting)
        self.assertEqual(self.ran, [])

    def test_unrelated_speech_never_leaks_to_the_llm_while_waiting(self):
        self.gate.propose("x", self.action())
        self.assertIsNotNone(self.gate.answer("como está o tempo hoje?"))

    def test_expires(self):
        self.gate.propose("x", self.action())
        self.clock.now = 61
        self.assertIn("expirou", self.gate.answer("sim, pode ir"))
        self.assertEqual(self.ran, [])

    def test_new_proposal_replaces_and_warns(self):
        self.gate.propose("primeira", self.action("a"))
        question = self.gate.propose("segunda", self.action("b"))
        self.assertIn("Descartei o pedido anterior", question)
        self.gate.answer("sim, pode ir")
        self.assertEqual(self.ran, ["b"])

    def test_failing_action_is_reported_not_raised(self):
        def boom():
            raise RuntimeError("disco cheio")
        self.gate.propose("x", boom)
        with self.assertLogs("ultro.gate", "ERROR"):
            self.assertIn("disco cheio", self.gate.answer("sim, pode ir"))


if __name__ == "__main__":
    unittest.main()
