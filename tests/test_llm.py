"""Testes do OpenRouter e do Chat: sem rede."""

import io
import json
import os
import unittest
import urllib.error
from unittest import mock

from ultro.llm import Chat, LLMError, OpenRouter


def sse(*texts: str, extra: list[str] | None = None) -> list[bytes]:
    lines = [f"data: {json.dumps({'choices': [{'delta': {'content': t}}]})}\n".encode() for t in texts]
    return [b": OPENROUTER PROCESSING\n", *lines, *(l.encode() for l in extra or []), b"data: [DONE]\n"]


class FakeResponse:
    def __init__(self, lines):
        self.lines = lines

    def __enter__(self):
        return iter(self.lines)

    def __exit__(self, *exc):
        return False


class FakeBackend:
    def __init__(self, pieces=(), error=None):
        self.pieces, self.error, self.calls = pieces, error, []

    def stream(self, system, messages):
        self.calls.append(list(messages))
        yield from self.pieces
        if self.error:
            raise self.error


class OpenRouterTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "chave-falsa"}, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_streams_text_and_sends_expected_body(self):
        seen = {}

        def urlopen(request, timeout):
            seen["body"] = json.loads(request.data)
            seen["auth"] = request.get_header("Authorization")
            return FakeResponse(sse("Olá", ", senhor."))

        client = OpenRouter(urlopen=urlopen)
        text = "".join(client.stream("persona", [{"role": "user", "content": "oi"}]))

        self.assertEqual(text, "Olá, senhor.")
        self.assertEqual(seen["auth"], "Bearer chave-falsa")
        self.assertEqual(seen["body"]["messages"][0], {"role": "system", "content": "persona"})
        self.assertEqual(seen["body"]["provider"], {"data_collection": "deny"})
        self.assertTrue(seen["body"]["stream"])

    def test_model_and_data_collection_come_from_env(self):
        with mock.patch.dict(os.environ, {"OPENROUTER_MODEL": "x/y", "OPENROUTER_DATA_COLLECTION": "allow"}):
            client = OpenRouter()
        self.assertEqual((client.model, client.data_collection), ("x/y", "allow"))

    def test_invalid_data_collection_is_rejected(self):
        with mock.patch.dict(os.environ, {"OPENROUTER_DATA_COLLECTION": "talvez"}):
            with self.assertRaises(ValueError):
                OpenRouter()

    def test_missing_key(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(LLMError, "OPENROUTER_API_KEY"):
                list(OpenRouter().stream("s", []))

    def test_http_error_becomes_llm_error_with_hint(self):
        def urlopen(request, timeout):
            body = io.BytesIO(json.dumps({"error": {"message": "User not found."}}).encode())
            raise urllib.error.HTTPError("u", 401, "Unauthorized", {}, body)

        with self.assertRaisesRegex(LLMError, r"HTTP 401 \(chave inválida ou ausente\): User not found"):
            list(OpenRouter(urlopen=urlopen).stream("s", []))

    def test_error_in_the_middle_of_the_stream(self):
        lines = sse("Olá", extra=['data: {"error": {"message": "caiu"}}\n'])
        client = OpenRouter(urlopen=lambda r, timeout: FakeResponse(lines))
        with self.assertRaisesRegex(LLMError, "caiu"):
            list(client.stream("s", []))

    def test_network_error(self):
        def urlopen(request, timeout):
            raise urllib.error.URLError("sem rede")

        with self.assertRaisesRegex(LLMError, "falha de rede"):
            list(OpenRouter(urlopen=urlopen).stream("s", []))


class ChatTest(unittest.TestCase):
    def test_successful_turn_is_saved(self):
        chat = Chat(FakeBackend(["Boa ", "noite."]), "sys")
        self.assertEqual("".join(chat.reply("oi")), "Boa noite.")
        self.assertEqual([m["role"] for m in chat.history], ["user", "assistant"])

    def test_failed_turn_is_discarded(self):
        chat = Chat(FakeBackend(["par"], error=LLMError("caiu")), "sys")
        with self.assertRaises(LLMError):
            list(chat.reply("oi"))
        self.assertEqual(chat.history, [])

    def test_empty_answer_is_discarded(self):
        chat = Chat(FakeBackend(["  "]), "sys")
        list(chat.reply("oi"))
        self.assertEqual(chat.history, [])

    def test_window_is_limited_and_starts_with_user(self):
        backend = FakeBackend(["ok"])
        chat = Chat(backend, "sys", max_messages=4)
        for i in range(5):
            list(chat.reply(f"fala {i}"))
        sent = backend.calls[-1]
        self.assertLessEqual(len(sent), 4)
        self.assertEqual(sent[0]["role"], "user")
        self.assertEqual(sent[-1]["content"], "fala 4")


if __name__ == "__main__":
    unittest.main()
