"""Voice ID: extrator falso (o "timbre" é a frequência de um tom), sem microfone e sem modelo."""

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from ultro.voice import voiceid
from ultro.actions.commands import Commands
from ultro.actions.gate import ASK, ASK_VOICE, Gate
from ultro.voice.voiceid import ERROR, OTHER, OWNER, SHORT, VoiceID, speech_span

RATE = voiceid.SAMPLE_RATE


def tone(freq: float, seconds: float = 2.0, amp: float = 0.3, silence: float = 0.5):
    """Um "trecho de voz": tom de `freq` Hz com silêncio antes e depois."""
    t = np.arange(int(RATE * seconds)) / RATE
    pad = np.zeros(int(RATE * silence), dtype=np.float32)
    return np.concatenate([pad, (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32), pad])


class FakeExtractor:
    """Vetor = energia em 8 faixas de frequência (tons parecidos dão vetores parecidos)."""

    def __init__(self):
        self.calls = 0

    def embed(self, samples, rate=RATE):
        self.calls += 1
        spectrum = np.abs(np.fft.rfft(samples))
        freqs = np.fft.rfftfreq(len(samples), 1 / rate)
        bands = np.array([spectrum[(freqs >= lo) & (freqs < lo + 250)].sum() for lo in range(0, 2000, 250)], dtype=np.float32)
        return bands + 1e-6


OWNER_TONES = (440, 450, 435, 445)


class VoiceIDTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.profile = Path(tmp.name) / "voiceid.json"
        self.voice = VoiceID(FakeExtractor(), self.profile)

    def enroll(self):
        return self.voice.enroll([tone(f) for f in OWNER_TONES])

    def test_speech_span_trims_silence_and_measures_voice(self):
        voice, seconds = speech_span(tone(440, 2.0, silence=1.0))
        self.assertAlmostEqual(seconds, 2.0, delta=0.1)
        self.assertLess(len(voice), len(tone(440, 2.0, silence=1.0)))
        self.assertEqual(speech_span(np.zeros(RATE * 3, dtype=np.float32))[1], 0.0)
        self.assertEqual(speech_span(np.zeros(10, dtype=np.float32))[1], 0.0)
        self.assertEqual(speech_span((np.random.RandomState(1).randn(RATE) * 0.001).astype(np.float32))[1], 0.0, "ruído baixo não é voz")

    def test_enroll_saves_a_private_profile_without_leaking_it(self):
        with self.assertLogs("ultro.voiceid", "INFO") as logs:
            result = self.enroll()
        self.assertEqual(result["clips"], 4)
        self.assertTrue(self.voice.enrolled)
        self.assertEqual(stat.S_IMODE(self.profile.stat().st_mode), 0o600)
        data = json.loads(self.profile.read_text())
        self.assertEqual(len(data["embedding"]), 8)
        self.assertNotIn(str(data["embedding"][0]), "\n".join(logs.output))
        self.assertNotIn("embedding", result)

    def test_enroll_needs_enough_good_clips(self):
        with self.assertRaises(ValueError):
            self.voice.enroll([tone(440), tone(450)])
        with self.assertRaises(ValueError):
            self.voice.enroll([tone(440), tone(450), tone(445, seconds=0.4, silence=0.2), np.zeros(RATE * 3, dtype=np.float32)])
        self.assertFalse(self.voice.enrolled)

    def test_owner_is_accepted_and_another_voice_refused(self):
        self.enroll()
        self.assertEqual(self.voice.check(tone(442)), OWNER)
        self.assertEqual(self.voice.check(tone(1500)), OTHER)
        self.assertEqual(self.voice.check(tone(900)), OTHER)

    def test_everything_that_is_not_a_clear_owner_fails_closed(self):
        self.enroll()
        self.assertEqual(self.voice.check(None), ERROR)
        self.assertEqual(self.voice.check(tone(442, seconds=0.5, silence=0.2)), SHORT, "pouca voz não é julgável")
        self.assertEqual(self.voice.check(np.zeros(RATE * 2, dtype=np.float32)), SHORT)

        class Broken:
            def embed(self, *a):
                raise RuntimeError("modelo quebrado")
        voice = VoiceID(Broken(), self.profile)
        with self.assertLogs("ultro.voiceid", "WARNING") as logs:
            self.assertEqual(voice.check(tone(442)), ERROR)
        self.assertNotIn("modelo quebrado", "\n".join(logs.output), "só o tipo do erro vai ao log")

    def test_corrupt_or_missing_profile_fails_closed(self):
        self.assertEqual(self.voice.check(tone(442)), ERROR)  # sem cadastro
        self.profile.write_text("não é json")
        self.assertEqual(VoiceID(FakeExtractor(), self.profile).check(tone(442)), ERROR)
        self.profile.write_text(json.dumps({"embedding": [0, 0, 0]}))
        self.assertEqual(VoiceID(FakeExtractor(), self.profile).check(tone(442)), ERROR)

    def test_threshold_from_profile_and_environment(self):
        self.enroll()
        saved = self.voice.threshold
        self.assertGreaterEqual(saved, 0.25)
        self.assertLessEqual(saved, 0.6)
        fresh = VoiceID(FakeExtractor(), self.profile)
        halfway = tone(442) + tone(600, amp=0.2)  # mistura: parecida com o dono (pontuação ~0,8), mas não igual
        self.assertEqual(fresh.check(halfway), OWNER)
        with mock.patch.dict(os.environ, {"ULTRO_VOICE_ID_THRESHOLD": "0.99"}):
            self.assertEqual(fresh.threshold, 0.99)
            self.assertEqual(fresh.check(halfway), OTHER, "limiar alto demais recusa também uma voz parecida")
        with mock.patch.dict(os.environ, {"ULTRO_VOICE_ID_THRESHOLD": "abc"}):
            self.assertEqual(VoiceID(FakeExtractor(), self.profile).threshold, saved)
        self.assertEqual(VoiceID(FakeExtractor(), self.profile, threshold=0.7).threshold, 0.7)

    def test_forget(self):
        self.enroll()
        self.assertTrue(self.voice.forget())
        self.assertFalse(self.profile.exists())
        self.assertFalse(self.voice.forget())

    def test_only_the_last_seconds_are_used(self):
        self.enroll()
        # 40 s de outra voz antes e 20 s da sua: sem o corte nos últimos 20 s a outra voz dominaria a comparação
        long_audio = np.concatenate([tone(1500, 40.0, silence=0.0), tone(442, 20.0, silence=0.0)])
        self.assertEqual(self.voice.check(long_audio), OWNER)
        self.assertEqual(self.voice.check(np.concatenate([tone(442, 20.0, silence=0.0), tone(1500, 20.0, silence=0.0)])), OTHER)


