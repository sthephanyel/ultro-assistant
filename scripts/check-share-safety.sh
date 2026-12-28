#!/usr/bin/env bash
# Antes de compartilhar (push): nenhum arquivo pessoal versionado, nem no histórico, e nenhum segredo no histórico.
# Uso: scripts/check-share-safety.sh [--skip-gitleaks]
set -euo pipefail

cd -- "$(git rev-parse --show-toplevel)"

scan_gitleaks=true
case "${1:-}" in
    '') ;;
    --skip-gitleaks) scan_gitleaks=false ;;
    *) printf 'Opção desconhecida: %s\n' "$1" >&2; exit 2 ;;
esac

# Dados pessoais, chaves e biometria: ficam só nesta máquina (todos no .gitignore).
personal=(.env ultro.db memory.md tasks.md comandos.txt claude.txt logs.txt urls.txt voiceid.json models logs)
failed=false

while IFS= read -r path; do
    [[ -n $path ]] || continue
    printf 'Arquivo pessoal versionado: %s\n' "$path" >&2
    failed=true
done < <(git ls-files -- "${personal[@]}")

if git rev-parse --verify HEAD >/dev/null 2>&1; then
    while IFS= read -r path; do
        [[ -n $path ]] || continue
        printf 'O histórico Git contém arquivo pessoal: %s\n' "$path" >&2
        failed=true
    done < <(git log --all --name-only --format= -- "${personal[@]}" | sort -u)
fi

if $scan_gitleaks; then
    if ! command -v gitleaks >/dev/null 2>&1; then
        printf 'gitleaks não está instalado: não dá para provar que o histórico está sem segredos.\n' >&2
        printf 'Instale-o, ou use --skip-gitleaks de propósito.\n' >&2
        failed=true
    elif ! gitleaks git --redact --no-banner --log-opts=--all . >/dev/null 2>&1; then
        printf 'gitleaks encontrou segredo no histórico. Veja: gitleaks git --redact --log-opts=--all .\n' >&2
        failed=true
    fi
fi

if $failed; then
    exit 1
fi
printf 'Compartilhamento seguro: nenhum arquivo pessoal versionado e nenhum segredo no histórico.\n'
