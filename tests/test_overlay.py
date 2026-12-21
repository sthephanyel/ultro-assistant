import os
import socket
import tempfile
import unittest
from pathlib import Path

import numpy as np

from ultro.core import check
from ultro import overlay
from ultro.voice.tts import play_with_levels
from ultro.overlay import NullOverlay, Overlay, encode, parse
from ultro.overlay.levels import NOISE_FLOOR, envelope, level_of, to_level
from ultro.overlay.motion import smooth


class LevelsTest(unittest.TestCase):
    def test_silence_and_noise_floor_show_nothing(self):
        self.assertEqual(level_of(np.zeros(1600, dtype=np.float32)), 0.0)
        self.assertEqual(to_level(NOISE_FLOOR), 0.0)
        self.assertEqual(level_of(np.array([], dtype=np.float32)), 0.0)

    def test_level_grows_with_volume_and_is_capped(self):
        values = [to_level(v) for v in (0.01, 0.03, 0.08, 0.15, 0.9)]
        self.assertEqual(values, sorted(values))
        self.assertGreater(values[0], 0.0)
        self.assertEqual(values[-1], 1.0)

    def test_envelope_has_one_level_per_window(self):
        samples = np.concatenate([np.zeros(800), np.full(800, 0.2)]).astype(np.float32)
        levels = envelope(samples, 16000, window=0.05)
        self.assertEqual(len(levels), 2)
        self.assertEqual(levels[0], 0.0)
        self.assertGreater(levels[1], 0.9)

    def test_smooth_rises_fast_and_falls_slow(self):
        self.assertGreater(smooth(0.0, 1.0) - 0.0, 1.0 - smooth(1.0, 0.0))


class ProtocolTest(unittest.TestCase):
    def test_round_trip(self):
        self.assertEqual(parse(encode("state", "speaking")), ("state", "speaking"))
        self.assertEqual(parse(encode("level", 0.4)), ("level", 0.4))
        self.assertEqual(parse(encode(overlay.QUIT)), (overlay.QUIT, None))

    def test_every_state_is_accepted_and_has_a_color(self):
        from ultro.overlay import STATES
        from ultro.overlay.bar import COLORS
        for state in STATES:
            with self.subTest(state=state):
                self.assertEqual(parse(encode("state", state)), ("state", state))
                self.assertIn(state, COLORS)

    def test_rejects_anything_else(self):
        for data in (b"", b"state:hack", b"level:abc", b"level:nan", b"\xff\xfe", b"rm -rf /", b"state:"):
            with self.subTest(data=data):
                self.assertIsNone(parse(data))

    def test_level_is_clamped(self):
        self.assertEqual(parse(b"level:7"), ("level", 1.0))
        self.assertEqual(parse(b"level:-3"), ("level", 0.0))


class ClientTest(unittest.TestCase):
    def test_messages_reach_the_socket(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bar.sock"
            server = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            server.bind(str(path))
            server.settimeout(1)
            client = Overlay(path)
            client.state("listening")
            client.level(0.5)
            self.assertEqual(parse(server.recv(64)), ("state", "listening"))
            self.assertEqual(parse(server.recv(64)), ("level", 0.5))
            client.close()
            self.assertEqual(parse(server.recv(64)), (overlay.QUIT, None))
            server.close()

    def test_missing_bar_never_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = Overlay(Path(tmp) / "nao-existe.sock")
            client.state("thinking")
            client.level(1.0)
            client.close()

    def test_null_overlay_is_inert(self):
        bar = NullOverlay()
        bar.state("idle"), bar.level(0.3), bar.close()


class PlayWithLevelsTest(unittest.TestCase):
    def test_levels_follow_playback_and_end_at_zero(self):
        samples = np.full(16000 // 10, 0.2, dtype=np.float32)  # 100 ms = 2 janelas
        events, levels = [], []
        play_with_levels(samples, 16000, lambda: events.append("start"), lambda: events.append("wait"),
                         levels.append, clock=lambda: 0.0, sleep=lambda s: None)
        self.assertEqual(events, ["start", "wait"])
        self.assertEqual(len(levels), 3)
        self.assertGreater(levels[0], 0.0)
        self.assertEqual(levels[-1], 0.0)

    def test_failing_level_sink_does_not_stop_the_speech(self):
        events = []

        def boom(_):
            raise RuntimeError("barra caiu")

        play_with_levels(np.full(800, 0.2, dtype=np.float32), 16000, lambda: events.append("start"),
                         lambda: events.append("wait"), boom, clock=lambda: 0.0, sleep=lambda s: None)
        self.assertEqual(events, ["start", "wait"])


class EnvironmentTest(unittest.TestCase):
    def test_needs_wayland(self):
        saved = {k: os.environ.pop(k, None) for k in ("WAYLAND_DISPLAY",)}
        try:
            with self.assertRaises(overlay.OverlayUnavailable):
                overlay.qt_environment()
        finally:
            for key, value in saved.items():
                if value is not None:
                    os.environ[key] = value

    def test_check_reports_ok_and_warning_without_blocking(self):
        self.assertEqual(check.check_overlay(lambda: None)[0], check.OK)
        status, _, detail = check.check_overlay(lambda: "plugin layer-shell não encontrado")
        self.assertEqual(status, check.WARN)
        self.assertIn("layer-shell", detail)


if __name__ == "__main__":
    unittest.main()
