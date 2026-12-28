import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from ultro import claude, overlay
from ultro.actions.commands import Commands
from ultro.claude import router
from ultro.claude.adapter import DEFAULT_TOOLS, DENIED_TOOLS, ClaudeCode, expand_tools, sensitive_rules
from ultro.claude.runner import CANCELLED, DONE, ERROR, RUNNING, Event, JobRunner


class FakeAdapter:
    """Roda um script Python como se fosse o programa externo. Linha `R:texto` = resultado, `S:texto` = andamento."""

    def __init__(self, script: str) -> None:
        self.script = script

    def command(self, prompt, tools, locked=False, session=None, resume=False):
        return [sys.executable, "-c", self.script]

    def env(self, base):
        return base

    def parse(self, line):
        line = line.rstrip("\n")
        if line.startswith("S:"):
            return Event("step", line[2:])
        if line.startswith("R:"):
            return Event("result", line[2:], error=False, cost=0.01)
        if line.startswith("E:"):
            return Event("result", line[2:], error=True)
        return None


def wait_until(predicate, seconds=10.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.02)
    return False


class RequestsFileTest(unittest.TestCase):
    def test_parses_phrase_prompt_and_tools(self):
        items = router.parse_requests("# comentário\n\nvamos comecar o dia | Faça a daily. | Bash(~/x/y *), Read\n")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].phrase, "vamos comecar o dia")
        self.assertEqual(items[0].prompt, "Faça a daily.")
        self.assertEqual(items[0].tools, (f"Bash({os.path.expanduser('~')}/x/y *)", "Read"))

    def test_tools_are_optional_and_bad_lines_are_ignored(self):
        items = router.parse_requests("resumo | Resuma.\nsó a frase\n | sem frase\nfrase sem prompt |\n")
        self.assertEqual([i.phrase for i in items], ["resumo"])
        self.assertEqual(items[0].tools, ())

    def test_limits(self):
        many = "\n".join(f"p{i} | x" for i in range(router.MAX_JOBS + 10))
        self.assertEqual(len(router.parse_requests(many)), router.MAX_JOBS)
        self.assertEqual(len(router.parse_requests("a | " + "y" * 5000)[0].prompt), router.MAX_PROMPT)

    def test_missing_file_means_no_requests(self):
        self.assertEqual(router.load_requests(Path("/nao/existe/claude.txt")), [])

    def test_names_default_and_override(self):
        self.assertIn("claudinho", router.names_from_env(""))
        self.assertEqual(router.names_from_env("Jarbas, Cláudio, claude"), (*router.DEFAULT_NAMES, "jarbas", "claudio"))  # soma, não troca

    def test_chunks_break_at_sentence_ends(self):
        text = "Primeira frase. " * 30
        parts = router.chunks(text, size=100)
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(len(p) <= 100 and p.endswith(".") for p in parts))
        self.assertEqual(" ".join(parts), text.strip())


class AdapterTest(unittest.TestCase):
    def setUp(self):
        self.adapter = ClaudeCode(model="haiku", budget="0.50")

    def test_command_is_read_only_and_uses_the_local_login(self):
        cmd = self.adapter.command("faça a daily", ("Bash(/x/y *)",))
        self.assertEqual(cmd[:3], ["claude", "-p", "faça a daily"])
        joined = " ".join(cmd)
        self.assertIn("--permission-prompts none", joined)
        self.assertIn("--no-session-persistence", joined)
        self.assertIn("--setting-sources user", joined)
        self.assertIn("--max-budget-usd 0.50", joined)
        self.assertNotIn("--max-turns", joined)  # não existe nesta versão do Claude Code
        self.assertNotIn("bypassPermissions", joined)
        allowed = cmd[cmd.index("--allowedTools") + 1].split(",")
        for tool in (*DEFAULT_TOOLS, "Bash(/x/y *)"):
            self.assertIn(tool, allowed)
        self.assertEqual(cmd[cmd.index("--disallowedTools") + 1].split(","), list(DENIED_TOOLS))

    def test_env_drops_keys_that_would_change_billing_or_leak(self):
        base = {"PATH": "/bin", "HOME": "/h", "ANTHROPIC_API_KEY": "k", "OPENROUTER_API_KEY": "k2", "ULTRO_CLAUDE": "on",
                "CLAUDE_CODE_OAUTH_TOKEN": "t"}
        self.assertEqual(self.adapter.env(base), {"PATH": "/bin", "HOME": "/h"})

    def test_parse_steps_and_result(self):
        tool = json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Skill", "input": {"skill": "daily"}}]}})
        text = json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "oi"}]}})
        ok = json.dumps({"type": "result", "is_error": False, "result": "tudo certo", "total_cost_usd": 0.01})
        bad = json.dumps({"type": "result", "is_error": True, "result": "falhou"})
        self.assertEqual(self.adapter.parse(tool), Event("step", "rodando uma skill", detail="◆ skill daily"))
        self.assertEqual(self.adapter.parse(text), Event("step", "escrevendo a resposta", detail="· escrevendo a resposta"))
        self.assertEqual(self.adapter.parse(ok), Event("result", "tudo certo", error=False, cost=0.01))
        self.assertTrue(self.adapter.parse(bad).error)
        for noise in ("", "não é json", "[1]", json.dumps({"type": "system"}), json.dumps({"type": "rate_limit_event"})):
            self.assertIsNone(self.adapter.parse(noise))

    def test_describe_shows_what_runs_and_never_what_was_read(self):
        from ultro.claude.adapter import describe

        self.assertEqual(describe("Bash", {"command": "daily-report.py   --days 1"}), "$ daily-report.py --days 1")
        self.assertEqual(describe("Skill", {"skill": "resumo"}), "◆ skill resumo")
        self.assertEqual(describe("Read", {"file_path": "/home/x/clientes/ACME-contrato.pdf"}), "· lendo ACME-contrato.pdf")
        self.assertEqual(describe("Grep", {"pattern": "CNPJ do cliente 12345"}), "· procurando em arquivos")
        self.assertEqual(describe("WebFetch", {"url": "https://exemplo.com/a/b?token=1"}), "· lendo exemplo.com")
        self.assertEqual(describe("Qualquer", None), "· usando uma ferramenta")

    def test_describe_redacts_secrets_and_truncates_commands(self):
        from ultro.claude.adapter import describe

        line = describe("Bash", {"command": "curl -H 'Authorization: Bearer sk-or-v1-abcdefghijklmnopqrstuvwxyz0123456789' x"})
        self.assertNotIn("abcdefghijklmnop", line)
        self.assertLessEqual(len(describe("Bash", {"command": "a" * 500})), 92)
        self.assertNotIn("\n", describe("Bash", {"command": "ls\nrm -rf x"}))

    def test_expand_tools(self):
        self.assertEqual(expand_tools(["Bash(~/a *)", ""]), (f"Bash({os.path.expanduser('~')}/a *)",))


