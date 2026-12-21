"""Reconhecimento de fala em streaming, offline, com Sherpa-ONNX.

Modelo: Nemotron 3.5 ASR Streaming 0.6B (1120 ms, int8), multilíngue.
Precisa ser o multilíngue: o modelo só de inglês não dá erro com português,
simplesmente não transcreve nada.
"""

from __future__ import annotations

import sherpa_onnx

from ultro.core.config import ROOT

SAMPLE_RATE = 16_000
LANGUAGE = "pt-BR"
NUM_THREADS = 4  # 2 e 4 empatam em velocidade; 6 piora por contenção

MODEL_DIR = ROOT / "models" / "sherpa-onnx-nemotron-3.5-asr-streaming-0.6b-1120ms-int8-2026-06-11"
MODEL_FILES = (
    MODEL_DIR / "encoder.int8.onnx",
    MODEL_DIR / "decoder.int8.onnx",
    MODEL_DIR / "joiner.int8.onnx",
    MODEL_DIR / "tokens.txt",
)


def create_recognizer() -> sherpa_onnx.OnlineRecognizer:
    missing = [str(f) for f in MODEL_FILES if not f.is_file()]
    if missing:
        raise FileNotFoundError(
            "Modelo de reconhecimento incompleto: "
            + ", ".join(missing)
            + "\nRode: ./scripts/download-models.sh asr"
        )
    encoder, decoder, joiner, tokens = (str(f) for f in MODEL_FILES)
    return sherpa_onnx.OnlineRecognizer.from_transducer(
        encoder=encoder,
        decoder=decoder,
        joiner=joiner,
        tokens=tokens,
        num_threads=NUM_THREADS,
        sample_rate=SAMPLE_RATE,
        feature_dim=80,
        decoding_method="greedy_search",
        enable_endpoint_detection=True,
        # Fim da frase: 0,8 s de silêncio depois de fala reconhecida.
        rule2_min_trailing_silence=0.8,
        # Não corta frases longas (até 20 s) por tamanho.
        rule3_min_utterance_length=20.0,
    )


def create_stream(recognizer: sherpa_onnx.OnlineRecognizer):
    stream = recognizer.create_stream()
    stream.set_option("language", LANGUAGE)  # antes de enviar o áudio
    return stream