class GateVoiceTest(unittest.TestCase):
    def setUp(self):
        self.verdicts = []
        self.gate = Gate()
        self.gate.speaker_check = lambda audio: self.verdicts.pop(0) if self.verdicts else OWNER
        self.ran = []

    def propose(self):
        return self.gate.propose("anotar a tarefa: comprar pão", lambda: self.ran.append(1) or "Anotado.")

    def test_question_asks_for_the_longer_phrase_only_with_voice_id(self):
        self.assertIn(ASK_VOICE, self.propose())
        plain = Gate()
        self.assertIn(ASK, plain.propose("anotar", lambda: "ok"))
        self.assertNotIn("eu confirmo", plain.propose("anotar", lambda: "ok"))

    def test_owner_confirms(self):
        self.propose()
        self.verdicts = [OWNER]
        self.assertEqual(self.gate.answer("sim, eu confirmo, pode ir", b"audio"), "Anotado.")
        self.assertEqual(self.ran, [1])

    def test_other_voice_short_or_error_never_executes_and_keeps_the_action_pending(self):
        for verdict, text in ((OTHER, "Não reconheci a sua voz"), (SHORT, "curta demais"), (ERROR, "Não consegui verificar")):
            with self.subTest(verdict=verdict):
                self.propose()
                self.verdicts = [verdict]
                reply = self.gate.answer("sim, eu confirmo, pode ir", b"audio")
                self.assertIn(text, reply)
                self.assertTrue(self.gate.waiting, "a ação continua pendente para o dono tentar de novo")
                self.assertEqual(self.ran, [])
                self.gate.answer("não, cancela")

    def test_second_refusal_cancels(self):
        self.propose()
        self.verdicts = [OTHER, OTHER]
        self.gate.answer("sim, eu confirmo, pode ir", b"x")
        self.assertIn("cancelei", self.gate.answer("sim, eu confirmo, pode ir", b"x"))
        self.assertFalse(self.gate.waiting)
        self.assertEqual(self.ran, [])

    def test_owner_after_a_refusal_still_confirms(self):
        self.propose()
        self.verdicts = [OTHER, OWNER]
        self.gate.answer("sim, eu confirmo, pode ir", b"x")
        self.assertEqual(self.gate.answer("sim, eu confirmo, pode ir", b"x"), "Anotado.")

    def test_no_audio_means_refusal(self):
        self.propose()
        gate = self.gate
        gate.speaker_check = voiceid.VoiceID(FakeExtractor(), Path("/nao/existe/voiceid.json")).check
        self.assertIn("Não consegui verificar", gate.answer("sim, eu confirmo, pode ir"))
        self.assertEqual(self.ran, [])

    def test_cancel_works_from_any_voice_without_checking(self):
        self.propose()
        self.gate.speaker_check = mock.Mock(side_effect=AssertionError("não deve checar a voz para cancelar"))
        self.assertEqual(self.gate.answer("não, cancela", b"x"), "Certo, cancelado.")

    def test_the_long_confirmation_phrase_is_a_yes_and_not_a_no(self):
        for phrase in ("sim, eu confirmo, pode ir", "Sim, eu confirmo, pode ir."):
            with self.subTest(phrase=phrase):
                self.propose()
                self.verdicts = [OWNER]
                self.assertEqual(self.gate.answer(phrase, b"x"), "Anotado.")

    def test_without_voice_id_nothing_changes(self):
        gate = Gate()
        gate.propose("anotar", lambda: "Anotado.")
        self.assertEqual(gate.answer("sim, pode ir"), "Anotado.")

    def test_commands_pass_the_audio_to_the_gate(self):
        seen = []
        gate = Gate()
        gate.speaker_check = lambda audio: seen.append(audio) or OWNER
        commands = Commands(gate)
        gate.propose("anotar", lambda: "Anotado.")
        self.assertEqual(commands.handle("sim, eu confirmo, pode ir", "ÁUDIO"), "Anotado.")
        self.assertEqual(seen, ["ÁUDIO"])


