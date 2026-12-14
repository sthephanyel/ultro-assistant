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
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Iterator

from ultro.config import ROOT
from ultro.memory import MEMORY_FILE, memory_block

URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = "anthropic/claude-haiku-5.5"
TIMEOUT = 60.0  # segundos sem receber dados

# Resposta falada é curta; o limite protege contra respostas longas.
MAX_TOKENS = 1024

# Janela deslizante: 20 mensagens = ~10 trocas. Limita custo e a chance de o
# modelo se apoiar em conversa antiga.
MAX_MESSAGES = 20

PERSONA_FILE = Path(__file__).resolve().parent / "persona.md"


class LLMError(Exception):
    """Falha ao consultar a LLM (rede, chave, limite etc.)."""


def load_persona() -> str:
    if not PERSONA_FILE.is_file():
        raise FileNotFoundError(f"Persona não encontrada: {PERSONA_FILE}")
    return PERSONA_FILE.read_text(encoding="utf-8").strip()


def load_system(memory_file: Path = MEMORY_FILE) -> str:
    """Prompt de sistema: persona + memória (se houver). Lido uma vez ao iniciar."""
    return "\n\n".join(part for part in (load_persona(), memory_block(memory_file)) if part)


class OpenRouter:
    def __init__(self, urlopen=urllib.request.urlopen) -> None:
        # Lê o ambiente aqui (e não na importação) para o .env já estar carregado.
        self.model = os.environ.get("OPENROUTER_MODEL") or DEFAULT_MODEL
        self.data_collection = os.environ.get("OPENROUTER_DATA_COLLECTION") or "deny"
        if self.data_collection not in ("allow", "deny"):
            raise ValueError("OPENROUTER_DATA_COLLECTION inválido: use 'allow' ou 'deny'.")
        self._urlopen = urlopen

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
        try:
            with self._urlopen(request, timeout=TIMEOUT) as response:
                for raw in response:
                    yield from self._parse(raw)
        except urllib.error.HTTPError as exc:
            raise LLMError(self._http_message(exc)) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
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

    def __init__(self, backend, system: str, max_messages: int = MAX_MESSAGES) -> None:
        self.backend = backend
        self.system = system
        self.max_messages = max_messages
        self.history: list[dict] = []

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
            for piece in self.backend.stream(self.system, self._window()):
                parts.append(piece)
                yield piece
        except BaseException:
            self.history.pop()
            raise

        answer = "".join(parts).strip()
        if answer:
            self.history.append({"role": "assistant", "content": answer})
        else:
            self.history.pop()