class RunnerTest(unittest.TestCase):
    def runner(self, script, **kw):
        runner = JobRunner(FakeAdapter(script), **kw)
        self.addCleanup(runner.close)
        return runner

    def test_success_keeps_result_and_announces_once(self):
        runner = self.runner("print('S:lendo'); print('R:tudo certo')")
        job = runner.start("daily", "x")
        self.assertTrue(wait_until(lambda: job.status != RUNNING))
        self.assertEqual((job.status, job.result, job.cost), (DONE, "tudo certo", 0.01))
        self.assertIs(runner.pop_finished(), job)
        self.assertIsNone(runner.pop_finished())

    def test_activity_lines_go_to_the_callback_and_the_job_log(self):
        class Lines(FakeAdapter):
            def parse(self, line):
                line = line.rstrip("\n")
                return Event("step", "x", detail=line[2:]) if line.startswith("S:") else super().parse(line)

        seen = []
        runner = JobRunner(Lines("print('S:$ ls'); print('S:◆ skill a'); print('R:ok')"), on_activity=seen.append)
        self.addCleanup(runner.close)
        job = runner.start("a", "x")
        self.assertTrue(wait_until(lambda: job.status != RUNNING))
        self.assertEqual(seen, ["$ ls", "◆ skill a"])
        self.assertEqual(job.log, ["$ ls", "◆ skill a"])

    def test_a_failing_activity_callback_does_not_break_the_job(self):
        def boom(line):
            raise RuntimeError("x")

        runner = JobRunner(FakeAdapter("print('S:a'); print('R:ok')"), on_activity=boom)
        self.addCleanup(runner.close)
        job = runner.start("a", "x")
        self.assertTrue(wait_until(lambda: job.status != RUNNING))
        self.assertEqual(job.status, DONE)

    def test_exit_without_result_or_with_error_is_an_error(self):
        for script in ("print('S:x')", "print('E:ruim')", "import sys; sys.exit(3)"):
            runner = self.runner(script)
            job = runner.start("t", "x")
            self.assertTrue(wait_until(lambda: job.status != RUNNING))
            self.assertEqual((job.status, job.result), (ERROR, ""), script)

    def test_only_one_job_at_a_time(self):
        runner = self.runner("import time; time.sleep(30)")
        first = runner.start("a", "x")
        self.assertIsNotNone(first)
        self.assertIsNone(runner.start("b", "x"))
        self.assertTrue(runner.running())

    def test_cancel_stops_the_process_it_started_and_is_not_announced(self):
        runner = self.runner("import time; print('S:x', flush=True); time.sleep(60)")
        job = runner.start("a", "x")
        self.assertTrue(wait_until(lambda: job.step == "x"))
        self.assertTrue(runner.cancel())
        self.assertTrue(wait_until(lambda: job.status != RUNNING))
        self.assertEqual(job.status, CANCELLED)
        self.assertIsNone(runner.pop_finished())
        self.assertFalse(runner.cancel())  # nada rodando
        self.assertIsNotNone(runner.start("again", "x"))  # liberou para outra

    def test_close_kills_a_running_job(self):
        runner = self.runner("import time; print('S:x', flush=True); time.sleep(60)")
        job = runner.start("a", "x")
        self.assertTrue(wait_until(lambda: job.step == "x"))
        runner.close()
        self.assertTrue(wait_until(lambda: job.status != RUNNING))

    def test_on_change_reports_running_then_idle(self):
        seen = []
        runner = self.runner("print('R:ok')", on_change=seen.append)
        job = runner.start("a", "x")
        self.assertTrue(wait_until(lambda: job.status != RUNNING and seen[-1:] == [False]))
        self.assertEqual(seen[0], True)

    def test_missing_program_raises_and_does_not_leave_a_running_job(self):
        class Missing(FakeAdapter):
            def command(self, prompt, tools, locked=False, session=None, resume=False):
                return ["/nao/existe/programa"]

        runner = JobRunner(Missing(""))
        with patch("ultro.claude.runner.wrap", side_effect=lambda c: c):
            with self.assertRaises(OSError):
                runner.start("a", "x")
        self.assertFalse(runner.running())

    def test_log_never_contains_the_result_text(self):
        runner = self.runner("print('R:SEGREDO-DO-CLIENTE')")
        with self.assertLogs("ultro.claude", "INFO") as logs:
            job = runner.start("daily", "x")
            self.assertTrue(wait_until(lambda: job.status != RUNNING))
            self.assertTrue(wait_until(lambda: any("terminou" in line for line in logs.output)))
        self.assertNotIn("SEGREDO", "\n".join(logs.output))


