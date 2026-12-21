"""Voz do assistente: TTS local (Piper pt-BR, voz "faber") via sherpa-onnx.

A resposta da LLM chega em pedaços. `SentenceSplitter` junta os pedaços em frases
e `Voice` sintetiza a frase N+1 enquanto a N toca, para a primeira fala sair sem
esperar a resposta inteira.

`Voice` recebe `synth` e `play` por parâmetro, então a lógica é testável sem
modelo nem placa de som. `create_voice()` monta a versão real.

Requer sherpa-onnx < 2: a 2.0 removeu o espeak-ng (usado pelo Piper) e a síntese
deixa de gerar áudio.
"""

from __future__ import annotations

import collections
import logging
import queue
import re
import sys
import threading
import time
from typing import Callable, Iterable

import numpy as np

from ultro.core.config import ROOT
from ultro.overlay.levels import envelope

log = logging.getLogger("ultro.tts")
VOICE_DIR = ROOT / "models" / "vits-piper-pt_BR-faber-medium-int8"

# Frases muito curtas ("Sim.") viram fala truncada: são juntadas à seguinte.
# Baixo de propósito: um mínimo maior atrasa a primeira fala.
MIN_SENTENCE_CHARS = 12

# Fim de frase: pontuação seguida de espaço, ou quebra de linha ("3.5" não corta).
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+|\n+")
_MARKDOWN = re.compile(r"[*_#`~]+")


def clean_for_speech(text: str) -> str:
    """Tira marcações que o TTS leria em voz alta e desfaz frase em CAIXA ALTA.

    Modelos gratuitos às vezes respondem tudo em maiúsculas. Siglas soltas no
    meio de uma frase normal ("a ONU") ficam como estão.
    """
    clean = re.sub(r"\s+", " ", _MARKDOWN.sub("", text)).strip()
    letters = [c for c in clean if c.isalpha()]
    if len(letters) >= 4 and all(c.isupper() for c in letters):
        clean = clean.lower()
        clean = clean[:1].upper() + clean[1:]
    return clean


class SentenceSplitter:
    """Junta pedaços de texto em streaming e devolve frases completas."""

    def __init__(self, min_chars: int = MIN_SENTENCE_CHARS) -> None:
        self.min_chars = min_chars
        self._buffer = ""
        self._held = ""  # frase curta esperando a seguinte

    def feed(self, piece: str) -> list[str]:
        self._buffer += piece
        *complete, self._buffer = _SENTENCE_END.split(self._buffer)

        sentences = []
        for sentence in complete:
            candidate = f"{self._held} {sentence}".strip()
            if len(candidate) < self.min_chars:
                self._held = candidate
            else:
                sentences.append(candidate)
                self._held = ""
        return sentences

    def flush(self) -> list[str]:
        rest = f"{self._held} {self._buffer}".strip()
        self._held = self._buffer = ""
        return [rest] if rest else []


