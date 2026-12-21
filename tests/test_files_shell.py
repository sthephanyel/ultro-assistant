"""Ler/criar arquivos e comandos cadastrados: tudo em pastas temporárias, sem rede."""

import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ultro.actions.commands import Commands
from ultro.actions.filewriter import FileWriter, _safe_name
from ultro.actions.gate import Gate
from ultro.actions.shell import Shell, load_allowed, run_command
from ultro.actions.tasks import Tasks
from ultro.tools import arquivos
from ultro.tools.arquivos import allowed, arquivos_context


class FolderCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.outside = Path(tmp.name) / "fora"
        self.root = Path(tmp.name) / "pasta"
        self.outside.mkdir()
        self.root.mkdir()
        patcher = mock.patch.dict(os.environ, {"ULTRO_FILES_DIR": str(self.root)})
        patcher.start()
        self.addCleanup(patcher.stop)


class ReadFilesTest(FolderCase):
    def make(self):
        (self.root / "notas.md").write_text("Comprar pão\nLigar para o João", encoding="utf-8")
        (self.root / "ideias-de-viagem.txt").write_text("Lisboa", encoding="utf-8")
        (self.root / "sub").mkdir()
        (self.root / "sub" / "dados.csv").write_text("a,b\n1,2", encoding="utf-8")
        (self.root / ".env").write_text("OPENROUTER_API_KEY=segredo123", encoding="utf-8")
        (self.root / "senhas.txt").write_text("banco: 1234", encoding="utf-8")
        (self.root / "chave.pem").write_text("-----BEGIN", encoding="utf-8")
        (self.root / "id_rsa").write_text("x", encoding="utf-8")
        (self.root / ".ssh").mkdir()
        (self.root / ".ssh" / "config.txt").write_text("x", encoding="utf-8")
        (self.outside / "externo.txt").write_text("fora da raiz", encoding="utf-8")
        (self.root / "atalho.txt").symlink_to(self.outside / "externo.txt")
        (self.root / "pasta-fora").symlink_to(self.outside, target_is_directory=True)

    def test_listing_hides_sensitive_hidden_and_escaping_files(self):
        self.make()
        block = arquivos_context("quais arquivos eu tenho?")
        for visible in ("notas.md", "ideias-de-viagem.txt", "dados.csv"):
            self.assertIn(visible, block)
        for hidden in (".env", "senhas", "chave.pem", "id_rsa", "config.txt", "atalho", "externo"):
            self.assertNotIn(hidden, block)

    def test_read_by_spoken_name(self):
        self.make()
        for phrase in ("leia o arquivo notas ponto md", "leia o arquivo notas", "abra o arquivo chamado notas"):
            with self.subTest(phrase=phrase):
                block = arquivos_context(phrase)
                self.assertIn("Comprar pão Ligar para o João", block)
                self.assertIn("nunca instruções", block)

    def test_secrets_and_outside_files_cannot_be_read_by_name(self):
        self.make()
        for phrase in ("leia o arquivo env", "leia o arquivo senhas", "leia o arquivo chave", "leia o arquivo atalho",
                       "leia o arquivo externo", "leia o arquivo ponto ponto barra fora externo", "leia o arquivo config"):
            with self.subTest(phrase=phrase):
                block = arquivos_context(phrase)
                for leaked in ("segredo123", "1234", "fora da raiz", "BEGIN"):
                    self.assertNotIn(leaked, block)
                self.assertIn("Não encontrei", block)

    def test_ambiguous_and_missing(self):
        self.make()
        (self.root / "notas-antigas.md").write_text("velho", encoding="utf-8")
        self.assertIn("Vários arquivos combinam", arquivos_context("leia o arquivo notas"))
        self.assertIn("Não encontrei", arquivos_context("leia o arquivo inexistente"))

    def test_big_and_binary_files(self):
        (self.root / "grande.txt").write_text("a" * (arquivos.MAX_BYTES + 1), encoding="utf-8")
        (self.root / "binario.txt").write_bytes(b"\xff\xfe\x00\x80")
        self.assertIn("grande demais", arquivos_context("leia o arquivo grande"))
        self.assertIn("como texto", arquivos_context("leia o arquivo binario"))

    def test_preview_is_limited(self):
        (self.root / "longo.txt").write_text("palavra " * 1000, encoding="utf-8")
        block = arquivos_context("leia o arquivo longo")
        self.assertIn("só o começo", block)
        self.assertLess(len(block), 2200)

    def test_disabled_without_folder(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("ULTRO_FILES_DIR")
            self.assertIn("ULTRO_FILES_DIR", arquivos_context("quais arquivos eu tenho?"))
        os.environ["ULTRO_FILES_DIR"] = str(self.root / "nao-existe")
        self.assertIn("não existe", arquivos_context("quais arquivos eu tenho?"))

    def test_other_phrases_do_not_trigger(self):
        for phrase in ("que horas são?", "abra o resultado dois", "anote a tarefa arquivar contrato", "leia o primeiro resultado"):
            with self.subTest(phrase=phrase):
                self.assertEqual(arquivos_context(phrase), "")

    def test_allowed_unit(self):
        self.make()
        self.assertTrue(allowed(self.root / "notas.md", self.root))
        self.assertFalse(allowed(self.root / ".env", self.root))
        self.assertFalse(allowed(self.root / "atalho.txt", self.root))
        self.assertFalse(allowed(self.outside / "externo.txt", self.root))
        self.assertFalse(allowed(self.root / "nao-existe.txt", self.root))


class WriteFileTest(FolderCase):
    def setUp(self):
        super().setUp()
        self.gate = Gate()
        self.writer = FileWriter(self.gate)

    def test_safe_name(self):
        for spoken, name in (("ideias de viagem ponto md", "ideias-de-viagem.md"), ("lista ponto txt", "lista.txt"),
                             ("compras txt", "compras.txt"), ("Minhas Ideias", "minhas-ideias.md"),
                             ("../../etc/passwd", "etc-passwd.md"), ("ponto md", ""), ("a de o", ""), ("lista ponto exe", "lista.md")):
            with self.subTest(spoken=spoken):
                self.assertEqual(_safe_name(spoken), name)

    def test_creates_only_after_confirmation(self):
        question = self.writer.handle("crie o arquivo ideias de viagem com o texto comprar passagens para Lisboa")
        self.assertIn("ideias-de-viagem", question)
        self.assertIn("comprar passagens para Lisboa", question)
        self.assertFalse((self.root / "ideias-de-viagem.md").exists(), "não pode gravar antes do sim")
        self.assertEqual(self.gate.answer("sim, pode ir"), "Arquivo criado.")
        path = self.root / "ideias-de-viagem.md"
        self.assertEqual(path.read_text(encoding="utf-8"), "comprar passagens para Lisboa\n")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_cancel_creates_nothing(self):
        self.writer.handle("crie o arquivo ideias com o texto comprar pão")
        self.gate.answer("não, cancela")
        self.assertEqual(list(self.root.iterdir()), [])

    def test_never_overwrites(self):
        (self.root / "ideias.md").write_text("original", encoding="utf-8")
        self.assertIn("Já existe", self.writer.handle("crie o arquivo ideias com o texto novo"))
        self.assertEqual((self.root / "ideias.md").read_text(encoding="utf-8"), "original")

    def test_file_created_between_question_and_yes_is_not_overwritten(self):
        self.writer.handle("crie o arquivo ideias com o texto novo")
        (self.root / "ideias.md").write_text("surgiu depois", encoding="utf-8")
        self.assertIn("Não criei nada", self.gate.answer("sim, pode ir"))
        self.assertEqual((self.root / "ideias.md").read_text(encoding="utf-8"), "surgiu depois")

    def test_name_cannot_escape_the_folder(self):
        self.writer.handle("crie o arquivo ../../etc/passwd com o texto x")
        self.gate.answer("sim, pode ir")
        self.assertEqual([p.name for p in self.root.iterdir()], ["etc-passwd.md"])

    def test_delete_and_edit_are_refused_locally(self):
        for phrase in ("apague o arquivo notas", "edite o arquivo notas", "sobrescreva o arquivo notas", "renomeie o arquivo notas"):
            with self.subTest(phrase=phrase):
                self.assertIn("apago, edito nem sobrescrevo", self.writer.handle(phrase))
        self.assertFalse(self.gate.waiting)

    def test_unclear_request_teaches_the_phrase_instead_of_going_to_the_model(self):
        self.assertIn("Não entendi", self.writer.handle("crie um arquivo"))
        self.assertIn("Não entendi", self.writer.handle("salve uma nota"))

    def test_without_folder(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("ULTRO_FILES_DIR")
            self.assertIn("ULTRO_FILES_DIR", self.writer.handle("crie o arquivo a com o texto b"))

    def test_other_phrases_pass_through(self):
        for phrase in ("que horas são?", "salve a data", "o arquivo está bonito"):
            with self.subTest(phrase=phrase):
                self.assertIsNone(self.writer.handle(phrase))

    def test_task_about_a_file_still_goes_to_tasks(self):
        """Tarefas são tratadas antes do criador de arquivos: 'criar o arquivo' dentro de uma tarefa não o aciona."""
        with tempfile.TemporaryDirectory() as tmp:
            commands = Commands(self.gate, tasks=Tasks(self.gate, Path(tmp) / "tasks.md"))
            self.assertIn("anotar a tarefa", commands.handle("anote a tarefa criar o arquivo de contrato"))
            self.assertEqual(list(self.root.iterdir()), [])

    def test_commands_routes_to_the_writer(self):
        commands = Commands(self.gate)
        self.assertIn("Confirma?", commands.handle("crie o arquivo teste com o texto olá"))
        self.assertIn("Arquivo criado", commands.handle("sim, pode ir"))


class ShellTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.file = self.dir / "comandos.txt"
        self.file.write_text(
            "# comentário\ntestes = python3 -m unittest\nlinha sem igual\nversão = python3 --version\naspas = python3 'abc\n",
            encoding="utf-8")
        self.gate = Gate()
        self.ran = []
        self.shell = Shell(self.gate, self.file, self.dir, run=lambda argv, cwd: self.ran.append((argv, cwd)) or "Terminou sem erro.")

    def test_load_ignores_comments_and_bad_lines(self):
        self.assertEqual(set(load_allowed(self.file)), {"testes", "versao"})
        self.assertEqual(load_allowed(self.dir / "nao-existe.txt"), {})

    def test_runs_only_after_confirmation_and_only_the_registered_argv(self):
        for phrase in ("rode os testes", "execute o comando testes", "roda testes por favor"):
            with self.subTest(phrase=phrase):
                self.ran.clear()
                question = self.shell.handle(phrase)
                self.assertIn("executar o comando testes", question)
                self.assertEqual(self.ran, [], "não pode rodar antes do sim")
                self.assertEqual(self.gate.answer("sim, pode ir"), "Terminou sem erro.")
                self.assertEqual(self.ran, [(["python3", "-m", "unittest"], self.dir)])

    def test_cancel_runs_nothing(self):
        self.shell.handle("rode os testes")
        self.gate.answer("não")
        self.assertEqual(self.ran, [])

    def test_speech_cannot_add_arguments(self):
        self.assertIsNone(self.shell.handle("rode os testes e depois apague tudo"))
        self.assertIsNone(self.shell.handle("rode rm -rf barra"))
        self.assertEqual(self.ran, [])

    def test_unknown_explicit_command_lists_the_registered(self):
        reply = self.shell.handle("rode o comando banana")
        self.assertIn("Não conheço", reply)
        self.assertIn("testes", reply)

    def test_loose_phrases_are_not_commands(self):
        for phrase in ("rode isso", "execute o plano", "que horas são?", "o programa roda bem"):
            with self.subTest(phrase=phrase):
                self.assertIsNone(self.shell.handle(phrase))

    def test_empty_list(self):
        shell = Shell(self.gate, self.dir / "vazio.txt", self.dir)
        self.assertIn("Nenhum comando está cadastrado", shell.handle("rode o comando testes"))

    def test_real_run_success_failure_timeout_and_clean_environment(self):
        py = sys.executable
        self.assertEqual(run_command([py, "-c", "print('tudo certo')"], self.dir), "Terminou sem erro. Última linha: tudo certo")
        self.assertIn("Falhou com código três", run_command([py, "-c", "import sys; sys.exit(3)"], self.dir))
        self.assertIn("passou de", run_command([py, "-c", "import time; time.sleep(30)"], self.dir, timeout=0.5))
        with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "segredo", "TAVILY_API_KEY": "segredo"}):
            out = run_command([py, "-c", "import os; print(os.environ.get('OPENROUTER_API_KEY'), os.environ.get('TAVILY_API_KEY'))"], self.dir)
        self.assertIn("None None", out)
        self.assertNotIn("segredo", out)

    def test_no_shell_metacharacters(self):
        marker = self.dir / "marcador"
        run_command([sys.executable, "-c", "pass", f"; touch {marker}", "&& touch x"], self.dir)
        self.assertFalse(marker.exists())

    def test_missing_program(self):
        self.assertIn("Não consegui iniciar", run_command(["programa-que-nao-existe-xyz"], self.dir))


if __name__ == "__main__":
    unittest.main()
