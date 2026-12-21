#!/usr/bin/env bash
# Liga o hook pre-push (scripts/git-hooks/pre-push) a este clone. Idempotente.
# Respeita core.hooksPath e worktrees (usa o caminho que o próprio git informa) e nunca sobrescreve um hook existente.
set -euo pipefail

cd -- "$(git rev-parse --show-toplevel)"

source_hook="$PWD/scripts/git-hooks/pre-push"
target=$(git rev-parse --git-path hooks/pre-push)
mkdir -p -- "$(dirname -- "$target")"

if [[ -L $target && $(readlink -- "$target") == "$source_hook" ]]; then
    printf 'Hook pre-push já instalado: %s\n' "$target"
elif [[ -e $target || -L $target ]]; then
    printf 'Já existe um pre-push em %s; preservado, o hook do Ultro NÃO foi instalado.\n' "$target" >&2
    exit 1
else
    ln -s -- "$source_hook" "$target"
    printf 'Hook pre-push instalado: %s\n' "$target"
fi
