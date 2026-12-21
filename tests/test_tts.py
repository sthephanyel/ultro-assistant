"""Testes da voz: sem modelo e sem som."""

import unittest

import numpy as np

from ultro.voice.tts import SentenceSplitter, Voice, clean_for_speech


def split_all(*pieces: str) -> list[str]:
    splitter = SentenceSplitter()
    out = [s for p in pieces for s in splitter.feed(p)]
    return out + splitter.flush()


class SplitterTest(unittest.TestCase):
    def test_splits_sentences_across_pieces(self):
        self.assertEqual(
            split_all("Claro, senhor. Vou ver", " isso agora. Um instante."),
            ["Claro, senhor.", "Vou ver isso agora.", "Um instante."],
        )

    def test_short_sentence_is_joined_to_the_next(self):
        self.assertEqual(split_all("Sim. Posso ajudar com isso."), ["Sim. Posso ajudar com isso."])

    def test_decimal_number_does_not_split(self):
        self.assertEqual(split_all("A versão três.cinco está pronta."), ["A versão três.cinco está pronta."])

    def test_flush_returns_the_rest(self):
        self.assertEqual(split_all("Sem ponto final"), ["Sem ponto final"])


class CleanTest(unittest.TestCase):
    def test_removes_markdown(self):
        self.assertEqual(clean_for_speech("**Olá**, `senhor`"), "Olá, senhor")

    def test_all_caps_sentence_becomes_normal(self):
        self.assertEqual(clean_for_speech("CLARO, SENHOR."), "Claro, senhor.")

    def test_acronym_inside_normal_sentence_stays(self):
        self.assertEqual(clean_for_speech("Falei com a ONU ontem."), "Falei com a ONU ontem.")


class VoiceTest(unittest.TestCase):
    def make(self, fail_synth=False):
        spoken, played = [], []

        def synth(text):
            if fail_synth:
                raise RuntimeError("boom")
            spoken.append(text)
            return np.ones(10, dtype=np.float32), 22050

        return Voice(synth, lambda samples, rate: played.append(rate)), spoken, played

    def test_speaks_each_sentence_in_order(self):
        voice, spoken, played = self.make()
        voice.say(["Primeira frase aqui. ", "Segunda frase aqui."])
        self.assertEqual(spoken, ["Primeira frase aqui.", "Segunda frase aqui."])
        self.assertEqual(played, [22050, 22050])

    def test_voice_failure_does_not_raise(self):
        voice, _, played = self.make(fail_synth=True)
        voice.say(["Uma frase completa."])
        self.assertEqual(played, [])

    def test_source_failure_still_speaks_what_arrived_and_raises(self):
        voice, spoken, _ = self.make()

        def pieces():
            yield "Frase que chegou inteira. "
            raise ValueError("fonte caiu")

        with self.assertRaises(ValueError):
            voice.say(pieces())
        self.assertEqual(spoken, ["Frase que chegou inteira."])


if __name__ == "__main__":
    unittest.main()
