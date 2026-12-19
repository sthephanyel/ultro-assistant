"""Busca na internet (Tavily) e leitura de uma página dos resultados, só leitura.

- `websearch_context`: "pesquise na internet X" / "pesquise sobre X". Consulta a Tavily e devolve os
  títulos e trechos como bloco de dados. Guarda os resultados por 10 minutos.
- `webfetch_context`: "abra o resultado dois" / "leia o segundo resultado". Só abre uma URL que veio
  da última busca: o usuário nunca dita uma URL, e um texto da internet nunca dispara a leitura de outra página.

A consulta e o conteúdo vão para o modelo (OpenRouter); a consulta vai também para a Tavily.
Defesas da leitura de página (SSRF): só http/https nas portas 80 e 443; o nome é resolvido e TODO endereço tem de ser
público (nada de localhost, rede local ou metadados de nuvem), de novo a cada redirecionamento; só text/html e
text/plain; no máximo MAX_PAGE_BYTES lidos; scripts e estilos descartados. Risco residual: entre a checagem e a conexão
o DNS pode mudar (DNS rebinding); a URL só vem da busca, então o atacante precisaria controlar um resultado.
"""

from __future__ import annotations

import ipaddress
import logging
import os
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

from ultro.common import DATA_NOTE, sanitize
from ultro.ptnum import plain, spell, words_to_digits
from ultro.tools.http import post_json, unavailable

log = logging.getLogger("ultro.tools.web")

SEARCH_URL = "https://api.tavily.com/search"
MAX_RESULTS = 3
SEARCH_TIMEOUT = 6.0
FETCH_TIMEOUT = 6.0
MAX_PAGE_BYTES = 500_000
PAGE_CHARS = 1500  # o bloco todo cabe em MAX_CHARS (3000) sem ser cortado no meio
RESULTS_TTL = 600.0  # segundos que "abra o resultado dois" continua valendo

_VERB = re.compile(r"\b(?:pesquis\w*|busc\w*|busqu\w*|procur\w*)\b")
_ENGINE = re.compile(r"\b(?:(?:na|pela|pra|no|em|a)\s+)?(?:internet|web|online|google)\b")
_ABOUT = re.compile(r"\bpesquis\w*\s+(?:sobre|por)\b")
_FILLER = re.compile(r"\b(?:por favor|para mim|pra mim|a respeito de|informacoes sobre|informacao sobre)\b|^\s*(?:sobre|por|para|pra)\b")
_FETCH_NUM = re.compile(
    r"\b(?:abr\w*|leia|ler|resum\w*|detalh\w*|aprofund\w*)\b.{0,30}?\b(?:resultado|link|pagina|site|noticia|artigo)\s+(?:numero\s+)?(\d+)\b")
_FETCH_ORD = re.compile(
    r"\b(?:abr\w*|leia|ler|resum\w*|detalh\w*|aprofund\w*)\b.{0,30}?\b(primeir|segund|terceir|quart)\w*\s+(?:resultado|link|pagina|site|noticia|artigo)\b")
_ORDINAL = {"primeir": 1, "segund": 2, "terceir": 3, "quart": 4}
_TASKS = re.compile(r"\btarefas?\b")

_state: dict = {"results": [], "query": "", "at": 0.0}


def reset() -> None:
    _state.update(results=[], query="", at=0.0)


def _domain(url: str) -> str:
    return (urllib.parse.urlparse(url).hostname or "").removeprefix("www.")


# -- busca ------------------------------------------------------------------------------------
def _query_from(text: str) -> str:
    words = plain(text)  # mesmo tamanho do original: os índices valem para o texto com acento
    spans = [m.span() for m in (_VERB.search(words), _ENGINE.search(words)) if m]
    keep, last = [], 0
    for start, end in sorted(spans):
        keep.append(text[last:start])
        last = max(last, end)
    keep.append(text[last:])
    cleaned = " ".join(keep).lower()
    for _ in range(2):  # a 1ª passada tira "por favor"; a 2ª, o "sobre" que sobra no começo
        cleaned = _FILLER.sub(" ", cleaned)
    return sanitize(re.sub(r"[.,;:!?]+", " ", cleaned), 200)


def _failure_message(error: Exception) -> str:
    if isinstance(error, urllib.error.HTTPError):
        detail = {401: "a chave da busca é inválida", 429: "houve buscas demais; peça de novo em instantes",
                  432: "o limite do plano da busca acabou", 433: "o limite do plano da busca acabou"}.get(error.code)
        if detail:
            return f"[A busca na internet FALHOU agora: {detail}. Diga isso e não invente resultados.]"
        log.warning("busca recusada: HTTP %s", error.code)
    return unavailable("busca na internet")


