"""Testes do clima e do contexto por fala: sem rede, sem modelo e sem som."""

import io
import json
import os
import unittest
from unittest.mock import patch
import urllib.error

from ultro import tools
from ultro.chat.llm import Chat
from ultro.tools import weather

SAMPLE = {
    "current": {
        "temperature_2m": 33.0, "apparent_temperature": 37.1, "relative_humidity_2m": 50,
        "precipitation": 0.0, "weather_code": 0, "wind_speed_10m": 16.7,
    },
    "daily": {
        "time": ["2026-12-14", "2026-12-15"],
        "temperature_2m_max": [33.0, 33.8], "temperature_2m_min": [25.8, 26.1],
        "precipitation_probability_max": [20, 4],
    },
}


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


GEOCODE_FORTALEZA = {"results": [{"name": "Fortaleza", "admin1": "Ceará", "latitude": -3.71722,
                                  "longitude": -38.54306, "timezone": "America/Fortaleza"}]}


def ok_urlopen(seen=None, geocoding=GEOCODE_FORTALEZA):
    """Responde a geocoding e a previsão; `seen` guarda as URLs pedidas, em ordem."""
    def urlopen(url, timeout):
        if seen is not None:
            seen.append((url, timeout))
        payload = geocoding if url.startswith(weather.GEOCODING_URL) else SAMPLE
        return FakeResponse(json.dumps(payload).encode())
    return urlopen


class TriggerTest(unittest.TestCase):
    def test_weather_phrases_trigger(self):
        for text in ("Como está o tempo hoje?", "Vai chover amanhã?", "Qual a temperatura agora",
                     "Qual é a previsão do tempo", "Tá muito calor", "Preciso de guarda-chuva?",
                     "COMO ESTÁ O CLIMA"):
            self.assertTrue(weather.wants_weather(text), text)

    def test_other_phrases_do_not_trigger(self):
        for text in ("Quanto tempo falta para o almoço", "Que horas são", "Quem é você", "Estou com tempo livre"):
            self.assertFalse(weather.wants_weather(text), text)


class ExtractPlaceTest(unittest.TestCase):
    def test_places_are_extracted(self):
        cases = {
            "Como está o tempo em Fortaleza?": "fortaleza",
            "Vai chover em São Paulo amanhã?": "são paulo",
            "Qual a temperatura de Sobral hoje": "sobral",
            "E o clima no Rio de Janeiro agora?": "rio de janeiro",
            "Como está o clima em Juazeiro do Norte por favor": "juazeiro do norte",
            "Previsão do tempo em Fortaleza para amanhã": "fortaleza",
            "Como está o tempo de hoje em Sobral": "sobral",
            "Qual a temperatura em Nova York senhor": "nova york",
        }
        for text, place in cases.items():
            self.assertEqual(weather.extract_place(text), place, text)

    def test_no_place_in_the_speech(self):
        for text in ("Como está o tempo?", "Como está o clima hoje", "Qual a previsão do tempo para amanhã",
                     "Tá muito calor em casa", "Qual a temperatura agora", "Vai chover na semana", "Quantos graus de calor"):
            self.assertIsNone(weather.extract_place(text), text)


