"""Conversa com a LLM pelo OpenRouter (API compatível com a da OpenAI).

- `OpenRouter` faz a chamada HTTP com streaming (só biblioteca padrão).
- `Chat` guarda o histórico em janela deslizante e devolve a resposta aos pedaços.

Variáveis de ambiente:
  OPENROUTER_API_KEY            obrigatória
  OPENROUTER_MODEL              opcional (padrão: anthropic/claude-haiku-5.5)
  OPENROUTER_DATA_COLLECTION    opcional: "deny" (padrão) só usa provedores que não
                                guardam nem treinam com seus dados; modelos gratuitos
                                costumam exigir "allow"
"""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Iterator

from ultro.actions.abilities import abilities_prompt
from ultro.core.config import ROOT
from ultro.chat.memory import MEMORY_FILE, memory_block
from ultro.core.redact import redact

URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = "anthropic/claude-haiku-5.5"
# Prazo para o PRIMEIRO texto da resposta, medido com relógio monotônico. Os
# keep-alives do OpenRouter (": OPENROUTER PROCESSING") não o zeram: modelo em
# fila ou que "pensa" demais estoura o prazo em vez de travar o microfone.
# Também é o tempo máximo de silêncio do socket.
FIRST_TOKEN_TIMEOUT = 20.0

# Resposta falada é curta; o limite protege contra respostas longas.
MAX_TOKENS = 1024

# Janela deslizante: 20 mensagens = ~10 trocas. Limita custo e a chance de o
# modelo se apoiar em conversa antiga.
MAX_MESSAGES = 20

log = logging.getLogger("ultro.llm")

PERSONA_FILE = Path(__file__).resolve().parent.parent / "core" / "persona.md"
SYSTEM_MARK = "[sistema]"  # abre as respostas que o código falou (ver Chat.remember)


class LLMError(Exception):
    """Falha ao consultar a LLM (rede, chave, limite etc.)."""


def load_persona() -> str:
    if not PERSONA_FILE.is_file():
        raise FileNotFoundError(f"Persona não encontrada: {PERSONA_FILE}")
    return PERSONA_FILE.read_text(encoding="utf-8").strip()


def load_system(memory_file: Path = MEMORY_FILE) -> str:
    """Prompt de sistema: persona + capacidades + memória (se houver). Lido uma vez ao iniciar."""
    return "\n\n".join(part for part in (load_persona(), abilities_prompt(), memory_block(memory_file)) if part)


class OpenRouter:
    def __init__(self, urlopen=urllib.request.urlopen, clock=time.monotonic) -> None:
        # Lê o ambiente aqui (e não na importação) para o .env já estar carregado.
        self.model = os.environ.get("OPENROUTER_MODEL") or DEFAULT_MODEL
        self.data_collection = os.environ.get("OPENROUTER_DATA_COLLECTION") or "deny"
        if self.data_collection not in ("allow", "deny"):
            raise ValueError("OPENROUTER_DATA_COLLECTION inválido: use 'allow' ou 'deny'.")
        self._urlopen = urlopen
        self._clock = clock

    def stream(self, system: str, messages: list[dict]) -> Iterator[str]:
        """Devolve o texto da resposta, aos pedaços."""
        key = os.environ.get("OPENROUTER_API_KEY")
        if not key:
            raise LLMError("Chave ausente. Defina OPENROUTER_API_KEY (no .env ou no terminal).")

        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, *messages],
            "stream": True,
            "max_tokens": MAX_TOKENS,
            "provider": {"data_collection": self.data_collection},
        }
        request = urllib.request.Request(
            URL,
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
                "Accept": "text/event-stream",
                "User-Agent": "ultro-assistente/1.0",
            },
            method="POST",
        )
        log.info("pedido enviado: modelo=%s mensagens=%d chars=%d", self.model, len(messages), len(json.dumps(body)))
        started = self._clock()
        first_at = None  # instante do primeiro texto
        keepalives = chars = 0
        try:
            with self._urlopen(request, timeout=FIRST_TOKEN_TIMEOUT) as response:
                for raw in response:
                    if raw.startswith(b":"):
                        keepalives += 1
                    for piece in self._parse(raw):
                        if first_at is None:
                            first_at = self._clock()
                            log.info("primeiro texto após %.1f s (keep-alives: %d)", first_at - started, keepalives)
                        chars += len(piece)
                        yield piece
                    if first_at is None and self._clock() - started > FIRST_TOKEN_TIMEOUT:
                        raise LLMError(
                            f"o modelo não respondeu em {FIRST_TOKEN_TIMEOUT:.0f} s "
                            f"(keep-alives recebidos: {keepalives}); tente outro OPENROUTER_MODEL"
                        )
            log.info("resposta completa: %d chars em %.1f s", chars, self._clock() - started)
        except LLMError as exc:
            log.warning("falha após %.1f s: %s", self._clock() - started, exc)
            raise
        except urllib.error.HTTPError as exc:
            message = self._http_message(exc)
            log.warning("falha após %.1f s: %s", self._clock() - started, message)
            raise LLMError(message) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            log.warning("falha de rede após %.1f s: %r", self._clock() - started, exc)
            if first_at is None and "timed out" in str(exc):
                raise LLMError(f"o modelo não respondeu em {FIRST_TOKEN_TIMEOUT:.0f} s (sem dados no socket)") from exc
            raise LLMError(f"falha de rede ao falar com o OpenRouter: {exc}") from exc

    @staticmethod
    def _parse(raw: bytes) -> Iterator[str]:
        """Uma linha do stream SSE -> pedaços de texto."""
        line = raw.decode("utf-8", errors="replace").strip()
        if not line.startswith("data:"):
            return  # linha vazia ou keep-alive (": OPENROUTER PROCESSING")
        payload = line[5:].strip()
        if payload == "[DONE]":
            return
        try:
            data = json.loads(payload)
        except json.JSONDecodeError:
            return
        if data.get("error"):  # erro no meio do stream
            error = data["error"]
            raise LLMError(error.get("message", str(error)) if isinstance(error, dict) else str(error))
        for choice in data.get("choices") or []:
            text = (choice.get("delta") or {}).get("content")
            if text:
                yield text

    @staticmethod
    def _http_message(exc: urllib.error.HTTPError) -> str:
        try:
            detail = json.loads(exc.read().decode("utf-8", errors="replace"))["error"]["message"]
        except Exception:
            detail = exc.reason or ""
        hint = {
            401: "chave inválida ou ausente",
            402: "créditos insuficientes",
            429: "limite de requisições atingido",
        }.get(exc.code, "")
        return f"OpenRouter HTTP {exc.code}" + (f" ({hint})" if hint else "") + (f": {detail}" if detail else "")


