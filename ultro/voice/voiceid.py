"""Voice ID: só a SUA voz confirma uma ação (opcional, desligado até você cadastrar a voz).

Por que existe: a trava de confirmação (ultro/actions/gate.py) só olha o TEXTO. Com a barra de estado e o microfone aberto,
qualquer pessoa na sala (ou um vídeo) poderia dizer "sim, pode ir". Aqui o áudio do "sim" é comparado com a sua voz.
Só o "sim" exige o dono; "não, cancela" vale de qualquer voz, porque cancelar é sempre seguro.

Como funciona:
- um modelo de locutor do sherpa-onnx (WeSpeaker ResNet34, 256 números por trecho de voz) converte o áudio em um vetor;
- o cadastro é a média de vários trechos seus (`python -m ultro.voice.voiceid enroll`), guardada em `voiceid.json`
  (fora do git, permissão 600). É DADO BIOMÉTRICO (LGPD): fica só neste computador, nunca vai ao log nem ao modelo;
  `python -m ultro.voice.voiceid forget` apaga;
- a comparação é por cosseno. Acima do limiar = dono.

Válvulas:
- FALHA FECHADA: sem modelo, com erro, ou com pouca fala (menos de MIN_SPEECH segundos de voz), a confirmação é RECUSADA
  (o modelo do OpenUltron, que serviu de referência, deixa passar nesses casos; aqui seria o contrário do objetivo);
- frase curta demais não é julgável: com o Voice ID ligado a pergunta pede "sim, eu confirmo, pode ir" (cerca de dois
  segundos), em vez de "sim, pode ir";
- o limiar NÃO está calibrado para a sua voz e para o seu microfone: use `python -m ultro.voice.voiceid test` para medir.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from pathlib import Path

import numpy as np

from ultro.core.config import ROOT
from ultro.actions.files import atomic_write

log = logging.getLogger("ultro.voiceid")

SAMPLE_RATE = 16_000
MODEL = ROOT / "models" / "wespeaker_en_voxceleb_resnet34.onnx"
PROFILE = ROOT / "voiceid.json"
MIN_SPEECH = 0.8  # segundos de VOZ (sem silêncio) para julgar; menos que isso = inconclusivo = recusa. Medido: "sim, pode ir" tem 0,6 s e "sim, eu confirmo, pode ir" 1,1 s (voz sintética)
MAX_SECONDS = 20  # só os últimos 20 s da frase entram na comparação
DEFAULT_THRESHOLD = 0.4  # NÃO calibrado: ver `python -m ultro.voice.voiceid test`
MIN_CLIPS = 3
FRAME = 0.02

OWNER, OTHER, SHORT, ERROR = "owner", "other", "short", "error"


def speech_span(samples, rate: int = SAMPLE_RATE) -> tuple[np.ndarray, float]:
    """(áudio do primeiro ao último trecho de voz, segundos de voz). Detector por energia, sem modelo."""
    x = np.asarray(samples, dtype=np.float32).reshape(-1)
    size = int(rate * FRAME)
    if len(x) < size * 5:
        return x[:0], 0.0
    frames = x[: len(x) // size * size].reshape(-1, size)
    rms = np.sqrt((frames ** 2).mean(axis=1))
    # piso de ruído = 10% mais baixo; o teto em 25% do pico impede que um trecho quase todo falado (piso alto) pareça silêncio
    gate = max(0.01, min(float(np.percentile(rms, 10)) * 3, float(rms.max()) * 0.25))
    voiced = np.flatnonzero(rms > gate)
    if voiced.size == 0:
        return x[:0], 0.0
    return x[voiced[0] * size:(voiced[-1] + 1) * size], voiced.size * FRAME


class SherpaExtractor:
    """Modelo de locutor do sherpa-onnx. Carrega na primeira vez que é usado."""

    def __init__(self, model: Path = MODEL, num_threads: int = 2) -> None:
        self._model, self._threads, self._extractor = model, num_threads, None

    def embed(self, samples: np.ndarray, rate: int = SAMPLE_RATE) -> np.ndarray:
        if self._extractor is None:
            import sherpa_onnx
            if not Path(self._model).is_file():
                raise FileNotFoundError(f"modelo de voz ausente: rode ./scripts/download-models.sh voz-id ({self._model})")
            config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(self._model), num_threads=self._threads, debug=False, provider="cpu")
            self._extractor = sherpa_onnx.SpeakerEmbeddingExtractor(config)
        stream = self._extractor.create_stream()
        stream.accept_waveform(rate, np.asarray(samples, dtype=np.float32))
        stream.input_finished()
        return np.asarray(self._extractor.compute(stream), dtype=np.float32)


def _unit(vector: np.ndarray) -> np.ndarray:
    norm = float(np.linalg.norm(vector))
    if norm == 0.0 or not np.isfinite(norm):
        raise ValueError("embedding inválido")
    return vector / norm


def threshold_from_env(default: float) -> float:
    raw = os.environ.get("ULTRO_VOICE_ID_THRESHOLD")
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if -1.0 < value < 1.0 else default


class VoiceID:
    def __init__(self, extractor=None, profile: Path = PROFILE, threshold: float | None = None) -> None:
        self.extractor = extractor or SherpaExtractor()
        self.profile = Path(profile)
        self._threshold = threshold
        self._owner: np.ndarray | None = None
        self._saved_threshold: float | None = None

    # -- cadastro ----------------------------------------------------------------------------
    @property
    def enrolled(self) -> bool:
        return self.profile.is_file()

    def _load(self) -> np.ndarray:
        if self._owner is None:
            data = json.loads(self.profile.read_text(encoding="utf-8"))
            self._owner = _unit(np.asarray(data["embedding"], dtype=np.float32))
            self._saved_threshold = float(data.get("threshold", DEFAULT_THRESHOLD))
        return self._owner

    @property
    def threshold(self) -> float:
        if self._threshold is not None:
            return self._threshold
        if self.enrolled:
            self._load()
        return threshold_from_env(self._saved_threshold if self._saved_threshold is not None else DEFAULT_THRESHOLD)

    def _embed(self, samples) -> np.ndarray | None:
        voice, seconds = speech_span(np.asarray(samples, dtype=np.float32).reshape(-1)[-MAX_SECONDS * SAMPLE_RATE:])
        if seconds < MIN_SPEECH:
            return None
        return _unit(self.extractor.embed(voice, SAMPLE_RATE))

    def enroll(self, clips) -> dict:
        """Grava o cadastro a partir de vários trechos da sua voz. Devolve as medidas (sem o embedding) para você conferir."""
        embeddings = [e for e in (self._embed(c) for c in clips) if e is not None]
        if len(embeddings) < MIN_CLIPS:
            raise ValueError(f"preciso de pelo menos {MIN_CLIPS} trechos com {MIN_SPEECH:g} s de voz ou mais; valeram {len(embeddings)}")
        owner = _unit(np.mean(embeddings, axis=0))
        # leave-one-out: quão parecido cada trecho é com a média dos OUTROS (mede a sua própria variação)
        loo = [float(e @ _unit(np.mean([o for j, o in enumerate(embeddings) if j != i], axis=0))) for i, e in enumerate(embeddings)]
        threshold = round(min(max(0.8 * min(loo), 0.25), 0.6), 3)
        atomic_write(self.profile, json.dumps({"version": 1, "model": Path(MODEL).name, "threshold": threshold,
                                               "created": time.strftime("%Y-%m-%d %H:%M"), "embedding": [float(v) for v in owner]}))
        self._owner, self._saved_threshold = owner, threshold
        log.info("voz cadastrada: %d trechos", len(embeddings))
        return {"clips": len(embeddings), "min_self_score": round(min(loo), 3), "threshold": threshold}

    def forget(self) -> bool:
        existed = self.profile.is_file()
        self.profile.unlink(missing_ok=True)
        self._owner = self._saved_threshold = None
        return existed

    # -- verificação -------------------------------------------------------------------------
    def score(self, samples) -> float | None:
        """Cosseno com o dono; None se há pouca voz para julgar."""
        embedding = self._embed(samples)
        return None if embedding is None else float(embedding @ self._load())

    def check(self, samples) -> str:
        """OWNER, OTHER, SHORT (pouca voz) ou ERROR. Tudo que não é OWNER recusa a confirmação."""
        if samples is None:
            return ERROR
        try:
            value = self.score(samples)
        except Exception as exc:
            log.warning("Voice ID falhou (%s): a confirmação será recusada", type(exc).__name__)
            return ERROR
        if value is None:
            return SHORT
        verdict = OWNER if value >= self.threshold else OTHER
        log.info("Voice ID: %s (pontuação %.2f, limiar %.2f)", verdict, value, self.threshold)
        return verdict


# -- linha de comando ---------------------------------------------------------------------------
PHRASES = (
    "Hoje o dia está muito bom para trabalhar com calma e terminar as tarefas da lista.",
    "Sim, eu confirmo, pode ir. Não, cancela. Quero que o Ultro anote isso para mim agora.",
    "Quando o telefone tocar de manhã cedo, eu me levanto, tomo um café e abro o computador.",
    "O relatório da semana ficou pronto, e amanhã vamos revisar os números juntos com atenção.",
)
RECORD_SECONDS = 7


def _record(seconds: float) -> np.ndarray:
    import sounddevice as sd
    audio = sd.rec(int(seconds * SAMPLE_RATE), samplerate=SAMPLE_RATE, channels=1, dtype="float32")
    sd.wait()
    return audio.reshape(-1)


def main(argv: list[str] | None = None, record=_record, voice: VoiceID | None = None, out=print) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    command = args[0] if args else "status"
    voice = voice or VoiceID()
    if command == "status":
        out(f"Cadastro: {'sim' if voice.enrolled else 'não'}. Modelo: {'ok' if Path(MODEL).is_file() else 'ausente (rode ./scripts/download-models.sh voz-id)'}.")
        if voice.enrolled:
            out(f"Limiar: {voice.threshold:.2f} (não calibrado; use: python -m ultro.voice.voiceid test).")
        return 0
    if command == "forget":
        out("Cadastro apagado." if voice.forget() else "Não havia cadastro.")
        return 0
    if command == "enroll":
        out(f"Vou gravar {len(PHRASES)} trechos de {RECORD_SECONDS} s. Fale com a voz e o microfone de sempre, num lugar sem outras pessoas.")
        clips = []
        for number, phrase in enumerate(PHRASES, 1):
            input(f"\n[{number}/{len(PHRASES)}] Tecle Enter e leia em voz alta:\n  \"{phrase}\"\n")
            clips.append(record(RECORD_SECONDS))
        try:
            result = voice.enroll(clips)
        except ValueError as exc:
            out(f"Não cadastrei: {exc}")
            return 1
        out(f"Voz cadastrada com {result['clips']} trechos. Pior semelhança entre os seus próprios trechos: {result['min_self_score']}. "
            f"Limiar escolhido: {result['threshold']}. Confira com: python -m ultro.voice.voiceid test (você, e depois outra pessoa).")
        return 0
    if command == "test":
        if not voice.enrolled:
            out("Sem cadastro. Rode: python -m ultro.voice.voiceid enroll")
            return 1
        input("Tecle Enter e diga: sim, eu confirmo, pode ir.\n")
        audio = record(4)
        value = voice.score(audio)
        if value is None:
            out(f"Pouca voz (menos de {MIN_SPEECH:g} s): na prática o Ultro recusaria. Fale mais perto e mais alto.")
            return 1
        out(f"Pontuação {value:.2f} contra o limiar {voice.threshold:.2f}: {'seria aceito como dono' if value >= voice.threshold else 'seria recusado'}.")
        return 0
    out("Uso: python -m ultro.voice.voiceid [status|enroll|test|forget]")
    return 2


if __name__ == "__main__":
    sys.exit(main())
