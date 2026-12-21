"""redact(): segredos e dados pessoais saem do texto antes de ir ao modelo. Valores falsos, montados em pedaços."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ultro import tools
from ultro.core.redact import SECRET, redact

OR_KEY = "sk-or-v1-" + "a1b2c3d4" * 5
TAVILY = "tvly-" + "x9y8z7w6" * 3
GITHUB = "ghp_" + "Q" * 36
AWS = "AKIA" + "ABCDEFGH12345678"
JWT = "eyJ" + "hbGciOiJIUzI1" + ".eyJ" + "zdWIiOiIxMjM0" + ".SflKxwRJSMeKKF2QT4"
TELEGRAM = "123456789:" + "AAH" + "x" * 32


class RedactTest(unittest.TestCase):
    def test_known_keys(self):
        for secret in (OR_KEY, TAVILY, GITHUB, AWS, JWT, TELEGRAM, "Bearer " + "abcdef0123456789" * 2):
            with self.subTest(secret=secret[:6]):
                out = redact(f"antes {secret} depois")
                self.assertNotIn(secret, out)
                self.assertEqual(out.count(SECRET), 1)
                self.assertTrue(out.startswith("antes ") and out.endswith(" depois"))

    def test_private_key_block_even_when_cut(self):
        pem = "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkq\nabc\n-----END PRIVATE KEY-----"  # gitleaks:allow
        self.assertEqual(redact(f"x {pem} y"), f"x {SECRET} y")
        self.assertNotIn("MIIE", redact("-----BEGIN RSA PRIVATE KEY-----\nMIIEvQIBADANBgkq"))

    def test_labelled_values(self):
        cases = {
            "senha: hunter2abc": "senha: " + SECRET,
            "password=Abc12345": "password=" + SECRET,
            'API_KEY = "meuvalor123"': 'API_KEY = "' + SECRET + '"',
            "token:abcdef": "token:" + SECRET,
            "minha senha é banana123": "minha senha é " + SECRET,
            "o pin é 4821": "o pin é " + SECRET,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(redact(text), expected)

    def test_common_phrases_are_not_touched(self):
        for text in ("a chave é importante para o projeto", "o token é um conceito de segurança", "a senha precisa ser forte",
                     "pin de localização", "o segredo do negócio é o suporte", "chave inglesa"):
            with self.subTest(text=text):
                self.assertEqual(redact(text), text)

    def test_card_numbers_use_luhn(self):
        self.assertEqual(redact("cartão 4111 1111 1111 1111 vence"), "cartão (cartão removido) vence")
        self.assertEqual(redact("4111-1111-1111-1111"), "(cartão removido)")
        self.assertEqual(redact("pedido 4111111111111112"), "pedido 4111111111111112")  # falha no Luhn
        self.assertEqual(redact("protocolo 20261219"), "protocolo 20261219")  # curto demais

    def test_cpf_needs_valid_check_digits(self):
        self.assertEqual(redact("CPF 529.982.247-25 ok"), "CPF (CPF removido) ok")
        self.assertEqual(redact("52998224725"), "(CPF removido)")
        self.assertEqual(redact("CPF 529.982.247-26"), "CPF 529.982.247-26")  # dígito errado
        self.assertEqual(redact("111.111.111-11"), "111.111.111-11")  # repetidos não são CPF

    def test_cnpj_and_cep_are_kept(self):
        for text in ("CNPJ 11.222.333/0001-81", "CNPJ 11222333000181", "CEP 01001-000", "telefone 85 98765-4321"):
            with self.subTest(text=text):
                self.assertEqual(redact(text), text)

    def test_exact_environment_values_are_removed(self):
        env = {"MINHA_API_KEY": "valor-secreto-123456", "DB_PASSWORD": "outraSenha987", "EDITOR": "valor-secreto-123456x",  # gitleaks:allow
               "CURTO_TOKEN": "abc", "HOME_DIR": "/home/usuario-qualquer"}
        with mock.patch.dict(os.environ, env):
            out = redact("a chave valor-secreto-123456 e a outraSenha987 e abc e /home/usuario-qualquer")
        self.assertNotIn("valor-secreto-123456", out)
        self.assertNotIn("outraSenha987", out)
        self.assertIn(" abc ", out, "valor com menos de 8 caracteres não é segredo identificável")
        self.assertIn("/home/usuario-qualquer", out, "variável sem KEY/TOKEN/... no nome não conta")

    def test_longer_value_wins_over_the_value_it_contains(self):
        with mock.patch.dict(os.environ, {"A_KEY": "segredo-comprido-e-unico", "B_TOKEN": "segredo-comprido"}):
            self.assertEqual(redact("x segredo-comprido-e-unico y"), f"x {SECRET} y")

    def test_idempotent_and_safe_on_empty(self):
        text = f"senha: abc123 {OR_KEY} CPF 529.982.247-25 senha é xyz789"
        once = redact(text)
        self.assertEqual(redact(once), once)
        self.assertEqual(redact(""), "")
        self.assertIsNone(redact(None))

    def test_the_secret_is_never_logged(self):
        with self.assertLogs("ultro.redact", "INFO") as logs:
            redact(f"chave {OR_KEY}")
        self.assertNotIn(OR_KEY, "\n".join(logs.output))
        self.assertIn("1 trecho", "\n".join(logs.output))


class ContextForTest(unittest.TestCase):
    def test_file_content_is_redacted_before_reaching_the_model(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"ULTRO_FILES_DIR": tmp}):
            (Path(tmp) / "notas.md").write_text(f"reunião às dez\nchave da api: {OR_KEY}\nCPF 529.982.247-25", encoding="utf-8")
            block = tools.context_for("leia o arquivo notas")
        self.assertIn("reunião às dez", block)
        self.assertNotIn(OR_KEY, block)
        self.assertNotIn("529.982.247-25", block)
        self.assertIn(SECRET, block)

    def test_calc_and_brasil_are_not_redacted(self):
        self.assertIn("redact", tools.__dict__)
        self.assertNotIn("calc", tools.REDACTED)
        self.assertNotIn("brasil", tools.REDACTED)
        # um resultado que por acaso seria um CPF válido continua inteiro na calculadora
        block = tools.context_for("quanto é 52998224724 mais 1")
        self.assertIn("52998224725", block)


if __name__ == "__main__":
    unittest.main()
