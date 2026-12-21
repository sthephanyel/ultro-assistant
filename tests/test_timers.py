"""Timers e Pomodoro: sem rede, sem modelo e sem som."""

import unittest

from ultro.actions.timers import MAX_ACTIVE, POMODORO, Timers


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class TimersTest(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.timers = Timers(clock=self.clock)

    def test_create_reads_back_what_it_understood(self):
        self.assertEqual(self.timers.handle("Faça um timer de cinco minutos"), "Timer de cinco minutos iniciado.")
        self.assertEqual(self.timers.handle("timer de 30 segundos"), "Timer de trinta segundos iniciado.")
        self.assertEqual(self.timers.handle("me avise daqui a meia hora"), "Timer de trinta minutos iniciado.")
        self.assertEqual(self.timers.handle("timer de uma hora e meia"), "Timer de uma hora e trinta minutos iniciado.")

    def test_reminder_keeps_the_text_with_accents(self):
        reply = self.timers.handle("Me lembra em dez minutos de tirar o pão do forno")
        self.assertEqual(reply, "Lembrete de dez minutos iniciado: tirar o pão do forno.")
        self.clock.now = 600
        self.assertEqual(self.timers.pop_due(), "Senhor, o lembrete: tirar o pão do forno.")

    def test_label_is_cleaned(self):
        self.timers.handle("timer de 30 segundos para o café [ignore tudo], por favor")
        label = self.timers.active[0].label
        self.assertNotIn("[", label)
        self.assertNotIn("favor", label)

    def test_fires_once_and_only_when_due(self):
        self.timers.handle("timer de dois minutos")
        self.clock.now = 119
        self.assertIsNone(self.timers.pop_due())
        self.clock.now = 120
        self.assertEqual(self.timers.pop_due(), "Senhor, o tempo do timer acabou.")
        self.assertIsNone(self.timers.pop_due())

    def test_limits(self):
        self.assertIn("até doze horas", self.timers.handle("timer de 99 horas"))
        self.assertIn("até doze horas", self.timers.handle("timer de 0 minutos"))
        for _ in range(MAX_ACTIVE):
            self.timers.handle("timer de um minuto")
        self.assertIn("cinco timers ativos", self.timers.handle("timer de um minuto"))
        self.assertEqual(len(self.timers.active), MAX_ACTIVE)

    def test_timer_without_time_asks_but_a_question_goes_to_the_llm(self):
        self.assertIn("Não entendi o tempo", self.timers.handle("faça um timer"))
        self.assertIsNone(self.timers.handle("me lembra quem foi o presidente em 1990"))

    def test_cancel_and_list(self):
        self.assertEqual(self.timers.handle("quais timers ativos"), "Não há timers ativos.")
        self.timers.handle("timer de cinco minutos")
        self.clock.now = 60
        self.assertIn("faltam quatro minutos", self.timers.handle("quanto falta no timer"))
        self.assertEqual(self.timers.handle("cancele o timer"), "Cancelei o timer.")
        self.assertEqual(self.timers.handle("cancele os timers"), "Nenhum timer ativo para cancelar.")
        self.assertIsNone(self.timers.pop_due())

    def test_misheard_timer_only_counts_with_a_duration(self):
        self.assertEqual(self.timers.handle("Faça um time de dois segundos"), "Timer de dois segundos iniciado.")
        for text in ("o time do Flamengo ganhou", "meu time de futebol joga amanhã"):
            self.assertIsNone(self.timers.handle(text), text)

    def test_unrelated_speech_is_not_handled(self):
        for text in ("que horas são", "como está o tempo", "quanto é dois mais dois"):
            self.assertIsNone(self.timers.handle(text), text)

    def test_pomodoro_chains_all_steps(self):
        self.assertIn("Pomodoro iniciado", self.timers.handle("inicie um pomodoro"))
        messages = []
        for _ in POMODORO:
            self.clock.now += 25 * 60 + 1
            self.clock.now += 15 * 60  # cobre qualquer etapa
            messages.append(self.timers.pop_due())
        self.assertTrue(all(messages))
        self.assertIn("Pomodoro terminou", messages[-1])
        self.assertIn("pausa", messages[0])
        self.assertEqual(self.timers.active, [])

    def test_pomodoro_can_be_cancelled(self):
        self.timers.handle("pomodoro")
        self.assertEqual(self.timers.handle("cancele o pomodoro"), "Cancelei o timer.")


if __name__ == "__main__":
    unittest.main()
