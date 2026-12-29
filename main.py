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
import collections
import logging
import os
import sys
import threading
import time

from ultro.core import config

config.load_env()  # .env -> ambiente, antes de qualquer módulo ler variáveis

import numpy as np  # noqa: E402
import sounddevice as sd  # noqa: E402

from ultro.core import check  # noqa: E402
from ultro.chat import greetings  # noqa: E402
from ultro.voice import asr  # noqa: E402
from ultro.voice.tts import Voice, create_voice  # noqa: E402
from ultro.core import log as ultro_log  # noqa: E402
from ultro import tools  # noqa: E402
from ultro import overlay  # noqa: E402
from ultro.actions.agenda import Agenda  # noqa: E402
from ultro.actions.understand import Interpreter  # noqa: E402
from ultro.actions.commands import Commands  # noqa: E402
from ultro.core.db import Database  # noqa: E402
from ultro.notify import alerts  # noqa: E402
from ultro import notify  # noqa: E402
from ultro.voice import voiceid  # noqa: E402
from ultro.voice.wake import WakeWord  # noqa: E402
from ultro.voice.bargein import BargeIn  # noqa: E402
from ultro.overlay.levels import level_of  # noqa: E402
from ultro.chat.llm import Chat, LLMError, OpenRouter, load_system  # noqa: E402

CHANNELS = 1
BLOCK_SIZE = asr.SAMPLE_RATE // 10  # blocos de 100 ms
log = logging.getLogger("ultro.main")
THINKING = "[pensando...]"
LISTENING = "[ouvindo]"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Assistente de voz local.")
    parser.add_argument("--sem-ia", action="store_true", help="só transcreve: sem LLM e sem voz")
    parser.add_argument("--sem-voz", action="store_true", help="responde só em texto")
    parser.add_argument("--barra", action="store_true", help="mostra a barra de estado no topo da tela (ver docs/barra-e-painel.md)")
    parser.add_argument("--check", action="store_true", help="confere o ambiente e sai")
    return parser.parse_args()


def load_voice(on_level=None) -> Voice | None:
    """Carrega a voz; sem o modelo, segue só com texto (com aviso)."""
    try:
        return create_voice(on_level)
    except FileNotFoundError as exc:
        print(f"[aviso] Voz indisponível, seguindo só com texto.\n{exc}\n", file=sys.stderr)
        return None


bar: overlay.Overlay | overlay.NullOverlay = overlay.NullOverlay()  # run() troca pela real com --barra


def open_bar() -> overlay.Overlay | overlay.NullOverlay:
    """Abre a barra de estado; se o ambiente não permitir, avisa e segue sem ela."""
    try:
        return overlay.start()
    except overlay.OverlayUnavailable as exc:
        print(f"[aviso] Barra indisponível, seguindo sem ela: {exc}", file=sys.stderr)
        return overlay.NullOverlay()


def show_listening() -> None:
    """Avisa que o microfone está aberto. O `Parcial:` seguinte sobrescreve esta linha."""
    print(LISTENING, end="", flush=True)


def speak_reply(chat: Chat | None, voice: Voice | None, text: str, state: str = "speaking") -> None:
    """Imprime a resposta em streaming e a fala. Se `chat` é None, só fala `text`.

    `state` é o estado da barra enquanto fala ("alert" para aviso de timer).
    """
    pieces = chat.reply(text) if chat else iter([text])

    def clear_thinking() -> None:
        bar.state(state)
        print("\r" + " " * 40 + "\rUltro: ", end="", flush=True)

    def echo():
        waiting = chat is not None  # a saudação não passa pela LLM: sem "pensando"
        for piece in pieces:
            if waiting:
                clear_thinking()
                waiting = False
            print(piece, end="", flush=True)
            yield piece

    bar.state("thinking" if chat else state)
    print(f"Ultro: {THINKING if chat else ''}", end="", flush=True)
    try:
        if voice:
            voice.say(echo())  # bloqueia até terminar de falar
        else:
            for _ in echo():
                pass
    except LLMError as exc:
        clear_thinking()
        bar.state("error")
        print(f"\n[erro] Falha ao consultar a LLM: {exc}", file=sys.stderr)
    finally:
        close = getattr(pieces, "close", None)
        if close:
            close()  # interrompida no meio: fecha a conexão com a LLM e o Chat guarda só o que já veio
    print("\n")


def _flag(name: str) -> bool:
    """Opção ligada por padrão; só "off" desliga."""
    return (os.environ.get(name) or "").strip().lower() != "off"


def open_claude(commands: Commands):
    """Liga o extra do Claude Code se ULTRO_CLAUDE=on. Falha de configuração só avisa: o Ultro segue sem ele."""
    from ultro import claude as claude_extra

    try:
        jobs = claude_extra.from_env()
    except ValueError as exc:
        print(f"[aviso] {exc}", file=sys.stderr)
        return None
    if jobs is None:
        return None
    if not claude_extra.available():
        print("[aviso] ULTRO_CLAUDE=on, mas o comando claude não está no PATH: extra desligado.", file=sys.stderr)
        return None
    jobs.gate = commands.gate  # o pedido livre (a fala vira o prompt) só roda depois do "sim, pode ir"
    commands.extensions.append(jobs)
    print(f"Claude Code em segundo plano ligado: {len(jobs.requests)} pedido(s) em claude.txt. Chame por: {', '.join(jobs.names[:3])}...")
    return jobs