class Voice:
    def __init__(
        self,
        synth: Callable[[str], "tuple[np.ndarray, int]"],
        play: Callable[["np.ndarray", int], None],
        stop: Callable[[], None] | None = None,
        cancel: threading.Event | None = None,
    ) -> None:
        self._synth = synth
        self._play = play
        self._stop = stop or (lambda: None)  # corta o que está tocando agora (sd.stop)
        self._cancel = cancel or threading.Event()  # o mesmo evento que o `play` real consulta (ver create_voice)
        self.speaking = threading.Event()  # ligado enquanto há áudio saindo
        self.said: collections.deque = collections.deque(maxlen=8)  # (instante, frase) das últimas frases sintetizadas

    def stop(self) -> None:
        """Interrompe a fala em curso (e o que falta dela): usado quando o usuário fala por cima (ultro.voice.bargein)."""
        self._cancel.set()
        self._stop()

    def recent_said(self, seconds: float = 20.0) -> list[str]:
        """Frases faladas há pouco, para distinguir o eco da fala do usuário."""
        now = time.monotonic()
        return [text for at, text in list(self.said) if now - at < seconds]

    def say(self, pieces: Iterable[str]) -> None:
        """Fala o texto à medida que chega. BLOQUEIA até a última frase terminar de tocar.

        Duas threads em linha: uma sintetiza, outra toca. Se `pieces` falhar no
        meio, o que já chegou ainda é falado e o erro sobe depois.
        """
        texts: queue.Queue = queue.Queue()
        audios: queue.Queue = queue.Queue()
        warned = False
        self._cancel.clear()

        def warn(exc: Exception) -> None:
            # Falha de voz não pode derrubar a resposta em texto: avisa uma vez só.
            nonlocal warned
            log.warning("falha na voz: %r", exc)
            if not warned:
                warned = True
                print(f"\n[aviso] Falha na voz: {exc}", file=sys.stderr)

        def generate() -> None:
            while (sentence := texts.get()) is not None:
                text = clean_for_speech(sentence)
                if not any(c.isalnum() for c in text) or self._cancel.is_set():
                    continue  # cancelado: só esvazia a fila até o fim
                self.said.append((time.monotonic(), text))
                try:
                    samples, rate = self._synth(text)
                except Exception as exc:
                    warn(exc)
                    continue
                if len(samples):
                    audios.put((samples, rate))
            audios.put(None)

        def playback() -> None:
            while (audio := audios.get()) is not None:
                if self._cancel.is_set():
                    continue
                self.speaking.set()
                try:
                    self._play(*audio)
                except Exception as exc:
                    warn(exc)
                finally:
                    self.speaking.clear()

        threads = [threading.Thread(target=generate, daemon=True), threading.Thread(target=playback, daemon=True)]
        for thread in threads:
            thread.start()

        splitter = SentenceSplitter()
        try:
            for piece in pieces:
                if self._cancel.is_set():
                    break  # interrompido: para de consumir a resposta (quem chamou fecha o stream da LLM)
                for sentence in splitter.feed(piece):
                    texts.put(sentence)
        finally:
            if not self._cancel.is_set():
                for sentence in splitter.flush():
                    texts.put(sentence)
            texts.put(None)
            for thread in threads:
                thread.join()


def play_with_levels(samples, rate, start, wait, on_level, clock=time.monotonic, sleep=time.sleep, cancelled=lambda: False) -> None:
    """Toca `samples` e, enquanto toca, informa o volume de cada 50 ms em `on_level` (0 a 1).

    `start` inicia a reprodução sem bloquear e `wait` espera o fim. Os níveis saem do próprio
    áudio, no ritmo da reprodução, para a barra acompanhar o que se ouve. Um erro em
    `on_level` nunca interrompe a fala. Se `cancelled()` virar verdadeiro (a fala foi interrompida), para de emitir níveis
    na hora, em vez de seguir até o fim do trecho.
    """
    levels = envelope(samples, rate)
    start()
    begun = clock()
    for index, level in enumerate(levels):
        if cancelled():
            break
        pause = begun + index * 0.05 - clock()
        if pause > 0:
            sleep(pause)
        try:
            on_level(level)
        except Exception:
            log.debug("on_level falhou", exc_info=True)
    wait()
    try:
        on_level(0.0)
    except Exception:
        log.debug("on_level falhou", exc_info=True)


def create_voice(on_level: Callable[[float], None] | None = None) -> Voice:
    """Carrega o Piper e devolve a `Voice` real. Levanta FileNotFoundError.

    `on_level`, se dado, recebe o volume da fala enquanto ela toca (usado pela barra).
    """
    onnx_files = sorted(VOICE_DIR.glob("*.onnx")) if VOICE_DIR.is_dir() else []
    tokens = VOICE_DIR / "tokens.txt"
    espeak = VOICE_DIR / "espeak-ng-data"
    if not onnx_files or not tokens.is_file() or not espeak.is_dir():
        raise FileNotFoundError(
            f"Modelo de voz não encontrado em {VOICE_DIR}. Rode: ./scripts/download-models.sh voz"
        )

    import sherpa_onnx
    import sounddevice as sd

    tts = sherpa_onnx.OfflineTts(
        sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(
                vits=sherpa_onnx.OfflineTtsVitsModelConfig(
                    model=str(onnx_files[0]),
                    tokens=str(tokens),
                    data_dir=str(espeak),
                ),
                num_threads=2,
            )
        )
    )

    def synth(text: str) -> tuple[np.ndarray, int]:
        audio = tts.generate(text, sid=0, speed=1.0)
        return np.asarray(audio.samples, dtype=np.float32), audio.sample_rate

    cancel = threading.Event()

    def play(samples: np.ndarray, sample_rate: int) -> None:
        if cancel.is_set():
            return
        if on_level is None:
            sd.play(samples, sample_rate)
            sd.wait()
            return
        play_with_levels(samples, sample_rate, lambda: sd.play(samples, sample_rate), sd.wait, on_level,
                         cancelled=cancel.is_set)

    return Voice(synth, play, stop=sd.stop, cancel=cancel)
