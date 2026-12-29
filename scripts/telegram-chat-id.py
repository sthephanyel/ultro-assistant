#!/usr/bin/env python3
"""Descobre o TELEGRAM_CHAT_ID: mande /start ao seu bot e rode este script.

Lê TELEGRAM_BOT_TOKEN do .env (ou do terminal). Imprime só o número e o tipo do chat: nunca o token, o nome nem o texto das
mensagens. Só consulta (getUpdates); não envia nada.
"""

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import os  # noqa: E402

from ultro.core.config import load_env  # noqa: E402


def chats(payload: dict) -> dict[int, str]:
    """{chat_id: tipo} dos chats que falaram com o bot."""
    found = {}
    for update in payload.get("result") or []:
        chat = (update.get("message") or update.get("channel_post") or {}).get("chat") or {}
        if isinstance(chat.get("id"), int):
            found[chat["id"]] = str(chat.get("type", "?"))
    return found


def main() -> int:
    load_env()
    token = (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    if not token:
        print("Defina TELEGRAM_BOT_TOKEN no .env primeiro.", file=sys.stderr)
        return 1
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/getUpdates", timeout=10) as response:
            payload = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        print(f"O Telegram recusou (erro {exc.code}). Confira o token.", file=sys.stderr)
        return 1
    except (urllib.error.URLError, OSError, ValueError):
        print("Não consegui falar com o Telegram.", file=sys.stderr)
        return 1
    found = chats(payload)
    if not found:
        print("Nenhum chat ainda. Abra o seu bot no Telegram, mande /start e rode de novo.")
        return 1
    for chat_id, kind in found.items():
        print(f"TELEGRAM_CHAT_ID={chat_id}   (tipo: {kind}; o seu chat privado é o do tipo 'private')")
    return 0


if __name__ == "__main__":
    sys.exit(main())
