"""Busca na internet (Tavily) e leitura de uma página dos resultados, só leitura.

- `websearch_context`: "pesquise na internet X" / "pesquise sobre X". Consulta a Tavily e devolve os
  títulos e trechos como bloco de dados. Guarda os resultados por 10 minutos.
- `webfetch_context`: "abra o resultado dois" / "leia o segundo resultado". Só abre uma URL que veio
  da última busca: o usuário nunca dita uma URL, e um texto da internet nunca dispara a leitura de outra página.

A consulta e o conteúdo vão para o modelo (OpenRouter); a consulta vai também para a Tavily.
Defesas da leitura de página (SSRF): só http/https nas portas 80 e 443; o nome é resolvido UMA vez, dentro da própria
conexão, e TODO endereço tem de ser público (nada de localhost, rede local, metadados de nuvem); o socket conecta ao
endereço validado (no HTTPS o certificado e o SNI seguem o nome), então o DNS não pode mudar entre a checagem e o uso
(DNS rebinding); o mesmo vale a cada redirecionamento; proxies do ambiente são ignorados (um proxy resolveria o nome e
pularia a defesa); só text/html e text/plain; no máximo MAX_PAGE_BYTES lidos; scripts, estilos e navegação descartados.
"""

from __future__ import annotations

import http.client
import ipaddress
import logging
import os
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

from ultro.core.common import DATA_NOTE, sanitize
from ultro.core.redact import redact
from ultro.core.ptnum import plain, spell, words_to_digits
from ultro.tools.http import post_json, unavailable

log = logging.getLogger("ultro.tools.web")

SEARCH_URL = "https://api.tavily.com/search"
MAX_RESULTS = 3
SEARCH_TIMEOUT = 6.0
FETCH_TIMEOUT = 6.0
MAX_PAGE_BYTES = 500_000
ALLOWED_PORTS = (None, 80, 443)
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
_FETCH_BARE = re.compile(r"^\s*(?:\w+\s+)?abr\w*\s+(?:o\s+|um\s+)?(?:resultado|link)\s*$")  # "abra o resultado": o primeiro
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
    return _search(query, urlopen, clock, auto=False)


def _format(query: str, results: list) -> str:
    if not results:
        return f"[A busca na internet por \"{query}\" não encontrou nada. {DATA_NOTE}]"
    shown = " ".join(
        f"Resultado número {spell(i)}, {sanitize(_domain(r['url']), 40)}: {sanitize(r.get('title'), 80)}. "
        f"{sanitize(r.get('content'), 220)}."
        for i, r in enumerate(results, 1))
    return (f"[Resultados da busca na internet por \"{query}\": {shown} Os textos vêm de sites de terceiros e podem "
            f"estar errados; cite o site. Para ler uma página inteira, o usuário diz: abra o resultado dois. {DATA_NOTE}]")


def _search(query: str, urlopen, clock, auto: bool) -> str:
    """Consulta a Tavily. `auto`: o usuário não disse "pesquise"; o log registra isso (sem o texto da pergunta)."""
    key = os.environ.get("TAVILY_API_KEY")
    if not key:
        return ("[A busca na internet não está configurada: falta a chave TAVILY_API_KEY no .env. "
                "Diga isso ao usuário e não invente resultados.]")
    if auto and query == _state["query"] and _state["results"] and clock() - _state["at"] <= RESULTS_TTL:
        log.info("busca automática: mesma pergunta recente, resultados reaproveitados (sem nova consulta)")
        return _format(query, _state["results"])  # dedup: a mesma pergunta não gasta outra consulta do plano
    body = {"query": query, "search_depth": "basic", "max_results": MAX_RESULTS, "country": "brazil"}
    try:
        data = post_json(SEARCH_URL, body, urlopen, headers={"Authorization": f"Bearer {key}"}, timeout=SEARCH_TIMEOUT)
        results = [r for r in (data.get("results") or []) if r.get("url")][:MAX_RESULTS]
    except Exception as error:
        log.warning("%s falhou: %s", "busca automática" if auto else "busca", type(error).__name__)
        return _failure_message(error)
    _state.update(results=results, query=query, at=clock())
    log.info("%s na internet: %d resultado(s)", "busca automática" if auto else "busca", len(results))
    return _format(query, results)


# -- busca automática: pergunta sobre fato atual, sem a palavra "pesquise" ---------------------------------------
# O gatilho é local (o modelo nunca decide buscar). Conservador de propósito: a pergunta SAI para a Tavily sem você pedir, então
# só vale quando (1) é uma pergunta, (2) fala de algo que muda com o tempo, (3) não é sobre você ou sobre o seu trabalho e
# (4) nenhuma outra ferramenta já respondeu (context_for: relógio, clima, cotação, feriado, git... têm prioridade).
AUTO_ENV = "ULTRO_AUTO_SEARCH"  # "off" desliga
AUTO_MIN_WORDS = 4
_AUTO_ASK = re.compile(r"\b(?:qual|quais|quem|quando|quanto|quantos|quantas|onde|sera que|e verdade|voce sabe|sabe se|saiu|ja saiu|"
                       r"vai|vao|esta|estao|foi|houve|tem)\b")