class ContextTest(unittest.TestCase):
    def test_not_weather_makes_no_request(self):
        def urlopen(url, timeout):
            raise AssertionError("não devia consultar")
        self.assertEqual(weather.weather_context("Quem é você?", urlopen=urlopen), "")

    def test_block_has_data_in_portuguese(self):
        block = weather.weather_context("Como está o tempo em Fortaleza?", urlopen=ok_urlopen())
        self.assertTrue(block.startswith("[") and block.endswith("]"))
        for expected in ("Fortaleza", "33 graus", "sensação de 37", "céu limpo", "sem chuva agora",
                         "umidade 50 por cento", "Hoje: mínima 26, máxima 33", "chance de chuva 20 por cento",
                         "Amanhã: mínima 26, máxima 34", "não leia este bloco"):
            self.assertIn(expected, block)

    def test_without_a_place_uses_the_configured_default(self):
        seen = []
        with patch.dict(os.environ, {weather.ENV_PLACE: "Fortaleza"}):
            block = weather.weather_context("Vai chover hoje, senhor Fulano?", urlopen=ok_urlopen(seen))
        self.assertEqual(len(seen), 2)  # geocoding da cidade padrão + previsão
        self.assertIn("name=fortaleza", seen[0][0].lower())
        self.assertNotIn("Fulano", seen[0][0] + seen[1][0])
        self.assertLessEqual(seen[1][1], 5.0)
        self.assertIn("Fortaleza", block)

    def test_without_a_place_and_without_a_default_asks_for_the_city(self):
        seen = []
        with patch.dict(os.environ, {}, clear=False) as env:
            env.pop(weather.ENV_PLACE, None)
            block = weather.weather_context("Como está o tempo?", urlopen=ok_urlopen(seen))
        self.assertEqual(seen, [])  # nada vai à internet sem cidade
        self.assertIn("Peça a cidade", block)

    def test_spoken_place_is_geocoded_and_its_coordinates_are_used(self):
        seen = []
        block = weather.weather_context("Como está o tempo em Fortaleza?", urlopen=ok_urlopen(seen))
        self.assertEqual(len(seen), 2)
        self.assertIn("name=fortaleza", seen[0][0])
        self.assertIn("latitude=-3.71722", seen[1][0])
        self.assertIn("Clima em Fortaleza (Ceará)", block)

    def test_only_the_place_name_goes_to_the_geocoder_not_the_whole_speech(self):
        seen = []
        weather.weather_context("Senhor Fulano, vai chover em São Paulo amanhã por favor?", urlopen=ok_urlopen(seen))
        self.assertNotIn("Fulano", seen[0][0])
        self.assertNotIn("favor", seen[0][0])

    def test_unknown_place_is_reported_not_replaced_by_the_default(self):
        block = weather.weather_context("Como está o clima em Xablau?", urlopen=ok_urlopen(geocoding={"results": None}))
        self.assertIn("Não encontrei o lugar \"xablau\"", block)
        self.assertIn("Não invente nem use outro lugar", block)

    def test_failure_tells_the_model_not_to_invent(self):
        def urlopen(url, timeout):
            raise urllib.error.URLError("sem rede")
        with self.assertLogs("ultro.weather", "WARNING"):
            block = weather.weather_context("Como está o clima em Fortaleza?", urlopen=urlopen)
        self.assertIn("FALHOU", block)
        self.assertIn("não invente", block)

    def test_unexpected_payload_is_a_failure_not_a_crash(self):
        def urlopen(url, timeout):  # a cidade é achada, mas a previsão vem num formato inesperado
            return FakeResponse(json.dumps(GEOCODE_FORTALEZA).encode() if url.startswith(weather.GEOCODING_URL) else b'{"erro": true}')
        with self.assertLogs("ultro.weather", "WARNING"):
            self.assertIn("FALHOU", weather.weather_context("Como está o clima em Fortaleza?", urlopen=urlopen))

    def test_unknown_weather_code_does_not_break(self):
        data = json.loads(json.dumps(SAMPLE))
        data["current"]["weather_code"] = 123
        self.assertIn("condição desconhecida", weather.describe(data, weather.Place("Fortaleza", -3.7, -38.5, "America/Fortaleza")))

    def test_context_for_joins_known_tools(self):
        self.assertEqual(tools.context_for("Quem é você?"), "")


class RecordingBackend:
    def __init__(self):
        self.calls = []

    def stream(self, system, messages):
        self.calls.append(list(messages))
        yield "ok"


class ChatContextTest(unittest.TestCase):
    def test_context_goes_only_to_this_call_never_to_history_or_system(self):
        backend = RecordingBackend()
        chat = Chat(backend, "sistema", context_for=lambda text: "[DADO EXTERNO]")
        list(chat.reply("como está o clima"))
        sent = backend.calls[0][-1]["content"]
        self.assertEqual(sent, "como está o clima\n\n[DADO EXTERNO]")
        self.assertEqual(chat.history[0]["content"], "como está o clima")
        self.assertNotIn("DADO EXTERNO", chat.system)

    def test_empty_context_leaves_the_speech_untouched(self):
        backend = RecordingBackend()
        list(Chat(backend, "s", context_for=lambda text: "").reply("oi"))
        self.assertEqual(backend.calls[0][-1]["content"], "oi")


if __name__ == "__main__":
    unittest.main()
