"""Palavra de ativação: frases de verdade como o reconhecedor as entrega, relógio falso."""

import unittest

from ultro.voice.wake import DEFAULT_ALIASES, FOLLOW_UP, WakeWord


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class WakeWordTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.wake = WakeWord(clock=self.clock)

    def test_the_name_is_removed_and_the_request_goes_on(self):
        # saídas reais do reconhecedor para "Ultro, ..." (voz sintética): "Outro ...", "Otro ...", "E outro ..."
        for heard, request in (("Outro que horas são", "que horas são"), ("Otro anote a tarefa comprar pão", "anote a tarefa comprar pão"),
                               ("E outro faça um time de cinco minutos", "faça um time de cinco minutos"),
                               ("Ultro, pesquise na internet o dólar", "pesquise na internet o dólar"),
                               ("Ultron: que dia é hoje?", "que dia é hoje?"), ("Foi outro tudo bem", "tudo bem"),
                               ("ULTRO que horas são", "que horas são")):
            with self.subTest(heard=heard):
                self.assertEqual(self.wake.accept(heard), request)

    def test_without_the_name_the_phrase_is_dropped(self):
        for heard in ("que horas são", "o outro lado da rua estava fechado", "tenho que ligar para o cliente", "o filme ultra moderno é bom",
                      "ele disse outra coisa e saiu", "vamos tentar outro caminho", "outras pessoas chegaram", "ultrapassar o limite"):
            with self.subTest(heard=heard):
                self.assertIsNone(self.wake.accept(heard))

    def test_known_limit_a_sentence_that_starts_with_outro_wakes_the_assistant(self):
        """Inevitável com este nome (o reconhecedor escreve 'Ultro' como 'Outro'); está documentado em docs/ferramentas.md."""
        self.assertEqual(self.wake.accept("outro dia eu fui ao mercado"), "dia eu fui ao mercado")

    def test_only_the_name_means_called_without_a_request(self):
        self.assertEqual(self.wake.accept("Ultro"), "")
        self.assertEqual(self.wake.accept("Ultro,"), "")
        self.assertEqual(self.wake.accept("Ei Ultro!"), "")

    def test_pending_confirmation_needs_no_name(self):
        self.assertIsNone(self.wake.accept("sim, eu confirmo, pode ir"))
        self.assertEqual(self.wake.accept("sim, eu confirmo, pode ir", pending=True), "sim, eu confirmo, pode ir")
        self.assertEqual(self.wake.accept("Ultro, não, cancela", pending=True), "não, cancela")

    def test_follow_up_window_after_a_reply(self):
        self.assertIsNone(self.wake.accept("e o clima?"))
        self.wake.reply_finished()
        self.clock.now += FOLLOW_UP - 1
        self.assertEqual(self.wake.accept("e o clima?"), "e o clima?")
        self.clock.now += 2
        self.assertIsNone(self.wake.accept("e o clima?"), "passou da janela: precisa chamar de novo")

    def test_environment(self):
        self.assertIsNone(WakeWord.from_env({}))
        self.assertIsNone(WakeWord.from_env({"ULTRO_WAKE_WORD": "   "}))
        self.assertEqual(WakeWord.from_env({"ULTRO_WAKE_WORD": "Ultro"}).aliases, tuple(sorted(DEFAULT_ALIASES, key=lambda a: (-len(a), a))))
        custom = WakeWord.from_env({"ULTRO_WAKE_WORD": "Jarbas, jarvis"})
        self.assertEqual(custom.accept("Jarbas, que horas são?"), "que horas são?")
        self.assertIsNone(custom.accept("Ultro, que horas são?"), "lista própria substitui os apelidos padrão")

    def test_empty_list_is_refused(self):
        with self.assertRaises(ValueError):
            WakeWord(["", "  "])

    def test_accents_and_case_do_not_matter(self):
        self.assertEqual(WakeWord(["Jarbás"]).accept("JARBAS, que horas são"), "que horas são")


if __name__ == "__main__":
    unittest.main()