def enable_voice_id(commands: Commands) -> voiceid.VoiceID | None:
    """Liga o Voice ID na trava de confirmação se a voz foi cadastrada (python -m ultro.voice.voiceid enroll)."""
    vid = voiceid.VoiceID()
    if not vid.enrolled:
        return None
    commands.gate.speaker_check = vid.check
    print(f"Voice ID ligado: só a sua voz confirma ações (limiar {vid.threshold:.2f}).")
    if not voiceid.MODEL.is_file():
        print("[aviso] Modelo de voz ausente: toda confirmação será recusada. Rode ./scripts/download-models.sh voz-id", file=sys.stderr)
    return vid


def run(use_ai: bool, use_voice: bool, use_bar: bool = False) -> None:
    global bar
    log_path = ultro_log.setup()
    log.info("iniciando (ia=%s voz=%s)", use_ai, use_voice)
    print(f"Log de diagnóstico: {log_path}")
    print("Carregando modelo de reconhecimento...")
    recognizer = asr.create_recognizer()
    stream = asr.create_stream(recognizer)

    chat = Chat(OpenRouter(), load_system(), context_for=tools.context_for) if use_ai else None
    commands = None
    if use_ai:  # timers, agenda, tarefas e confirmações: tratados antes da LLM
        db = Database()
        notifier = notify.from_env(db)  # Telegram (opcional): "manda no Telegram", lembretes e alerta de erro
        interpret = Interpreter(chat.backend) if _flag("ULTRO_UNDERSTAND_AI") else None  # IA só refina a fala; ver understand.py
        commands = Commands(notifier=notifier, last_reply=chat.last_reply, interpret=interpret)
        commands.agenda = Agenda(commands.gate, db, interpret=interpret)
        commands.remind_by_message = _flag("ULTRO_TELEGRAM_REMINDERS")
        if _flag("ULTRO_TELEGRAM_ALERTS") and alerts.install(notifier):
            print("Alerta de erros por Telegram ligado.")
    claude_jobs = open_claude(commands) if commands else None  # extra opcional (ULTRO_CLAUDE=on): ver ultro/claude
    vid = enable_voice_id(commands) if commands else None
    wake = WakeWord.from_env() if chat else None  # ULTRO_WAKE_WORD: sem o nome, a frase é descartada aqui, sem ir à LLM
    if wake:
        print(f"Palavra de ativação ligada: diga {wake.primary} antes do pedido (apelidos: {', '.join(wake.aliases)}).")
    try:
        barge = BargeIn.from_env()
    except ValueError as exc:
        print(f"[aviso] {exc}", file=sys.stderr)
        barge = BargeIn(False)
    if use_bar:
        bar = open_bar()
    if claude_jobs:
        def show_claude(*_):  # a faísca fica acesa com tarefa rodando OU conversa aberta
            bar.job(claude_jobs.runner.running() or claude_jobs.conversing)

        claude_jobs.runner.on_change = show_claude  # a barra mostra a faísca do Claude enquanto a tarefa roda
        claude_jobs.on_mode = show_claude
        claude_jobs.runner.on_activity = bar.activity  # e, no painel, o que ele está executando
    voice = load_voice(bar.level) if use_ai and use_voice else None
    barge_on = barge.enabled and voice is not None
    if barge_on:
        print("Interrupção por voz ligada (fone de ouvido): fale por cima e o Ultro para. NÃO use com alto-falante.")

    # Ligado enquanto o Ultro responde/fala. Nesse tempo o microfone continua
    # sendo lido, mas o áudio é descartado (evita transcrever a própria voz).
    busy = threading.Event()

    def respond(chat_: Chat | None, text: str, state: str = "speaking") -> None:
        started = time.monotonic()
        try:
            speak_reply(chat_, voice, text, state)
        except Exception as exc:  # falha aqui não pode travar o microfone
            log.exception("erro ao responder")
            bar.state("error")
            print(f"\n[erro] {type(exc).__name__}: {exc}", file=sys.stderr)
        finally:
            log.info("resposta encerrada após %.1f s (microfone liberado)", time.monotonic() - started)
            if wake:
                wake.reply_finished()  # abre a janela em que não precisa chamar o Ultro de novo
            busy.clear()

    def start_reply(chat_: Chat | None, text: str, state: str = "speaking") -> None:
        busy.set()
        threading.Thread(target=respond, args=(chat_, text, state), daemon=True).start()

    print("\nModelo carregado.")
    if not use_ai:
        print("Modo --sem-ia: somente transcrição.")
    print("Fale ao microfone. Ctrl+C encerra.\n")
    if voice:
        start_reply(None, greetings.pick())  # também testa a voz logo ao iniciar; o [ouvindo] aparece quando a saudação terminar
    else:
        show_listening()

    last_partial = ""
    was_busy = False
    interrupted = False  # o usuário falou por cima da resposta (só com ULTRO_BARGE_IN=fone)
    # áudio da frase em curso (até ~20 s): o Voice ID compara o "sim" com a sua voz. Zera junto com o reconhecedor.
    utterance: collections.deque = collections.deque(maxlen=voiceid.MAX_SECONDS * 10)
    bar_mode = None  # estado de repouso já enviado à barra (None = reenviar)

    try:
        with sd.InputStream(
            samplerate=asr.SAMPLE_RATE, channels=CHANNELS, dtype="float32", blocksize=BLOCK_SIZE
        ) as microphone:
            while True:
                audio, _ = microphone.read(BLOCK_SIZE)

                if busy.is_set():
                    was_busy, bar_mode = True, None
                    if barge_on and (interrupted or voice.speaking.is_set()):
                        # fone: o reconhecedor segue ouvindo enquanto o Ultro fala, para o usuário poder interrompê-lo
                        block = np.asarray(audio, dtype=np.float32).reshape(-1)
                        utterance.append(block.copy())
                        stream.accept_waveform(asr.SAMPLE_RATE, block)
                        while recognizer.is_ready(stream):
                            recognizer.decode_stream(stream)
                        if not interrupted:
                            heard_now = recognizer.get_result(stream)
                            # decide ANTES de olhar o fim da frase: uma frase curta ("que dia é hoje") só chega inteira
                            # no endpoint, e descartá-lo sem olhar perderia justamente o pedido de quem interrompeu
                            if barge.heard(heard_now, voice.recent_said()):
                                if vid and vid.check(np.concatenate(utterance)) == voiceid.OTHER:
                                    log.info("interrupção recusada: a voz não é a do dono")
                                    recognizer.reset(stream)
                                    utterance.clear()
                                else:
                                    interrupted = True
                                    log.info("interrompido pelo usuário: %r", heard_now)
                                    voice.stop()
                                    if wake:
                                        wake.reply_finished()  # o que vem a seguir é continuação da conversa: sem o nome
                                    print("\n(interrompido)")
                            elif recognizer.is_endpoint(stream):  # pausa sem interromper: descarta, como no fluxo normal
                                recognizer.reset(stream)
                                utterance.clear()
                    continue
                # confirmação pendente (dentro do prazo) = azul pulsando; senão, ouvindo
                mode = "confirming" if commands and commands.gate.live() else "listening"
                if mode != bar_mode:
                    bar.state(mode)
                    bar_mode = mode
                bar.level(level_of(audio))  # o microfone aparece na barra enquanto você fala
                if commands and not last_partial and (notice := commands.next_notice()):
                    start_reply(None, notice[0], notice[1])  # timer vencido ou fim de tarefa: só com o Ultro livre e sem você falando
                    continue
                if was_busy and interrupted:  # o que o usuário já falou por cima É o começo do pedido: não zera
                    interrupted = was_busy = False
                    last_partial = ""
                elif was_busy:  # resposta terminou: recomeça o reconhecimento do zero
                    recognizer.reset(stream)
                    utterance.clear()
                    last_partial, was_busy = "", False
                    show_listening()

                block = np.asarray(audio, dtype=np.float32).reshape(-1)
                utterance.append(block.copy())
                stream.accept_waveform(asr.SAMPLE_RATE, block)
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
                    heard = np.concatenate(utterance) if utterance else None
                    utterance.clear()
                    last_partial = ""
                    request = text
                    if request and chat and wake:
                        request = wake.accept(request, pending=commands.gate.live() or commands.listening)
                        if request is None:
                            print("(ignorado: não chamou o Ultro)\n")
                            log.info("frase descartada: sem a palavra de ativação")
                        elif not request:  # só o nome
                            start_reply(None, "Estou ouvindo.")
                            request = None
                    if request and chat:
                        # comando local (timer, tarefa, confirmação) ou conversa com a LLM
                        spoken = commands.handle(request, heard)
                        if spoken is not None:
                            if not commands.private:  # resposta de extra (conteúdo de tarefa) não vai à memória da conversa
                                chat.remember(request, spoken)  # a LLM passa a saber o que o código acabou de fazer
                            start_reply(None, spoken)
                        else:
                            start_reply(chat, request)
                    elif text and not chat:  # sem IA: já pode ouvir a próxima frase
                        show_listening()
    except KeyboardInterrupt:
        print("\n\nEncerrando...")
    except sd.PortAudioError as exc:
        print(f"\nErro ao acessar o microfone: {exc}", file=sys.stderr)
        raise
    finally:
        if commands:
            commands.close()  # tarefa do Claude em andamento é encerrada junto com o Ultro
        bar.close()


if __name__ == "__main__":
    args = parse_args()
    if args.check:
        sys.exit(check.run(use_ai=not args.sem_ia, use_voice=not args.sem_voz, use_bar=args.barra))
    run(use_ai=not args.sem_ia, use_voice=not args.sem_voz, use_bar=args.barra)
