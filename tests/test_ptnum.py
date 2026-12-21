"""Números por extenso: sem rede, sem modelo e sem som."""

import unittest

from ultro.core.ptnum import plain, spell, spell_duration, words_to_digits


class WordsToDigitsTest(unittest.TestCase):
    def test_numbers(self):
        cases = {
            "vinte e cinco vezes quatro": "25 vezes 4",
            "dois mil e vinte e seis": "2026",
            "cento e vinte e três mais um": "123 mais 1",
            "mil e quinhentos": "1500",
            "um milhão e duzentos mil": "1200000",
            "timer de cinco minutos": "timer de 5 minutos",
            "treze": "13",
            "cem": "100",
        }
        for spoken, expected in cases.items():
            self.assertEqual(words_to_digits(spoken), expected, spoken)

    def test_digit_by_digit_stays_separate(self):
        self.assertEqual(words_to_digits("seis zero zero"), "6 0 0")

    def test_por_cento_is_not_a_hundred(self):
        self.assertEqual(words_to_digits("quinze por cento de trezentos"), "15 por cento de 300")

    def test_text_without_numbers_only_loses_accents(self):
        self.assertEqual(words_to_digits("Olá, tudo bem?"), "ola, tudo bem?")


class SpellTest(unittest.TestCase):
    def test_spell(self):
        cases = {0: "zero", 3: "três", 21: "vinte e um", 100: "cem", 101: "cento e um", 125: "cento e vinte e cinco",
                 1000: "mil", 1500: "mil e quinhentos", 2026: "dois mil e vinte e seis", 12000: "doze mil"}
        for number, expected in cases.items():
            self.assertEqual(spell(number), expected, number)

    def test_roundtrip(self):
        for number in (7, 19, 20, 99, 100, 250, 999, 1001, 4321, 99999):
            self.assertEqual(words_to_digits(spell(number)), str(number), number)

    def test_duration(self):
        self.assertEqual(spell_duration(90), "um minuto e trinta segundos")
        self.assertEqual(spell_duration(3600), "uma hora")
        self.assertEqual(spell_duration(25 * 60), "vinte e cinco minutos")
        self.assertEqual(spell_duration(5400), "uma hora e trinta minutos")

    def test_plain_keeps_length(self):
        text = "São Paulo, ação!"
        self.assertEqual(len(plain(text)), len(text))
        self.assertEqual(plain(text), "sao paulo, acao!")


if __name__ == "__main__":
    unittest.main()
