import random
import re
import unittest

from ultro.chat import greetings


class GreetingsTest(unittest.TestCase):
    def test_original_greeting_is_kept(self):
        self.assertIn("Às ordens, senhor. Pode falar.", greetings.GREETINGS)

    def test_enough_distinct_phrases_written_for_the_voice(self):
        phrases = greetings.GREETINGS
        self.assertGreaterEqual(len(phrases), 5)
        self.assertEqual(len(phrases), len(set(phrases)))
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                self.assertFalse(re.search(r"[\d*#`\[\]_]", phrase), "a voz erra dígitos e lê símbolos")
                self.assertLessEqual(phrase.count("?"), 1)
                self.assertTrue(phrase.endswith((".", "?")))
                self.assertLess(len(phrase), 80)

    def test_pick_comes_from_the_list_and_varies(self):
        seen = {greetings.pick(random.Random(seed)) for seed in range(60)}
        self.assertTrue(seen <= set(greetings.GREETINGS))
        self.assertGreater(len(seen), 3)

    def test_pick_is_reproducible_with_a_seeded_rng(self):
        self.assertEqual(greetings.pick(random.Random(7)), greetings.pick(random.Random(7)))


if __name__ == "__main__":
    unittest.main()
