"""Ultro: assistente de voz local.

    microfone -> transcrição (Sherpa-ONNX) -> LLM (OpenRouter) -> voz (Piper)

Uso (da raiz do projeto, com o ambiente virtual ativo):
    python main.py              # conversa por voz
    python main.py --sem-voz    # responde só em texto
    python main.py --sem-ia     # só transcreve (testa microfone e reconhecimento)
    python main.py --check      # confere o ambiente e sai
"""

from __future__ import annotations

import argparse
import logging
import sys
import threading
import time

from ultro import config

config.load_env()  # .env -> ambiente, antes de qualquer módulo ler variáveis

import numpy as np  # noqa: E402
import sounddevice as sd  # noqa: E402

from ultro import check  # noqa: E402
from ultro.audio import asr  # noqa: E402
from ultro.audio.tts import Voice, create_voice  # noqa: E402
from ultro import log as ultro_log  # noqa: E402
from ultro import tools  # noqa: E402
from ultro.commands import Commands  # noqa: E402
from ultro.llm import Chat, LLMError, OpenRouter, load_system  # noqa: E402

CHANNELS = 1
BLOCK_SIZE = asr.SAMPLE_RATE // 10  # blocos de 100 ms
log = logging.getLogger("ultro.main")
THINKING = "[pensando...]"
LISTENING = "[ouvindo]"
GREETING = "Às ordens, senhor. Pode falar."  # também testa a voz logo ao iniciar


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Assistente de voz local.")
    parser.add_argument("--sem-ia", action="store_true", help="só transcreve: sem LLM e sem voz")
    parser.add_argument("--sem-voz", action="store_true", help="responde só em texto")
    parser.add_argument("--check", action="store_true", help="confere o ambiente e sai")
    return parser.parse_args()


def load_voice() -> Voice | None:
    """Carrega a voz; sem o modelo, segue só com texto (com aviso)."""
    try:
        return create_voice()
    except FileNotFoundError as exc:
        print(f"[aviso] Voz indisponível, seguindo só com texto.\n{exc}\n", file=sys.stderr)
        return None


def show_listening() -> None:
    """Avisa que o microfone está aberto. O `Parcial:` seguinte sobrescreve esta linha."""
    print(LISTENING, end="", flush=True)


def speak_reply(chat: Chat | None, voice: Voice | None, text: str) -> None:
    """Imprime a resposta em streaming e a fala. Se `chat` é None, só fala `text`."""
    pieces = chat.reply(text) if chat else iter([text])

    def clear_thinking() -> None:
        print("\r" + " " * 40 + "\rUltro: ", end="", flush=True)

    def echo():
        waiting = chat is not None  # a saudação não passa pela LLM: sem "pensando"
        for piece in pieces:
            if waiting:
                clear_thinking()
                waiting = False
            print(piece, end="", flush=True)
            yield piece

    print(f"Ultro: {THINKING if chat else ''}", end="", flush=True)
    try:
        if voice:
            voice.say(echo())  # bloqueia até terminar de falar
        else:
            for _ in echo():
                pass
    except LLMError as exc:
        clear_thinking()
        print(f"\n[erro] Falha ao consultar a LLM: {exc}", file=sys.stderr)
    print("\n")


def run(use_ai: bool, use_voice: bool) -> None:
    log_path = ultro_log.setup()
    log.info("iniciando (ia=%s voz=%s)", use_ai, use_voice)
    print(f"Log de diagnóstico: {log_path}")
    print("Carregando modelo de reconhecimento...")
    recognizer = asr.create_recognizer()
    stream = asr.create_stream(recognizer)

    chat = Chat(OpenRouter(), load_system(), context_for=tools.context_for) if use_ai else None
    commands = Commands() if use_ai else None  # timers, tarefas e confirmações: tratados antes da LLM
    voice = load_voice() if use_ai and use_voice else None

    # Ligado enquanto o Ultro responde/fala. Nesse tempo o microfone continua
    # sendo lido, mas o áudio é descartado (evita transcrever a própria voz).
    busy = threading.Event()

    def respond(chat_: Chat | None, text: str) -> None:
        started = time.monotonic()
        try:
            speak_reply(chat_, voice, text)
        except Exception as exc:  # falha aqui não pode travar o microfone
            log.exception("erro ao responder")
            print(f"\n[erro] {type(exc).__name__}: {exc}", file=sys.stderr)
        finally:
            log.info("resposta encerrada após %.1f s (microfone liberado)", time.monotonic() - started)
            busy.clear()

    def start_reply(chat_: Chat | None, text: str) -> None:
        busy.set()
        threading.Thread(target=respond, args=(chat_, text), daemon=True).start()

    print("\nModelo carregado.")
    if not use_ai:
        print("Modo --sem-ia: somente transcrição.")
    print("Fale ao microfone. Ctrl+C encerra.\n")
    if voice:
        start_reply(None, GREETING)  # o [ouvindo] aparece quando a saudação terminar
    else:
        show_listening()

    last_partial = ""
    was_busy = False

    try:
        with sd.InputStream(
            samplerate=asr.SAMPLE_RATE, channels=CHANNELS, dtype="float32", blocksize=BLOCK_SIZE
        ) as microphone:
            while True:
                audio, _ = microphone.read(BLOCK_SIZE)

                if busy.is_set():
                    was_busy = True
                    continue
                if commands and not last_partial and (alert := commands.next_announcement()):
                    start_reply(None, alert)  # timer vencido: fala só com o Ultro livre e sem você falando
                    continue
                if was_busy:  # resposta terminou: recomeça o reconhecimento do zero
                    recognizer.reset(stream)
                    last_partial, was_busy = "", False
                    show_listening()

                stream.accept_waveform(asr.SAMPLE_RATE, np.asarray(audio, dtype=np.float32).reshape(-1))
                while recognizer.is_ready(stream):
                    recognizer.decode_stream(stream)

                text = recognizer.get_result(stream)  # str, sem espaços nas pontas
                if text and text != last_partial:
                    print(f"\rParcial: {text:<100}", end="", flush=True)
                    last_partial = text

                if recognizer.is_endpoint(stream):  # silêncio: a frase terminou
                    if last_partial:
                        print()
                    if text:
                        print(f"Final: {text}\n")
                    recognizer.reset(stream)
                    last_partial = ""
                    if text and chat:
                        # comando local (timer, tarefa, confirmação) ou conversa com a LLM
                        spoken = commands.handle(text)
                        if spoken is not None:
                            start_reply(None, spoken)
                        else:
                            start_reply(chat, text)
                    elif text:  # sem IA: já pode ouvir a próxima frase
                        show_listening()
    except KeyboardInterrupt:
        print("\n\nEncerrando...")
    except sd.PortAudioError as exc:
        print(f"\nErro ao acessar o microfone: {exc}", file=sys.stderr)
        raise


if __name__ == "__main__":
    args = parse_args()
    if args.check:
        sys.exit(check.run(use_ai=not args.sem_ia, use_voice=not args.sem_voz))
    run(use_ai=not args.sem_ia, use_voice=not args.sem_voz)
