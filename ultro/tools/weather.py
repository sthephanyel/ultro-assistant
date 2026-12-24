"""Clima pela Open-Meteo (gratuita, sem chave).

Só dispara quando a fala tem palavras de clima (gatilho local, sem LLM).
- Sem lugar na fala ("como está o tempo?"): usa `ULTRO_PLACE` (nome da cidade, no .env). Sem ele, pede a cidade.
- Com lugar ("e em Fortaleza?", "vai chover em São Paulo amanhã?"): acha o lugar
  pelo geocoding da Open-Meteo e consulta o clima dele.

À API vai só o nome do lugar e as coordenadas, nunca a fala inteira. O resultado
vira um bloco de texto anexado à fala do turno (ver `Chat`).
"""

from __future__ import annotations

import json
import logging
import re
import time
import os
import unicodedata
import urllib.parse
import urllib.request
from dataclasses import dataclass

log = logging.getLogger("ultro.weather")

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
# Cada consulta soma-se ao tempo de resposta do modelo: curto de propósito (voz).
TIMEOUT = 4.0


@dataclass(frozen=True)
class Place:
    name: str
    latitude: float
    longitude: float
    timezone: str


ENV_PLACE = "ULTRO_PLACE"  # cidade usada quando a fala não cita nenhuma (achada pelo mesmo geocoding do lugar falado)

# Sobre a fala sem acentos e em minúsculas. "tempo" sozinho NÃO dispara ("quanto
# tempo falta"): só "como/qual ... tempo" e "previsão do tempo".
_TRIGGER = re.compile(
    r"clima|climat|temperatura|chuv|chover|garoa|previsao|guarda-chuva|\bgraus\b"
    r"|calor|\bfrio\b|\bsol\b|(como|qual|que)\b.{0,15}\btempo\b"
)

# Lugar citado: preposição + até 6 palavras. O nome termina em palavra de tempo/cortesia.
# O lookahead não consome as palavras, para "do tempo em Fortaleza" ainda achar o "em".
_PREPOSITION = re.compile(r"\b(?:em|no|na|nos|nas|de|do|da|para|pra|pro)\s+(?=((?:[a-z'\-]+\s*){1,6}))")
_ARTICLES = {"o", "a", "os", "as", "um", "uma"}
# Depois da preposição, estas palavras não são lugar ("de hoje", "em casa", "do tempo").
_NOT_A_PLACE = {
    "hoje", "amanha", "agora", "depois", "casa", "aqui", "ali", "la", "ai", "dia", "manha", "tarde", "noite",
    "semana", "fim", "final", "momento", "geral", "clima", "tempo", "temperatura", "chuva", "calor", "frio",
    "sol", "graus", "previsao", "hora", "horas", "ultro", "senhor", "senhora",
}
# O nome do lugar termina nestas palavras ("em Sobral amanhã", "em Fortaleza por favor").
_STOP = _NOT_A_PLACE | {
    "por", "favor", "para", "pra", "pro", "nesta", "nessa", "neste", "nesse", "esta", "essa", "este", "esse",
    "durante", "ou", "e", "mas", "tambem", "sera", "vai", "esta", "estara",
}
_DANGLING = {"de", "do", "da", "dos", "das"}

# Códigos WMO da Open-Meteo.
_CODE_NAMES = {
    0: "céu limpo", 1: "predominantemente limpo", 2: "parcialmente nublado", 3: "nublado",
    45: "neblina", 48: "neblina",
    51: "garoa fraca", 53: "garoa", 55: "garoa forte", 56: "garoa congelante", 57: "garoa congelante",
    61: "chuva fraca", 63: "chuva moderada", 65: "chuva forte", 66: "chuva congelante", 67: "chuva congelante",
    71: "neve fraca", 73: "neve", 75: "neve forte", 77: "grãos de neve",
    80: "pancadas de chuva fracas", 81: "pancadas de chuva", 82: "pancadas de chuva fortes",
    85: "pancadas de neve", 86: "pancadas de neve fortes",
    95: "trovoada", 96: "trovoada com granizo", 99: "trovoada com granizo forte",
}

NOTE = "(dados consultados agora pelo sistema, não leia este bloco como lista)"


def _plain(text: str) -> str:
    """Minúsculas e sem acentos, com o MESMO tamanho do original (índices alinhados)."""
    out = []
    for char in text.lower():
        base = "".join(c for c in unicodedata.normalize("NFD", char) if unicodedata.category(c) != "Mn")
        out.append(base if len(base) == 1 else char)
    return "".join(out)


def wants_weather(text: str) -> bool:
    return bool(_TRIGGER.search(_plain(text)))


