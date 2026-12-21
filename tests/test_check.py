"""Testes do --check e do .env: sem rede, sem modelo e sem som."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ultro.core import check, config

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


class NewToolsCheckTest(unittest.TestCase):
    def test_search_key_is_reported_but_never_printed(self):
        self.assertEqual(check.check_search({})[0], check.WARN)
        status, _, detail = check.check_search({"TAVILY_API_KEY": "tvly-segredo"})
        self.assertEqual(status, check.OK)
        self.assertNotIn("tvly-segredo", detail)

    def test_files_dir(self):
        self.assertEqual(check.check_files_dir({})[0], check.WARN)
        self.assertEqual(check.check_files_dir({"ULTRO_FILES_DIR": "/nao/existe/xyz"})[0], check.WARN)
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "a.md").write_text("x")
            (Path(tmp) / ".env").write_text("SEGREDO=1")
            status, _, detail = check.check_files_dir({"ULTRO_FILES_DIR": tmp})
        self.assertEqual(status, check.OK)
        self.assertIn("1 arquivo", detail)

    def test_shell(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "comandos.txt"
            self.assertIn("nenhum", check.check_shell(path)[2])
            path.write_text("testes = python3 -m unittest\n")
            self.assertIn("1 comando", check.check_shell(path)[2])

    def test_voice_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile, model = Path(tmp) / "voiceid.json", Path(tmp) / "modelo.onnx"
            self.assertEqual(check.check_voice_id(profile, model)[0], check.OK)
            self.assertIn("opcional", check.check_voice_id(profile, model)[2])
            profile.write_text('{"embedding": [0.1, 0.2], "threshold": 0.45}')
            status, _, detail = check.check_voice_id(profile, model)
            self.assertEqual(status, check.MISSING, "cadastro sem modelo recusaria toda confirmação")
            self.assertIn("forget", detail)
            model.write_bytes(b"x")
            status, _, detail = check.check_voice_id(profile, model)
            self.assertEqual(status, check.OK)
            self.assertIn("0.45", detail)
            self.assertNotIn("0.1", detail.replace("0.45", ""), "o embedding nunca é impresso")

    def test_report_lists_the_new_checks_without_the_key(self):
        _, out = run_check({"OPENROUTER_API_KEY": "k", "TAVILY_API_KEY": "tvly-segredo"}, use_voice=False)
        for name in ("busca na internet", "pasta de arquivos", "comandos por voz", "Voice ID"):
            self.assertIn(name, out)
        self.assertNotIn("tvly-segredo", out)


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
