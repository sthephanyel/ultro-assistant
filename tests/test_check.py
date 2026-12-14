"""Testes do --check e do .env: sem rede, sem modelo e sem som."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ultro import check, config

DEVICES = [{"max_input_channels": 1, "max_output_channels": 2}]


def run_check(env, devices=DEVICES, **kwargs):
    lines = []
    code = check.run(env=env, sherpa_version="1.13.8", query_devices=lambda: devices,
                     print_=lines.append, **kwargs)
    return code, "\n".join(lines)


class CheckTest(unittest.TestCase):
    def test_without_key_blocks(self):
        code, report = run_check({})
        self.assertEqual(code, 1)
        self.assertIn("OPENROUTER_API_KEY", report)

    def test_key_value_is_never_printed(self):
        _, report = run_check({"OPENROUTER_API_KEY": "segredo-123"})
        self.assertNotIn("segredo-123", report)

    def test_without_ai_does_not_require_key(self):
        _, report = run_check({}, use_ai=False)
        self.assertNotIn("OPENROUTER", report)

    def test_no_microphone_blocks(self):
        code, report = run_check({"OPENROUTER_API_KEY": "x"}, devices=[{"max_input_channels": 0, "max_output_channels": 2}])
        self.assertEqual(code, 1)
        self.assertIn("nenhum dispositivo", report)

    def test_sherpa_2x_warns_about_voice(self):
        self.assertEqual(check.check_sherpa("2.0.1", True)[0], check.WARN)
        self.assertEqual(check.check_sherpa("1.13.8", True)[0], check.OK)

    def test_open_permissions_on_env_warn(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text("A=1\n")
            path.chmod(0o644)
            self.assertTrue(any(s == check.WARN for s, _, _ in check.check_env_file(path)))
            path.chmod(0o600)
            self.assertFalse(any(s == check.WARN for s, _, _ in check.check_env_file(path)))


class CheckMemoryTest(unittest.TestCase):
    def status(self, text=None):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "memory.md"
            if text is not None:
                path.write_text(text, encoding="utf-8")
            return check.check_memory(path)[0]

    def test_missing_or_empty_is_ok(self):
        self.assertEqual(self.status(), check.OK)
        self.assertEqual(self.status("<!-- só comentário -->"), check.OK)

    def test_small_is_ok_and_large_warns(self):
        self.assertEqual(self.status("- gosto de café"), check.OK)
        self.assertEqual(self.status("x" * 3000), check.WARN)


class LoadEnvTest(unittest.TestCase):
    def test_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text(
                "# comentário\nA_NOVA=1\nexport B_ASPAS=\"dois\"\nC_VAZIA=\nD_JA_EXISTE=do-arquivo\nlinha invalida\n"
            )
            with mock.patch.dict(os.environ, {"D_JA_EXISTE": "do-terminal"}, clear=True):
                config.load_env(path)
                self.assertEqual(os.environ["A_NOVA"], "1")
                self.assertEqual(os.environ["B_ASPAS"], "dois")
                self.assertNotIn("C_VAZIA", os.environ)
                self.assertEqual(os.environ["D_JA_EXISTE"], "do-terminal")

    def test_missing_file_is_ok(self):
        config.load_env(Path("/nao/existe/.env"))


if __name__ == "__main__":
    unittest.main()
