"""Demo do painel sem o Ultro: python -m ultro.overlay [open] [job] [main|menu|integrations] [segundos]

Cicla os estados sozinho para você ver (e passar o mouse em cima) sem ligar microfone nem modelo.
Ctrl+C fecha. `open` mantém o painel aberto.
"""

import subprocess
import sys

from ultro.overlay import ROOT, OverlayUnavailable, bar_python, qt_environment

try:
    command = [bar_python(), "-m", "ultro.overlay.bar", "--demo", *sys.argv[1:]]
    raise SystemExit(subprocess.call(command, env=qt_environment(), cwd=ROOT))
except OverlayUnavailable as exc:
    raise SystemExit(f"Erro: {exc}")