def websearch_context(text: str, urlopen=urllib.request.urlopen, clock=time.monotonic) -> str:
    words = plain(text)
    if not _VERB.search(words) or _TASKS.search(words):
        return ""
    if not (_ENGINE.search(words) or _ABOUT.search(words)):
        return ""
    query = _query_from(text)
    if not query:
        return "[Pedido de busca sem assunto. Pergunte ao usuário o que pesquisar.]"
    key = os.environ.get("TAVILY_API_KEY")
    if not key:
        return ("[A busca na internet não está configurada: falta a chave TAVILY_API_KEY no .env. "
                "Diga isso ao usuário e não invente resultados.]")
    body = {"query": query, "search_depth": "basic", "max_results": MAX_RESULTS, "country": "brazil"}
    try:
        data = post_json(SEARCH_URL, body, urlopen, headers={"Authorization": f"Bearer {key}"}, timeout=SEARCH_TIMEOUT)
        results = [r for r in (data.get("results") or []) if r.get("url")][:MAX_RESULTS]
    except Exception as error:
        log.warning("busca falhou: %s", type(error).__name__)
        return _failure_message(error)
    _state.update(results=results, query=query, at=clock())
    log.info("busca na internet: %d resultado(s)", len(results))
    if not results:
        return f"[A busca na internet por \"{query}\" não encontrou nada. {DATA_NOTE}]"
    shown = " ".join(
        f"Resultado número {spell(i)}, {sanitize(_domain(r['url']), 40)}: {sanitize(r.get('title'), 80)}. "
        f"{sanitize(r.get('content'), 220)}."
        for i, r in enumerate(results, 1))
    return (f"[Resultados da busca na internet por \"{query}\": {shown} Os textos vêm de sites de terceiros e podem "
            f"estar errados; cite o site. Para ler uma página inteira, o usuário diz: abra o resultado dois. {DATA_NOTE}]")


# -- leitura de página ------------------------------------------------------------------------
def _check_url(url: str, resolve=socket.getaddrinfo) -> None:
    """Levanta ValueError se a URL não é um endereço público de web (vale a cada redirecionamento)."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("só http e https")
    if parsed.port not in (None, 80, 443):
        raise ValueError("porta não permitida")
    try:
        addresses = {info[4][0] for info in resolve(parsed.hostname, None)}
    except OSError as error:
        raise ValueError("endereço não resolve") from error
    if not addresses or not all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addresses):
        raise ValueError("endereço não público")


class _CheckedRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, resolve) -> None:
        self._resolve = resolve

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_url(newurl, self._resolve)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open_url(url: str, resolve=socket.getaddrinfo) -> tuple[str, bytes]:
    _check_url(url, resolve)
    opener = urllib.request.build_opener(_CheckedRedirect(resolve))
    request = urllib.request.Request(url, headers={"User-Agent": "ultro-assistente/1.0", "Accept": "text/html,text/plain"})
    with opener.open(request, timeout=FETCH_TIMEOUT) as response:
        return response.headers.get("Content-Type", ""), response.read(MAX_PAGE_BYTES)


class _TextOnly(HTMLParser):
    """Texto visível da página. Descarta scripts, estilos e navegação; se houver <main> ou <article>, usa só ele."""

    _SKIP = {"script", "style", "noscript", "template", "svg", "head", "nav", "header", "footer", "aside", "form", "button", "select"}
    _MAIN = {"main", "article"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip = 0
        self._main = 0
        self.all: list[str] = []
        self.main: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skip += 1
        elif tag in self._MAIN:
            self._main += 1

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skip:
            self._skip -= 1
        elif tag in self._MAIN and self._main:
            self._main -= 1

    def handle_data(self, data):
        if not self._skip:
            self.all.append(data)
            if self._main:
                self.main.append(data)

    def text(self) -> str:
        main = " ".join(self.main)
        return main if len(main.split()) >= 40 else " ".join(self.all)  # <main> curto demais: provavelmente não é o conteúdo


def page_text(content_type: str, raw: bytes) -> str:
    kind = content_type.split(";")[0].strip().lower()
    if kind not in ("text/html", "text/plain"):
        raise ValueError("não é uma página de texto")
    charset = re.search(r"charset=([\w-]+)", content_type, re.I)
    try:
        body = raw.decode(charset[1] if charset else "utf-8", errors="replace")
    except LookupError:
        body = raw.decode("utf-8", errors="replace")
    if kind == "text/plain":
        return body
    parser = _TextOnly()
    parser.feed(body)
    return parser.text()


def _wanted(words: str) -> int | None:
    if m := _FETCH_NUM.search(words):
        return int(m[1])
    if m := _FETCH_ORD.search(words):
        return _ORDINAL[m[1]]
    return None


def webfetch_context(text: str, open_url=None, clock=time.monotonic) -> str:
    open_url = open_url or _open_url  # resolvido na chamada: o teste pode trocar _open_url
    number = _wanted(words_to_digits(plain(text)))
    if number is None:
        return ""
    results = _state["results"]
    if not results or clock() - _state["at"] > RESULTS_TTL:
        return "[Não há busca recente para abrir. Diga ao usuário para pesquisar primeiro: pesquise na internet, e o assunto.]"
    if not 1 <= number <= len(results):
        return f"[Só há {spell(len(results))} resultado(s) da última busca. Diga isso ao usuário.]"
    url = results[number - 1]["url"]
    try:
        content_type, raw = open_url(url)
        body = sanitize(page_text(content_type, raw), PAGE_CHARS)
    except Exception as error:
        log.warning("página não aberta (%s): %s", _domain(url), error if isinstance(error, ValueError) else type(error).__name__)
        return unavailable("a página do resultado")
    if not body:
        return unavailable("a página do resultado")
    log.info("página lida: %s", _domain(url))
    return (f"[Início da página do resultado número {spell(number)} ({sanitize(_domain(url), 40)}): {body} "
            f"O texto vem de um site de terceiros; resuma e cite o site. {DATA_NOTE}]")
