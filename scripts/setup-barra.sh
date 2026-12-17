#!/usr/bin/env bash
# Cria .venv-barra: o Python da barra de estado (opcional, só para --barra).
#
# Por que um venv à parte: o PySide6 6.12 em Python < 3.12 decrementa a contagem de None a
# cada chamada que retorna vazio e derruba o processo (medido: -1000 a cada 1000 chamadas),
# e o .venv principal é Python 3.10. Aqui usamos Python >= 3.12 (padrão: python3 do sistema).
#
# A versão do PySide6 (requirements-overlay.txt) TEM de ser igual à do Qt do sistema
# (pacman -Q qt6-base) e o pacote layer-shell-qt precisa estar instalado.
# Uso: ./scripts/setup-barra.sh [python]     (padrão: /usr/bin/python3)
set -euo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$root"
python=${1:-/usr/bin/python3}

"$python" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' \
  || { echo "Erro: $python precisa ser Python 3.12 ou mais novo (ver comentário deste script)." >&2; exit 1; }

"$python" -m venv "$root/.venv-barra"
"$root/.venv-barra/bin/pip" install -q -r "$root/requirements-overlay.txt"
"$root/.venv-barra/bin/python" -m ultro.overlay.bar --probe 2>/dev/null || true
echo "Pronto. Confira com: .venv/bin/python main.py --barra --check"
