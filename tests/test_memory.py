"""Testes da memória manual: sem rede, sem modelo e sem som."""

import tempfile
import unittest
from pathlib import Path

from ultro.chat import memory
from ultro.chat.llm import load_system, PERSONA_FILE


class MemoryTest(unittest.TestCase):
    def write(self, text: str) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "memory.md"
        path.write_text(text, encoding="utf-8")
        return path

    def test_missing_file_gives_no_block(self):
        self.assertEqual(memory.memory_block(Path("/nao/existe/memory.md")), "")

    def test_only_comments_gives_no_block(self):
        self.assertEqual(memory.memory_block(self.write("<!-- só instruções\nem várias linhas -->\n")), "")

    def test_block_has_header_and_facts_without_comments(self):
        block = memory.memory_block(self.write("<!-- ignore -->\n## Identidade\n- Meu nome é Ana.\n"))
        self.assertTrue(block.startswith("# Memória"))
        self.assertIn("- Meu nome é Ana.", block)
        self.assertNotIn("ignore", block)

    def test_header_says_the_notes_describe_the_user_not_the_assistant(self):
        block = memory.memory_block(self.write("- Meu nome é Ana."))
        self.assertIn("descrevem o USUÁRIO, não você", block)
        self.assertIn("Você é o Ultro", block)

    def test_nothing_is_truncated_even_above_the_limit(self):
        fact = "- " + "x" * (memory.MAX_CHARS + 500)
        self.assertIn(fact, memory.memory_block(self.write(fact)))


class SystemPromptTest(unittest.TestCase):
    def test_persona_states_the_assistant_has_no_personal_data(self):
        persona = PERSONA_FILE.read_text(encoding="utf-8")
        self.assertIn("Seu nome é Ultro", persona)
        self.assertIn("são do usuário, nunca seus", persona)

    def test_without_memory_the_prompt_is_persona_and_abilities(self):
        system = load_system(memory_file=Path("/nao/existe/memory.md"))
        persona = PERSONA_FILE.read_text(encoding="utf-8").strip()
        self.assertTrue(system.startswith(persona))
        self.assertIn("O que você sabe fazer", system)
        self.assertNotIn("# Memória", system)

    def test_memory_comes_after_the_persona(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "memory.md"
            path.write_text("- Gosto de café.", encoding="utf-8")
            system = load_system(memory_file=path)
        self.assertLess(system.index("Você é o Ultro"), system.index("# Memória"))
        self.assertTrue(system.endswith("- Gosto de café."))


if __name__ == "__main__":
    unittest.main()
