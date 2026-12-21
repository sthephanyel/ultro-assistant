"""Interrupção por voz (só fone): decisão, cancelamento da fala e o que o histórico guarda."""

import threading
import time
import unittest

import numpy as np

from ultro.voice.tts import Voice, play_with_levels
from ultro.voice.bargein import BargeIn, ENV
from ultro.chat.llm import Chat


class FromEnvTest(unittest.TestCase):
    def test_off_by_default_and_for_explicit_off(self):
        for value in (None, "", "off", "nao", "0"):
            with self.subTest(value=value):
                self.assertFalse(BargeIn.from_env({ENV: value} if value is not None else {}).enabled)

    def test_fone_turns_it_on(self):
        self.assertTrue(BargeIn.from_env({ENV: "fone"}).enabled)
        self.assertTrue(BargeIn.from_env({ENV: " Fone "}).enabled)

    def test_a_typo_never_turns_it_on_silently(self):
        for value in ("fones", "on", "sim", "alto-falante"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                BargeIn.from_env({ENV: value})


class HeardTest(unittest.TestCase):
    on = BargeIn(True)

    def test_disabled_never_interrupts(self):
        self.assertFalse(BargeIn(False).heard("pare agora mesmo por favor", []))

    def test_stop_words_work_alone_but_ordinary_short_words_do_not(self):
        for text in ("pare", "Espera um pouco", "calma", "Ultro"):
            with self.subTest(text=text):
                self.assertTrue(self.on.heard(text, []))
        for text in ("sim", "hum", "tá", "o tempo", ""):
            with self.subTest(text=text):
                self.assertFalse(self.on.heard(text, []))

    def test_three_real_words_interrupt(self):
        self.assertTrue(self.on.heard("me diga outra coisa", ["o tempo hoje está bom"]))

    def test_leakage_of_its_own_words_does_not_interrupt(self):
        said = ["O tempo hoje está bom em Fortaleza, senhor."]
        self.assertFalse(self.on.heard("tempo hoje está bom em Fortaleza", said))
        self.assertFalse(self.on.heard("o tempo hoje está bom", said))

    def test_mostly_new_words_interrupt_even_with_a_few_repeated(self):
        said = ["O tempo hoje está bom em Fortaleza."]
        self.assertTrue(self.on.heard("não quero saber do tempo quero outra coisa agora", said))


class VoiceStopTest(unittest.TestCase):
    def make(self, play):
        spoken = []

        def synth(text):
            spoken.append(text)
            return np.ones(10, dtype=np.float32), 22050

        return Voice(synth, play, stop=lambda: None), spoken

    def test_stop_cuts_the_current_sentence_and_the_rest(self):
        started, release, played = threading.Event(), threading.Event(), []
        voice = None

        def play(samples, rate):
            played.append(rate)
            started.set()
            release.wait(2)  # "tocando" até o stop

        voice, spoken = self.make(play)
        consumed, go = [], threading.Event()

        def pieces():
            for text in ("Primeira frase longa aqui. ", "Segunda frase longa aqui. ", "Terceira frase longa aqui. "):
                consumed.append(text)
                yield text
                go.wait(2)  # a LLM "demora" entre os pedaços: dá tempo de o usuário interromper

        worker = threading.Thread(target=lambda: voice.say(pieces()))
        worker.start()
        self.assertTrue(started.wait(2))
        self.assertTrue(voice.speaking.is_set())
        voice.stop()
        release.set()
        go.set()
        worker.join(3)
        self.assertFalse(worker.is_alive(), "say() tem de terminar logo após o stop")
        self.assertEqual(len(played), 1, "nada depois da frase cortada")
        self.assertLess(len(consumed), 3, "para de consumir a resposta da LLM")
        self.assertFalse(voice.speaking.is_set())

    def test_next_say_after_a_stop_speaks_normally(self):
        voice, spoken = self.make(lambda samples, rate: None)
        voice.stop()
        voice.say(["Outra frase completa."])
        self.assertEqual(spoken, ["Outra frase completa."])

    def test_recent_said_feeds_the_echo_guard(self):
        voice, _ = self.make(lambda samples, rate: None)
        voice.say(["O tempo hoje está bom."])
        self.assertEqual(voice.recent_said(), ["O tempo hoje está bom."])
        self.assertEqual(voice.recent_said(seconds=0.0), [])


class PlayWithLevelsCancelTest(unittest.TestCase):
    def test_cancelled_playback_stops_emitting_levels_at_once(self):
        levels, state = [], {"cut": False}

        def on_level(value):
            levels.append(value)
            if len(levels) == 3:
                state["cut"] = True

        play_with_levels(np.full(16000, 0.2, dtype=np.float32), 16000, lambda: None, lambda: None, on_level,
                         clock=lambda: 0.0, sleep=lambda s: None, cancelled=lambda: state["cut"])
        self.assertEqual(len(levels), 4)  # 3 antes do corte + o zero final
        self.assertEqual(levels[-1], 0.0)


class FakeBackend:
    def __init__(self, pieces):
        self.pieces, self.closed = pieces, False

    def stream(self, system, messages):
        try:
            yield from self.pieces
        finally:
            self.closed = True


class ChatInterruptedTest(unittest.TestCase):
    def test_closing_midway_keeps_what_arrived_and_closes_the_llm_stream(self):
        backend = FakeBackend(["Era uma vez ", "um reino distante ", "e muito grande."])
        chat = Chat(backend, "sistema")
        reply = chat.reply("conte uma história")
        next(reply), next(reply)
        reply.close()  # o usuário interrompeu
        self.assertEqual(chat.history[-2:], [{"role": "user", "content": "conte uma história"},
                                             {"role": "assistant", "content": "Era uma vez um reino distante"}])
        self.assertTrue(backend.closed)

    def test_closing_before_any_text_drops_the_turn(self):
        chat = Chat(FakeBackend(["x"]), "sistema")
        reply = chat.reply("oi")
        reply.close()
        self.assertEqual(chat.history, [])

    def test_the_next_turn_keeps_alternation_after_an_interruption(self):
        backend = FakeBackend(["Primeira parte ", "segunda parte."])
        chat = Chat(backend, "sistema")
        reply = chat.reply("fale")
        next(reply)
        reply.close()
        backend2 = FakeBackend(["ok"])
        chat.backend = backend2
        "".join(chat.reply("continue"))
        self.assertEqual([m["role"] for m in chat.history], ["user", "assistant", "user", "assistant"])


if __name__ == "__main__":
    unittest.main()