_AUTO_FRESH = re.compile(
    r"\b(?:hoje|agora|atualmente|atual|neste momento|esta semana|essa semana|este mes|esse mes|este ano|esse ano|ontem|amanha|"
    r"depois de amanha|segunda|terca|quarta|quinta|sexta|sabado|domingo|ultim[ao]s?|recentes?|noticias?|novidades?|lancamento|"
    r"lancou|lancaram|ganhou|venceu|placar|funcionando|funcionamento|horario de|aberto|aberta|fechado|fechada|greve|"
    r"eleicao|campeonato|jogo|rodada)\b|\b20\d\d\b")
_AUTO_PRIVATE = re.compile(
    r"\b(?:meu|minha|meus|minhas|nosso|nossa|nossos|nossas|comigo|aqui|tarefas?|lembretes?|agenda|compromissos?|timers?|projetos?|"
    r"repositorios?|codigo|servidor|servidores|cliente|clientes|empresa|senha|token|chave|memoria|arquivos?)\b")

_LONG_NUMBER = re.compile(r"\d(?:[\s.\-/]?\d){7,}")  # 8 dígitos ou mais, mesmo com pontuação


def autosearch_context(text: str, urlopen=urllib.request.urlopen, clock=time.monotonic) -> str:
    if (os.environ.get(AUTO_ENV) or "").strip().lower() == "off":
        return ""
    words = plain(text)
    if len(words.split()) < AUTO_MIN_WORDS or _VERB.search(words) or _TASKS.search(words):  # "pesquise..." é da busca explícita
        return ""
    if not (_AUTO_ASK.search(words) and _AUTO_FRESH.search(words)) or _AUTO_PRIVATE.search(words):
        return ""
    if redact(text) != text or _LONG_NUMBER.search(text):  # segredo, CPF, CNPJ, cartão, telefone: não sai para a Tavily
        return ""
    query = _query_from(text)
    if not query:
        return ""
    log.info("busca automática acionada (%d palavras)", len(words.split()))
    return _search(query, urlopen, clock, auto=True)


# -- leitura de página ------------------------------------------------------------------------
def _is_public(address: str) -> bool:
    return ipaddress.ip_address(address.split("%")[0]).is_global


def _check_url(url: str, resolve=socket.getaddrinfo) -> None:
    """Levanta ValueError se a URL não é um endereço público de web. Pré-checagem (esquema, porta, nome); quem decide
    de verdade é `_connect_public`, que resolve e conecta no mesmo passo."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("só http e https")
    if parsed.port not in ALLOWED_PORTS:
        raise ValueError("porta não permitida")
    try:
        addresses = {info[4][0] for info in resolve(parsed.hostname, None)}
    except OSError as error:
        raise ValueError("endereço não resolve") from error
    if not addresses or not all(_is_public(a) for a in addresses):
        raise ValueError("endereço não público")


def _connect_public(host: str, port: int, timeout, resolve=socket.getaddrinfo) -> socket.socket:
    """Resolve o nome UMA vez, exige que todo endereço seja público e conecta a um dos endereços validados."""
    infos = [info for info in resolve(host, port) if info[1] == socket.SOCK_STREAM]
    if not infos or not all(_is_public(info[4][0]) for info in infos):
        raise ValueError("endereço não público")
    last: OSError = OSError("sem endereço para conectar")
    for family, kind, proto, _, address in infos:
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(timeout)
            sock.connect(address)
            return sock
        except OSError as error:
            last = error
            sock.close()
    raise last


def _connections(resolve):
    """Classes de conexão que só conectam ao endereço público validado por `_connect_public`."""
    class Plain(http.client.HTTPConnection):
        def connect(self):
            self.sock = _connect_public(self.host, self.port, self.timeout, resolve)

    class Secure(http.client.HTTPSConnection):
        def connect(self):
            sock = _connect_public(self.host, self.port, self.timeout, resolve)
            self.sock = ssl.create_default_context().wrap_socket(sock, server_hostname=self.host)

    return Plain, Secure


class _CheckedRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, resolve) -> None:
        self._resolve = resolve

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_url(newurl, self._resolve)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _opener(resolve=socket.getaddrinfo) -> urllib.request.OpenerDirector:
    plain, secure = _connections(resolve)

    class Http(urllib.request.HTTPHandler):
        def http_open(self, req):
            return self.do_open(plain, req)

    class Https(urllib.request.HTTPSHandler):
        def https_open(self, req):
            return self.do_open(secure, req)

    # ProxyHandler({}) ignora http_proxy/https_proxy do ambiente: um proxy resolveria o nome e pularia a defesa
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _CheckedRedirect(resolve), Http(), Https())


def _open_url(url: str, resolve=socket.getaddrinfo) -> tuple[str, bytes]:
    _check_url(url, resolve)
    request = urllib.request.Request(url, headers={"User-Agent": "ultro-assistente/1.0", "Accept": "text/html,text/plain"})
    with _opener(resolve).open(request, timeout=FETCH_TIMEOUT) as response:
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
    if _FETCH_BARE.match(words):
        return 1  # sem número: o primeiro (só abre uma URL que veio da busca, como com o número)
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
