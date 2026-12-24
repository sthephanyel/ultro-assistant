#!/usr/bin/env bash
# Baixa os modelos do sherpa-onnx, CONFERE o sha256 e extrai em models/.
# Uso: ./scripts/download-models.sh [asr|voz|voz-id|todos]   (padrão: todos = asr + voz)
# `voz-id` (opcional, 26 MB) é o modelo que reconhece QUEM fala, para o Voice ID (ver docs/ferramentas.md); não entra em `todos`.
# Modelo já extraído é mantido; arquivo com checksum errado é descartado.
#
# Para trocar de modelo/versão: atualize nome, tag e sha256 abaixo (o sha256 vem do
# campo "digest" do asset na página da release).
set -euo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
dest="$root/models"
base=https://github.com/k2-fsa/sherpa-onnx/releases/download

asr_name=sherpa-onnx-nemotron-3.5-asr-streaming-0.6b-1120ms-int8-2026-06-11
asr_tag=asr-models
asr_sha256=adbdd5e9fef87300c37cebfcfc4f1ebe56845c860c8a760af0a1dd65ce9beed3

voice_name=vits-piper-pt_BR-faber-medium-int8
voice_tag=tts-models
voice_sha256=dbc8b1d7d729fd417ea78a350ed35696c928770ac93513d3f507bd4e88eee3fd

# Voice ID: um único .onnx (sem tar). A tag da release tem mesmo o erro de digitação "recongition", como no upstream.
speaker_file=wespeaker_en_voxceleb_resnet34.onnx
speaker_tag=speaker-recongition-models
speaker_sha256=6928c40c3b5c695352998c261cb6f2250c4e52a991e324c0f63c2e10fe7c31f8

download_file() { # arquivo tag sha256
    local name=$1 tag=$2 sha=$3
    local file="$dest/$name"

    if [[ -f $file ]] && echo "$sha  $file" | sha256sum -c --quiet - 2>/dev/null; then
        echo "ok (já existe): $file"
        return
    fi

    mkdir -p -- "$dest"
    echo "Baixando $name ..."
    curl -fL --retry 3 --progress-bar -o "$file.part" "$base/$tag/$name"
    echo "Conferindo sha256 ..."
    if ! echo "$sha  $file.part" | sha256sum -c --quiet -; then
        rm -f -- "$file.part"
        echo "ERRO: sha256 de $name não confere; arquivo descartado." >&2
        exit 1
    fi
    mv -- "$file.part" "$file"
    echo "ok: $file"
}

download() { # nome tag sha256
    local name=$1 tag=$2 sha=$3
    local file="$dest/$name.tar.bz2"

    if [[ -d $dest/$name ]]; then
        echo "ok (já existe): $dest/$name"
        return
    fi

    mkdir -p -- "$dest"
    if [[ ! -f $file ]]; then
        echo "Baixando $name ..."
        curl -fL --retry 3 --progress-bar -C - -o "$file" "$base/$tag/$name.tar.bz2"
    fi

    echo "Conferindo sha256 ..."
    if ! echo "$sha  $file" | sha256sum -c --quiet -; then
        rm -f -- "$file"
        echo "ERRO: sha256 de $name não confere; arquivo descartado." >&2
        exit 1
    fi

    tar -xjf "$file" -C "$dest"
    [[ -d $dest/$name ]] || { echo "ERRO: $dest/$name não apareceu após extrair." >&2; exit 1; }
    rm -f -- "$file"
    echo "ok: $dest/$name"
}

case ${1:-todos} in
    asr)   download "$asr_name" "$asr_tag" "$asr_sha256" ;;
    voz)   download "$voice_name" "$voice_tag" "$voice_sha256" ;;
    voz-id) download_file "$speaker_file" "$speaker_tag" "$speaker_sha256" ;;
    todos) download "$asr_name" "$asr_tag" "$asr_sha256"
           download "$voice_name" "$voice_tag" "$voice_sha256" ;;
    *) echo "Uso: $0 [asr|voz|voz-id|todos]" >&2; exit 2 ;;
esac