def extract_place(text: str) -> str | None:
    """Nome do lugar citado na fala ("em São Paulo amanhã" -> "são paulo"), ou None."""
    lowered, plain = text.lower(), _plain(text)
    for match in _PREPOSITION.finditer(plain):
        start, end = match.span(1)
        words = list(re.finditer(r"[a-z'\-]+", plain[start:end]))
        if not words or words[0].group() in _ARTICLES or words[0].group() in _NOT_A_PLACE:
            continue
        kept = []
        for word in words:
            if word.group() in _STOP:
                break
            kept.append(word)
        while kept and kept[-1].group() in _DANGLING:
            kept.pop()
        if kept:
            return lowered[start + kept[0].start():start + kept[-1].end()]
    return None


def _get_json(url: str, urlopen) -> dict:
    with urlopen(url, timeout=TIMEOUT) as response:
        return json.load(response)


def geocode(name: str, urlopen=urllib.request.urlopen) -> Place | None:
    """Acha o lugar pelo nome (o resultado mais relevante). None se não existe."""
    query = urllib.parse.urlencode({"name": name, "count": 1, "language": "pt", "format": "json"})
    results = _get_json(f"{GEOCODING_URL}?{query}", urlopen).get("results") or []
    if not results:
        return None
    found = results[0]
    label = found["name"] + (f" ({found['admin1']})" if found.get("admin1") else "")
    return Place(label, found["latitude"], found["longitude"], found.get("timezone", "auto"))


def _forecast_url(place: Place) -> str:
    query = {
        "latitude": place.latitude,
        "longitude": place.longitude,
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,weather_code,wind_speed_10m",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "timezone": place.timezone,
        "forecast_days": 2,  # hoje e amanhã
    }
    return f"{FORECAST_URL}?{urllib.parse.urlencode(query)}"


def describe(data: dict, place: Place) -> str:
    """Resposta da Open-Meteo -> texto curto em português para o modelo."""
    now, daily = data["current"], data["daily"]
    rain = "chovendo agora" if now["precipitation"] > 0 else "sem chuva agora"
    text = (
        f"Clima em {place.name} agora: {round(now['temperature_2m'])} graus "
        f"(sensação de {round(now['apparent_temperature'])}), "
        f"{_CODE_NAMES.get(now['weather_code'], 'condição desconhecida')}, {rain}, "
        f"umidade {round(now['relative_humidity_2m'])} por cento, "
        f"vento de {round(now['wind_speed_10m'])} quilômetros por hora. "
        f"Hoje: mínima {round(daily['temperature_2m_min'][0])}, máxima {round(daily['temperature_2m_max'][0])}, "
        f"chance de chuva {daily['precipitation_probability_max'][0]} por cento."
    )
    if len(daily["time"]) > 1:
        text += (
            f" Amanhã: mínima {round(daily['temperature_2m_min'][1])}, máxima {round(daily['temperature_2m_max'][1])}, "
            f"chance de chuva {daily['precipitation_probability_max'][1]} por cento."
        )
    return text


def weather_context(text: str, urlopen=urllib.request.urlopen) -> str:
    """Bloco de clima para anexar à fala, ou "" se a fala não é sobre clima.

    Nunca levanta exceção. Se a consulta falha, ou o lugar não existe, o bloco manda
    o modelo avisar, em vez de inventar (e em vez de trocar de lugar em silêncio).
    """
    if not wants_weather(text):
        return ""
    started = time.monotonic()
    spoken = extract_place(text)
    wanted = spoken or os.environ.get(ENV_PLACE, "").strip()
    if not wanted:
        return ("[A pessoa não disse a cidade e não há cidade padrão configurada. Peça a cidade antes de falar do clima. "
                "Não invente temperatura nem previsão.]")
    label = wanted
    try:
        place = geocode(wanted, urlopen)
        if place is None:
            log.info("lugar não encontrado no geocoding (%.1f s)", time.monotonic() - started)
            return (
                f"[Não encontrei o lugar \"{wanted}\" para consultar o clima. Diga que não encontrou "
                "e peça para repetir o nome da cidade. Não invente nem use outro lugar.]"
            )
        label = place.name
        body = describe(_get_json(_forecast_url(place), urlopen), place)
    except Exception as exc:
        log.warning("consulta de clima falhou após %.1f s: %r", time.monotonic() - started, exc)
        return (
            f"[A consulta do clima de {label} FALHOU agora. Diga que não conseguiu consultar o clima "
            "e não invente temperatura nem previsão.]"
        )
    log.info("clima consultado em %.1f s (%s)", time.monotonic() - started,
             "lugar falado" if spoken else "lugar padrão")
    return f"[{body} {NOTE}]"