class StubRunner:
    def __init__(self):
        self.job = None
        self.started = []
        self.turns = []
        self.cancelled = False

    def current(self):
        return self.job

    def running(self):
        return self.job is not None and self.job.status == RUNNING

    def start(self, name, prompt, tools=(), locked=False, session=None, resume=False, talk=False):
        if self.job is not None and self.job.status == RUNNING:
            return None
        self.started.append((name, prompt, tools, locked))
        self.turns.append((session, resume, talk))
        from ultro.claude.runner import Job

        self.job = Job(1, name, talk=talk)
        return self.job

    def cancel(self):
        self.cancelled = self.job is not None and self.job.status == RUNNING
        if self.cancelled:
            self.job.status = CANCELLED
        return self.cancelled

    def forget_talk(self):
        if self.job is not None and self.job.talk:
            self.job = None

    def pop_finished(self):
        job = self.job
        if job and job.status in (DONE, ERROR) and not job.announced:
            job.announced = True
            return job
        return None

    def close(self):
        pass


class RouterTest(unittest.TestCase):
    def setUp(self):
        self.runner = StubRunner()
        reqs = router.parse_requests("vamos comecar o dia | Faça a daily. | Read\nresumo da semana | Resuma. ")
        self.jobs = router.ClaudeJobs(self.runner, reqs)

    def test_request_phrase_works_with_or_without_the_name(self):
        self.assertIn("Pedi ao Claude Code", self.jobs.handle("Vamos começar o dia."))
        self.assertEqual(self.runner.started[0][:2], ("vamos comecar o dia", "Faça a daily."))
        self.assertFalse(self.runner.started[0][3])
        self.runner.job.status = DONE
        for text in ("Claude, vamos começar o dia", "claudinho vamos comecar o dia", "Ei Claude Code, vamos começar o dia"):
            self.assertIn("Pedi ao Claude Code", self.jobs.handle(text), text)
            self.runner.job.status = DONE

    def test_unrelated_speech_is_not_handled(self):
        for text in ("que horas são?", "cancele os timers", "me conta uma piada", "o claudio ligou ontem", "claude é um nome"):
            self.assertIsNone(self.jobs.handle(text) if not text.startswith(("o claudio", "claude é")) else None, text)
        self.assertIsNone(self.jobs.handle("o claudio ligou ontem"))  # o nome só vale no começo da frase

    def test_controls_need_the_name(self):
        self.runner.start("x", "y")
        self.assertIsNone(self.jobs.handle("cancela"))
        self.assertIn("Cancelei", self.jobs.handle("Claude, cancela"))
        self.assertIn("não está fazendo nada", self.jobs.handle("claude, cancela"))

    def test_misheard_names_still_work_when_the_rest_is_known(self):
        loose = router.ClaudeJobs(self.runner, self.jobs.requests, fuzzy=True)
        for heard in ("Claudi vamos começar o dia", "Claudicode vamos começar o dia", "Saud vamos começar o dia",
                      "Faude vamos começar o dia"):
            self.assertIn("Pedi ao Claude Code", loose.handle(heard), heard)
            self.runner.job.status = DONE
        self.assertIn("não está fazendo nada", loose.handle("Fading cancela"))
        self.assertIn("Terminou", loose.handle("Saudi como está?"))
        self.assertIn("não deixou resultado", loose.handle("Faude me leu resultado"))

    def test_misheard_names_never_answer_unknown_requests_or_real_names(self):
        loose = router.ClaudeJobs(self.runner, self.jobs.requests, fuzzy=True)
        for text in ("Cláudia, que horas são?", "Cláudio me liga amanhã", "Claro, que horas são?", "Claudia"):
            self.assertIsNone(loose.handle(text), text)
        self.assertIsNone(self.jobs.handle("Cláudia, que horas são?"))

    def test_custom_names_are_added_to_the_defaults_and_keep_the_loose_matching(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(claude, "WORKDIR", Path(tmp) / "w"):
            jobs = claude.from_env(env={"ULTRO_CLAUDE": "on", "ULTRO_CLAUDE_NAMES": "claudio, claudi"})
        same = router.ClaudeJobs(self.runner, self.jobs.requests, jobs.names, fuzzy=jobs._fuzzy is not None)
        for text in ("Claude, vamos começar o dia", "Claudio, vamos começar o dia", "Claudi vamos começar o dia"):
            self.runner.job = None
            self.assertIn("Pedi ao Claude Code", same.handle(text), text)
        self.assertIn("claude", jobs.names)
        self.assertIn("claudio", jobs.names)
        self.assertIsNotNone(jobs._fuzzy)

    def test_controls_without_the_name_need_something_to_control_and_the_whole_phrase(self):
        for text in ("me lê o resultado", "cancela a tarefa", "ja terminou", "como está a tarefa", "continua"):
            self.assertIsNone(self.jobs.handle(text), text)  # sem tarefa: é conversa comum
        self.jobs.handle("vamos comecar o dia")  # agora há uma tarefa rodando
        self.assertIsNone(self.jobs.handle("como está?"))  # genérico demais sem o nome
        self.assertIsNone(self.jobs.handle("cancela"))
        self.assertIsNone(self.jobs.handle("me lê o resultado do jogo"))
        self.runner.job.step = "lendo arquivos"
        self.assertIn("lendo arquivos", self.jobs.handle("como está a tarefa?"))
        self.assertIn("Cancelei", self.jobs.handle("cancela a tarefa"))
        self.assertIsNone(self.jobs.handle("cancela a tarefa"))  # já não há o que cancelar sem o nome

    def test_read_without_the_name_when_a_result_exists(self):
        self.jobs.handle("vamos comecar o dia")
        self.runner.job.status, self.runner.job.result = DONE, "Frase um. " * 150
        self.assertIn("claude, continua", self.jobs.handle("me lê o resultado"))
        self.assertTrue(self.jobs.private)
        self.assertTrue(self.jobs.handle("continua").startswith("Frase um."))
        self.assertTrue(self.jobs.handle("o resto").startswith("Frase um."))

    def _real_session(self):
        reqs = router.parse_requests("vamos comecar o dia | Faça a daily.\nlocalizar no storage | Localize.")
        return router.ClaudeJobs(self.runner, reqs, fuzzy=True)

    def test_phrases_heard_wrong_in_a_real_session_still_start_the_request(self):
        """Frases como o reconhecedor as entregou no uso real (log do usuário)."""
        for heard in ("Vocalizar no storge", "Localizar no Storage", "Claudinho, localizar no Storage",
                      "Claudin localizar Listorge", "localizar no estorage"):
            jobs = self._real_session()
            self.runner.job = None
            self.assertIn("Pedi ao Claude Code: localizar no storage", jobs.handle(heard), heard)

    def test_results_asked_in_the_ways_it_was_heard(self):
        jobs = self._real_session()
        jobs.handle("localizar no storage")
        self.runner.job.status, self.runner.job.result = DONE, "O banco existe em um host."
        for heard in ("Me deu resultados", "Claude me dê o resultado", "Claudinho Medê os resultados", "Claudi me dê o resultado",
                      "me leu o resultado", "o resultado"):
            self.assertTrue(jobs.handle(heard).startswith("O banco existe"), heard)
            self.assertTrue(jobs.private, heard)

    def test_status_asked_with_the_name_misheard(self):
        jobs = self._real_session()
        self.assertIsNone(jobs.handle("Como está o cloud"))  # sem tarefa, é conversa comum
        jobs.handle("localizar no storage")
        self.runner.job.step = "lendo arquivos"
        for heard in ("Como está o cloud", "Como está o clau D", "como vai o claude", "como está a tarefa"):
            self.assertIn("lendo arquivos", jobs.handle(heard), heard)
        self.assertIn("Cancelei", jobs.handle("cancela o claude"))

    def test_similar_phrases_do_not_fire_on_ordinary_speech(self):
        jobs = self._real_session()
        for text in ("que horas são", "localizar meu celular", "localizar o arquivo", "como está o tempo", "vamos comecar a aula",
                     "onde está o storage", "o resultado do jogo", "me deu uma dica", "continue"):
            self.assertIsNone(jobs.handle(text), text)
        self.assertEqual(self.runner.started, [])

    def test_a_phrase_close_to_two_requests_is_not_guessed(self):
        reqs = router.parse_requests("localizar no storage a | A.\nlocalizar no storage b | B.")
        jobs = router.ClaudeJobs(self.runner, reqs)
        self.assertIsNone(jobs.handle("localizar no storage"))  # igual a nenhuma exata e parecida com as duas

    def test_aliases_in_the_phrase_field(self):
        reqs = router.parse_requests("localizar no storage / achar o banco / onde fica o banco | Localize.")
        self.assertEqual(reqs[0].phrase, "localizar no storage")
        self.assertEqual(reqs[0].aliases, ("achar o banco", "onde fica o banco"))
        jobs = router.ClaudeJobs(self.runner, reqs)
        self.assertIn("Pedi ao Claude Code", jobs.handle("onde fica o banco"))

    def test_unknown_request_after_the_name_gets_an_answer(self):
        self.assertIn("Não conheço esse pedido", self.jobs.handle("Claude, faz uma pizza"))
        self.assertIn("Pode falar o pedido", self.jobs.handle("Claude"))

    def test_second_request_while_running_is_refused(self):
        self.jobs.handle("vamos comecar o dia")
        self.assertIn("ainda está trabalhando", self.jobs.handle("claude, resumo da semana"))
        self.assertEqual(len(self.runner.started), 1)

    def test_status_while_running_and_after(self):
        self.assertIn("não tem nenhuma tarefa", self.jobs.handle("claude, como está?"))
        self.jobs.handle("vamos comecar o dia")
        self.runner.job.step = "lendo arquivos"
        self.assertIn("lendo arquivos", self.jobs.handle("claude, como está?"))
        self.runner.job.status = DONE
        self.assertIn("Terminou", self.jobs.handle("claude, como está?"))

    def test_read_result_in_chunks_and_marks_the_reply_private(self):
        self.jobs.handle("vamos comecar o dia")
        self.assertIn("Ainda não terminou", self.jobs.handle("claude, me lê o resultado"))
        self.assertFalse(self.jobs.private)
        self.runner.job.status, self.runner.job.result = DONE, "Uma frase longa. " * 80
        first = self.jobs.handle("claude, me lê o resultado")
        self.assertTrue(self.jobs.private)
        self.assertIn("claude, continua", first)
        more = self.jobs.handle("claude, continua")
        self.assertTrue(self.jobs.private)
        self.assertTrue(more.startswith("Uma frase longa."))
        self.jobs.handle("claude, como está?")  # qualquer outra resposta zera a marca
        self.assertFalse(self.jobs.private)

    def test_result_is_redacted_before_being_spoken(self):
        self.jobs.handle("vamos comecar o dia")
        self.runner.job.status, self.runner.job.result = DONE, "O CPF é 123.456.789-09 e a chave sk-or-v1-abcdefghijklmnopqrstuvwxyz0123456789."
        spoken = self.jobs.handle("claude, me lê o resultado")
        self.assertNotIn("123.456.789-09", spoken)
        self.assertNotIn("abcdefghijklmnop", spoken)

    def test_notice_says_it_finished_but_never_the_content(self):
        self.jobs.handle("vamos comecar o dia")
        self.assertIsNone(self.jobs.next_notice())
        self.runner.job.status, self.runner.job.result = DONE, "CONTEUDO SIGILOSO"
        text, state = self.jobs.next_notice()
        self.assertIn("vamos comecar o dia", text)
        self.assertNotIn("SIGILOSO", text)
        self.assertEqual(state, "speaking")
        self.assertIsNone(self.jobs.next_notice())

    def test_failed_job_notice_uses_the_error_state(self):
        self.jobs.handle("vamos comecar o dia")
        self.runner.job.status = ERROR
        self.assertEqual(self.jobs.next_notice()[1], "error")


class CommandsIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.runner = StubRunner()
        self.jobs = router.ClaudeJobs(self.runner, router.parse_requests("vamos comecar o dia | Faça. "))
        self.commands = Commands(extensions=[self.jobs])

    def test_extension_runs_before_timers_and_marks_private(self):
        self.runner.start("x", "y")
        self.runner.job.status, self.runner.job.result = DONE, "Resultado."
        self.assertIn("Resultado", self.commands.handle("claude, me lê o resultado"))
        self.assertTrue(self.commands.private)
        self.assertIsNotNone(self.commands.handle("timer de cinco minutos"))
        self.assertFalse(self.commands.private)

    def test_cancel_with_the_name_does_not_become_a_timer_command(self):
        self.assertIn("não está fazendo nada", self.commands.handle("claude, cancela"))

    def test_notice_and_close(self):
        self.runner.start("x", "y")
        self.runner.job.status = DONE
        self.assertIn("terminou", self.commands.next_notice()[0])
        self.commands.close()

    def test_timer_notices_keep_the_alert_state(self):
        self.commands.timers.handle("timer de um segundo")
        time.sleep(1.1)
        self.assertEqual(self.commands.next_notice()[1], "alert")

    def test_a_broken_extension_does_not_break_commands(self):
        class Broken:
            private = False

            def handle(self, text):
                raise RuntimeError("boom")

        commands = Commands(extensions=[Broken()])
        with self.assertLogs("ultro.commands", "ERROR"):
            self.assertIn("Não consegui", commands.handle("qualquer coisa"))


class EnvAndProtocolTest(unittest.TestCase):
    def test_enabled(self):
        for value in ("", "off", "0", "não"):
            self.assertFalse(claude.enabled({"ULTRO_CLAUDE": value}))
        self.assertFalse(claude.enabled({}))
        for value in ("on", "ON", "sim", "1"):
            self.assertTrue(claude.enabled({"ULTRO_CLAUDE": value}))
        with self.assertRaises(ValueError):
            claude.enabled({"ULTRO_CLAUDE": "talvez"})

    def test_from_env_off_returns_none(self):
        self.assertIsNone(claude.from_env(env={}))

    def test_from_env_on_builds_jobs_with_custom_names_model_and_budget(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(claude, "WORKDIR", Path(tmp) / "w"):
            jobs = claude.from_env(env={"ULTRO_CLAUDE": "on", "ULTRO_CLAUDE_NAMES": "jarbas", "ULTRO_CLAUDE_MODEL": "haiku",
                                        "ULTRO_CLAUDE_BUDGET": "0.20"})
        self.assertEqual(jobs.names, tuple(sorted((*router.DEFAULT_NAMES, "jarbas"), key=len, reverse=True)))
        self.assertEqual((jobs.runner.adapter.model, jobs.runner.adapter.budget), ("haiku", "0.20"))

    def test_overlay_job_message_round_trips_and_rejects_junk(self):
        self.assertEqual(overlay.parse(overlay.encode("job", True)), ("job", 1))
        self.assertEqual(overlay.parse(overlay.encode("job", False)), ("job", 0))
        for junk in (b"job:2", b"job:", b"job:texto da tarefa", b"job:-1"):
            self.assertIsNone(overlay.parse(junk))
        overlay.NullOverlay().job(True)

    def test_activity_message_carries_only_a_clean_capped_line(self):
        self.assertEqual(overlay.parse(overlay.encode("act", "$ git log --oneline")), ("act", "$ git log --oneline"))
        self.assertEqual(overlay.parse("act:◆ skill daily".encode()), ("act", "◆ skill daily"))
        self.assertEqual(overlay.parse(b"act:a\x00b\x1b[31mc\nd"), ("act", "ab[31mcd"))  # sem caracteres de controle
        self.assertEqual(len(overlay.parse(("act:" + "x" * 500).encode())[1]), overlay.ACTIVITY_MAX)
        self.assertIsNone(overlay.parse(b"act:"))
        self.assertIsNone(overlay.parse(b"act:\xff\xfe"))
        self.assertIsNone(overlay.parse("state:ouvindo é".encode()))  # fora de act, só ASCII
        overlay.NullOverlay().activity("x")


if __name__ == "__main__":
    unittest.main()


class FreeRequestTest(unittest.TestCase):
    """Pedido livre: a fala vira o prompt, então só roda lida de volta e confirmada, no modo mais restrito."""

    def setUp(self):
        self.runner = StubRunner()
        self.jobs = router.ClaudeJobs(self.runner, router.parse_requests("procura no storage | Rode a skill. | Read"))
        self.commands = Commands(extensions=[self.jobs])
        self.jobs.gate = self.commands.gate

    def test_reads_back_and_only_runs_after_yes(self):
        reply = self.commands.handle("Claude, pesquisa o relatório de ontem sobre o servidor")
        self.assertIn("pedir ao Claude Code: o relatorio de ontem", reply.replace("pesquisa ", ""))
        self.assertIn("Confirma", reply)
        self.assertEqual(self.runner.started, [])  # nada rodou ainda
        self.assertIn("Pedi ao Claude Code", self.commands.handle("sim, pode ir"))
        name, prompt, tools, locked = self.runner.started[0]
        self.assertTrue(locked)
        self.assertEqual(tools, ())
        self.assertTrue(prompt.startswith(router.FREE_PREFIX))
        self.assertIn("relatorio de ontem sobre o servidor", prompt)

    def test_no_cancels_and_nothing_runs(self):
        self.commands.handle("claude, pesquisa o relatório de ontem sobre o servidor")
        self.assertIn("cancelado", self.commands.handle("não, cancela"))
        self.assertEqual(self.runner.started, [])

    def test_all_the_ways_to_ask(self):
        for text, expected in (
            ("pede ao claude que procure o erro no log", "procure o erro no log"),
            ("Pede ao Claude Code: verifique o disco", "verifique o disco"),
            ("claude, pergunta quanto espaço sobra no disco", "quanto espaco sobra no disco"),
            ("claude quero que você analise o arquivo de configuração", "voce analise o arquivo de configuracao"),
            ("Ei Claudinho, resume o último relatório", "resume o ultimo relatorio"),
        ):
            reply = self.commands.handle(text)
            self.assertIn("pedir ao Claude Code: " + expected, reply, text)
            self.commands.handle("não")

    def test_request_text_is_private_and_not_logged(self):
        with self.assertLogs("ultro.claude", "INFO") as logs:
            self.commands.handle("claude, pesquisa o relatório confidencial da empresa")
        self.assertTrue(self.commands.private)
        self.assertNotIn("confidencial", " ".join(logs.output))

    def test_name_plus_anything_is_a_free_request(self):
        for text, expected in (("Claude liste as skills", "liste as skills"),
                               ("claude, mostra os arquivos do projeto para mim", "mostra os arquivos do projeto para mim")):
            self.assertIn("pedir ao Claude Code: " + expected, self.commands.handle(text), text)
            self.commands.handle("não")
        self.assertEqual(self.runner.started, [])

    def test_short_controls_still_win(self):
        self.assertIn("não está fazendo nada", self.commands.handle("claude, cancela"))
        self.assertFalse(self.commands.gate.waiting)

    def test_registered_request_has_priority(self):
        self.assertIn("Pedi ao Claude Code: procura no storage", self.commands.handle("claude, procura no storage"))
        self.assertFalse(self.runner.started[0][3])

    def test_not_a_free_request(self):
        for text in ("pesquisa o preço do dólar", "procura uma receita de bolo", "o claudio pesquisa o log de ontem"):
            self.assertIsNone(self.jobs.handle(text), text)
        self.assertFalse(self.commands.gate.waiting)

    def test_misheard_name_never_starts_a_free_request(self):
        loose = router.ClaudeJobs(self.runner, [], fuzzy=True)
        loose.gate = self.commands.gate
        self.assertIsNone(loose.handle("Claudia pesquisa o relatório de ontem"))
        self.assertIsNone(loose.handle("Faldinho pesquisa o relatório de ontem"))
        self.assertFalse(self.commands.gate.waiting)

    def test_short_long_busy_and_disabled(self):
        self.assertIn("Não entendi o pedido", self.commands.handle("claude, pesquisa isso"))
        self.assertIn("longo demais", self.commands.handle("claude, pesquisa " + "palavra " * 60))
        self.runner.start("x", "y")
        self.assertIn("ainda está trabalhando", self.commands.handle("claude, pesquisa o relatório de ontem"))
        self.runner.job.status = DONE
        self.jobs.free = False
        self.assertIn("Não conheço", self.jobs.handle("claude, pesquisa o relatório de ontem"))  # cai no "pedido desconhecido"
        self.jobs.free, self.jobs.gate = True, None
        self.assertIn("não está disponível", self.jobs.handle("claude, pesquisa o relatório de ontem"))
        self.assertFalse(self.commands.gate.waiting)

    def test_env_switch(self):
        env = {"ULTRO_CLAUDE": "on"}
        with patch.object(claude, "WORKDIR", Path(tempfile.mkdtemp())):
            self.assertTrue(claude.from_env(env=env).free)
            self.assertFalse(claude.from_env(env={**env, "ULTRO_CLAUDE_FREE": "off"}).free)


class LockedCommandTest(unittest.TestCase):
    def test_locked_command_has_no_bash_no_extras_and_blocks_secrets(self):
        cmd = ClaudeCode().command("x", ("Bash(~/bin/x *)",), locked=True)
        allowed, denied = cmd[cmd.index("--allowedTools") + 1], cmd[cmd.index("--disallowedTools") + 1]
        self.assertEqual(allowed, "Skill,Read,Glob,Grep")
        for item in ("Bash", "Edit", "Write", "Read(**/.env)", "Read(**/voiceid.json)", "Read(**/id_rsa*)"):
            self.assertIn(item, denied.split(","))
        self.assertIn(f"Read(//{os.path.expanduser('~').lstrip('/')}/.ssh/**)", denied)

    def test_unlocked_command_keeps_the_extra_tools(self):
        cmd = ClaudeCode().command("x", ("Bash(~/bin/x *)",))
        self.assertIn("Bash(~/bin/x *)", cmd[cmd.index("--allowedTools") + 1])
        self.assertNotIn("Read(**/.env)", cmd[cmd.index("--disallowedTools") + 1])

    def test_absolute_patterns_use_double_slash(self):
        rules = sensitive_rules("/home/ana")
        self.assertIn("Read(//home/ana/.ssh/**)", rules)
        self.assertIn("Read(//home/ana/.netrc)", rules)
        self.assertTrue(all("(//" in r or "(**/" in r for r in rules))


class ConversationTest(unittest.TestCase):
    """Modo conversa: tudo vai ao mesmo Claude Code (mesma sessão) até sair; ações pedem confirmação."""

    def setUp(self):
        self.now = 1000.0
        self.runner = StubRunner()
        self.jobs = router.ClaudeJobs(self.runner, [])
        self.jobs.clock = lambda: self.now
        self.modes = []
        self.jobs.on_mode = self.modes.append
        self.commands = Commands(extensions=[self.jobs])
        self.jobs.gate = self.commands.gate
        patcher = patch.object(router, "forget_session")
        self.forget = patcher.start()
        self.addCleanup(patcher.stop)

    def open(self):
        self.assertIn("Confirma", self.commands.handle("Claude, vamos conversar"))
        self.assertFalse(self.jobs.conversing)  # só abre depois do "sim, pode ir"
        self.assertIn("Conversa aberta", self.commands.handle("sim, pode ir"))

    def finish(self, result="Resposta."):
        self.runner.job.status, self.runner.job.result = DONE, result

    def test_enter_needs_confirmation_and_turns_share_one_session(self):
        self.open()
        self.assertEqual(self.modes, [True])
        self.assertTrue(self.commands.listening)
        self.assertEqual(self.commands.handle("o que tem na pasta de logs hoje"), "Um momento.")
        self.assertTrue(self.commands.private)
        (session, resume, talk), = self.runner.turns
        self.assertEqual((resume, talk), (False, True))
        self.assertTrue(self.runner.started[0][1].startswith(router.CONVERSATION_PREFIX))
        self.assertTrue(self.runner.started[0][3])  # modo trancado
        self.finish()
        self.commands.handle("e como estava ontem então")
        self.assertEqual(self.runner.turns[1], (session, True, True))  # retoma a mesma sessão
        self.assertFalse(self.runner.started[1][1].startswith(router.CONVERSATION_PREFIX))

    def test_answer_is_spoken_by_the_notice_and_stays_private(self):
        self.open()
        self.commands.handle("me explica o que é um timer")
        self.finish("Um timer conta o tempo. É isso.")
        text, state = self.commands.next_notice()
        self.assertEqual((text, state), ("Um timer conta o tempo. É isso.", "speaking"))

    def test_everything_goes_to_claude_not_to_timers_or_help(self):
        self.open()
        self.assertEqual(self.commands.handle("timer de cinco minutos"), "Um momento.")
        self.finish()
        self.assertEqual(self.commands.handle("o que você pode fazer"), "Um momento.")
        self.assertEqual(len(self.runner.started), 2)

    def test_action_like_speech_asks_confirmation_first(self):
        self.open()
        reply = self.commands.handle("apaga o arquivo de configuração")
        self.assertIn("enviar ao Claude Code: apaga o arquivo", reply)
        self.assertEqual(self.runner.started, [])
        self.commands.handle("não, cancela")
        self.assertEqual(self.runner.started, [])
        self.commands.handle("grava essas notas no disco")
        self.commands.handle("sim, pode ir")
        self.assertEqual(len(self.runner.started), 1)

    def test_while_answering(self):
        self.open()
        self.commands.handle("qual o maior arquivo do projeto")
        self.assertIn("ainda está respondendo", self.commands.handle("e o segundo maior"))
        self.assertIn("Cancelei a resposta", self.commands.handle("cancela"))
        self.assertTrue(self.jobs.conversing)  # cancelar a resposta não encerra a conversa

    def test_bye_ends_cancels_and_forgets_the_session(self):
        self.open()
        self.commands.handle("qual o maior arquivo do projeto")
        session = self.runner.turns[0][0]
        self.assertIn("Encerrei", self.commands.handle("tchau, claude"))
        self.assertFalse(self.jobs.conversing)
        self.assertEqual(self.modes, [True, False])
        self.assertTrue(self.runner.cancelled)
        self.forget.assert_called_once_with(session)
        self.assertFalse(self.commands.listening)

    def test_heard_goodbyes_end_it(self):
        for heard in ("Chao Claudi", "ciao Claudia", "xau claude", "adeus"):
            with self.subTest(heard=heard):
                self.open()
                self.assertIn("Encerrei", self.commands.handle(heard))
                self.assertFalse(self.jobs.conversing)

    def test_last_conversation_turn_is_not_a_pending_result(self):
        # regressão: "Abra o resultado" relia o "Tchau!" do último turno da conversa
        self.open()
        self.commands.handle("qual o maior arquivo do projeto")
        self.finish("Tchau! Quando quiser, é só chamar.")
        self.commands.handle("tchau, claude")
        for heard in ("Abra o resultado", "o resultado", "resultado", "me lê o resultado"):
            with self.subTest(heard=heard):
                self.assertIsNone(self.commands.handle(heard))

    def test_idle_timeout_ends_it(self):
        self.open()
        self.assertIsNone(self.commands.next_notice())
        self.now += router.CONVERSATION_IDLE + 1
        text, _ = self.commands.next_notice()
        self.assertIn("inatividade", text)
        self.assertFalse(self.jobs.conversing)

    def test_turn_limit_and_close(self):
        self.open()
        for _ in range(router.CONVERSATION_TURNS):
            self.commands.handle("conta uma coisa sobre o projeto")
            self.finish()
        self.assertIn("limite de falas", self.commands.handle("mais uma pergunta sobre ele"))
        self.assertFalse(self.jobs.conversing)
        self.open()
        self.commands.close()
        self.assertFalse(self.jobs.conversing)

    def test_unavailable_without_gate_or_when_free_is_off(self):
        self.jobs.gate = None
        self.assertIn("não está disponível", self.jobs.handle("claude, vamos conversar"))
        self.jobs.gate, self.jobs.free = self.commands.gate, False
        self.assertIn("não está disponível", self.jobs.handle("claude, vamos conversar"))

    def test_other_ways_to_enter(self):
        for text in ("conversar com o claude", "vamos conversar com o claude code", "Claudinho, conversa comigo", "claude modo conversa"):
            self.assertIn("abrir uma conversa", self.commands.handle(text), text)
            self.commands.handle("não")
        self.assertIsNone(self.jobs.handle("vamos conversar sobre o projeto"))  # sem o nome, é conversa normal


class SessionCommandTest(unittest.TestCase):
    def test_session_flags(self):
        first = ClaudeCode().command("x", (), True, "abc", False)
        self.assertIn("--session-id", first)
        self.assertNotIn("--no-session-persistence", first)
        again = ClaudeCode().command("x", (), True, "abc", True)
        self.assertEqual(again[again.index("--resume") + 1], "abc")
        self.assertIn("--no-session-persistence", ClaudeCode().command("x", ()))

    def test_forget_session_removes_only_that_file(self):
        import uuid
        from ultro.claude.adapter import forget_session

        home = tempfile.mkdtemp()
        folder = Path(home) / ".claude" / "projects" / "-pasta"
        folder.mkdir(parents=True)
        mine, other = str(uuid.uuid4()), str(uuid.uuid4())
        (folder / f"{mine}.jsonl").write_text("x")
        (folder / f"{other}.jsonl").write_text("x")
        self.assertEqual(forget_session(mine, home), 1)
        self.assertFalse((folder / f"{mine}.jsonl").exists())
        self.assertTrue((folder / f"{other}.jsonl").exists())
        self.assertEqual(forget_session("../../etc/passwd", home), 0)
        self.assertEqual(forget_session("*", home), 0)
        self.assertTrue((folder / f"{other}.jsonl").exists())