class CliTest(unittest.TestCase):
    def test_status_enroll_test_forget(self):
        with tempfile.TemporaryDirectory() as tmp:
            voice = VoiceID(FakeExtractor(), Path(tmp) / "voiceid.json")
            lines = []
            clips = iter([tone(f) for f in OWNER_TONES])
            with mock.patch("builtins.input", return_value=""):
                self.assertEqual(voiceid.main(["status"], record=lambda s: None, voice=voice, out=lines.append), 0)
                self.assertIn("Cadastro: não", lines[0])
                self.assertEqual(voiceid.main(["test"], record=lambda s: None, voice=voice, out=lines.append), 1)
                self.assertEqual(voiceid.main(["enroll"], record=lambda s: next(clips), voice=voice, out=lines.append), 0)
                self.assertTrue(voice.enrolled)
                self.assertEqual(voiceid.main(["test"], record=lambda s: tone(443), voice=voice, out=lines.append), 0)
                self.assertIn("aceito como dono", lines[-1])
                self.assertEqual(voiceid.main(["test"], record=lambda s: tone(1500), voice=voice, out=lines.append), 0)
                self.assertIn("recusado", lines[-1])
                self.assertEqual(voiceid.main(["test"], record=lambda s: np.zeros(RATE * 4, dtype=np.float32), voice=voice, out=lines.append), 1)
                self.assertEqual(voiceid.main(["forget"], voice=voice, out=lines.append), 0)
                self.assertFalse(voice.enrolled)
                self.assertEqual(voiceid.main(["bobagem"], voice=voice, out=lines.append), 2)

    def test_enroll_with_bad_recordings_does_not_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            voice = VoiceID(FakeExtractor(), Path(tmp) / "voiceid.json")
            with mock.patch("builtins.input", return_value=""):
                code = voiceid.main(["enroll"], record=lambda s: np.zeros(RATE * 7, dtype=np.float32), voice=voice, out=lambda *_: None)
            self.assertEqual(code, 1)
            self.assertFalse(voice.enrolled)


if __name__ == "__main__":
    unittest.main()