class Chat:
    """Conversa com janela deslizante sobre um backend com `stream(system, messages)`."""

    def __init__(
        self,
        backend,
        system: str,
        max_messages: int = MAX_MESSAGES,
        context_for: Callable[[str], str] | None = None,
    ) -> None:
        self.backend = backend
        self.system = system
        self.max_messages = max_messages
        # Dados externos por fala (ex.: clima). Vão só nesta chamada: nunca no
        # histórico nem no prompt de sistema, para o prefixo continuar estável.
        self.context_for = context_for
        self.history: list[dict] = []

    def remember(self, user_text: str, spoken: str) -> None:
        """Guarda uma troca resolvida pelo código (timer, tarefa, comando, confirmação), sem passar pela LLM.

        Sem isto o modelo não sabe o que acabou de acontecer ("qual foi o aviso?" depois de um comando). A resposta entra
        marcada com [sistema], para ele distinguir do que ele mesmo disse (ver persona.md), e sem segredos.
        """
        if self.history and self.history[-1]["role"] == "user":
            return  # uma resposta da LLM está em andamento: não quebrar a alternância usuário/assistente
        self.history.append({"role": "user", "content": user_text})
        self.history.append({"role": "assistant", "content": f"{SYSTEM_MARK} {redact(spoken)}"})

    def last_reply(self) -> str:
        """A última coisa que o Ultro falou (para "manda isso no Telegram"), sem a marca interna."""
        for message in reversed(self.history):
            if message["role"] == "assistant":
                return message["content"].removeprefix(SYSTEM_MARK).strip()
        return ""

    def _window(self) -> list[dict]:
        """Últimas mensagens, sempre começando por uma fala do usuário."""
        window = self.history[-self.max_messages:]
        while window and window[0]["role"] != "user":
            window = window[1:]
        return window

    def reply(self, user_text: str) -> Iterator[str]:
        """Envia a fala e devolve a resposta em streaming.

        O turno só entra no histórico se a resposta vier completa. Se falhar (ou
        vier vazia), ele é descartado e o erro sobe, para a alternância
        usuário/assistente continuar válida na próxima fala.
        """
        self.history.append({"role": "user", "content": user_text})
        parts: list[str] = []
        try:
            window = self._window()
            extra = self.context_for(user_text) if self.context_for else ""
            if extra:
                window = window[:-1] + [{"role": "user", "content": f"{user_text}\n\n{extra}"}]
            for piece in self.backend.stream(self.system, window):
                parts.append(piece)
                yield piece
        except GeneratorExit:
            # fechada no meio (o usuário interrompeu a fala): guarda o que já veio, para ele poder dizer "continua".
            # Sem texto nenhum, descarta o turno como nas falhas.
            partial = "".join(parts).strip()
            if partial:
                self.history.append({"role": "assistant", "content": partial})
            else:
                self.history.pop()
            raise
        except BaseException:
            self.history.pop()
            raise

        answer = "".join(parts).strip()
        if answer:
            self.history.append({"role": "assistant", "content": answer})
        else:
            self.history.pop()
