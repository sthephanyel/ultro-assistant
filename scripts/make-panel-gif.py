#!/usr/bin/env python3
"""Gera docs/img/painel.gif: o painel do Ultro desenhado FORA da tela (Qt offscreen), sem captura de tela.

Usa o próprio código de desenho (`ultro/overlay/bar.py`, modo demo) e o ffmpeg para montar o GIF. Os estados e as linhas do
"terminal" do Claude Code são simulados pela demo; não há áudio nem dados reais.

Uso (precisa do PySide6 do .venv-barra e do ffmpeg):
    .venv-barra/bin/python scripts/make-panel-gif.py [segundos=18] [saida=docs/img/painel.gif]
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ultro.overlay import bar as barmod, layout  # noqa: E402

FPS, WIDTH, PAD, BACKGROUND = 12, 640, 18, "0x181a21"


def capture(seconds: float, frames: Path) -> int:
    count = {"n": 0}
    layout.panel_width = lambda _screen: 768  # largura de um painel numa tela de 1920 px

    def hook(window, shiboken):  # no lugar do layer-shell (não existe no offscreen): agenda a captura dos quadros
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication

        def grab() -> None:
            QApplication.topLevelWidgets()[0].grab().toImage().save(str(frames / f"f{count['n']:04d}.png"))
            count["n"] += 1

        hook.timer = QTimer()
        hook.timer.timeout.connect(grab)
        hook.timer.start(int(1000 / FPS))

    barmod.configure_layer_shell = hook
    barmod.run(None, None, demo="open", demo_seconds=seconds, demo_view="main", demo_job=True)
    return count["n"]


def main() -> int:
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 18.0
    output = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "docs" / "img" / "painel.gif"
    if shutil.which("ffmpeg") is None:
        sys.exit("ffmpeg não encontrado")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        frames = Path(tmp)
        total = capture(seconds, frames)
        first = frames / "f0000.png"
        size = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                               "-of", "csv=p=0:s=x", str(first)], capture_output=True, text=True, check=True).stdout.strip()
        w, h = (int(v) for v in size.split("x"))
        graph = (f"color=c={BACKGROUND}:s={w + 2 * PAD}x{h + 2 * PAD}:r={FPS}[bg];[bg][0:v]overlay={PAD}:{PAD}:shortest=1,"
                 f"scale={WIDTH}:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96:stats_mode=diff[p];"
                 "[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", str(FPS), "-i", str(frames / "f%04d.png"),
                        "-filter_complex", graph, "-loop", "0", str(output)], check=True)
    print(f"{total} quadros -> {output} ({output.stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
