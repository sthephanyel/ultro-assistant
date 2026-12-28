# Licenças

Volta ao [README](../README.md).

## O código deste repositório

[MIT](../LICENSE). Os modelos **não** estão no repositório: o `scripts/download-models.sh` baixa cada um da release do `sherpa-onnx` e confere o `sha256`. Cada modelo mantém a licença do seu autor, que vale para quem o baixa e usa.

## Bibliotecas

Conferido nos metadados dos pacotes instalados (versões de `requirements.txt` e `requirements-overlay.txt`):

| Biblioteca | Versão | Licença |
|---|---|---|
| sherpa-onnx | 1.13.8 | Apache-2.0 (texto do campo de licença do pacote: "Apache licensed, as found in the LICENSE file") |
| sounddevice | 0.5.6 | MIT |
| numpy | 2.2.6 (o `requirements.txt` pede `>=1.24`) | BSD |
| PySide6-Essentials, shiboken6 | 6.12.0 | LGPL-3.0 ou GPL-2.0/3.0 (à sua escolha); a barra só usa a biblioteca importada, sem copiar nem alterar o código dela |

## Modelos (baixados pelo script)

| Modelo | Uso | Licença | Como foi conferida |
|---|---|---|---|
| `vits-piper-pt_BR-faber-medium` (int8) | voz do Ultro (TTS) | **CC0** (dataset) | cartão do modelo `faber` em `rhasspy/piper-voices` no Hugging Face: "License: CC0"; o repositório `piper-voices` está marcado como MIT |
| `nemotron-3.5-asr-streaming-0.6b` (int8, exportado pelo sherpa-onnx) | reconhecimento de fala | **OpenMDW 1.1** (campo `license_name` do modelo original `nvidia/nemotron-3.5-asr-streaming-0.6b`) | metadados do modelo original da NVIDIA no Hugging Face. O pacote int8 do `sherpa-onnx` é uma conversão dele; **não li o texto da licença nem verifiquei se a conversão traz outra condição** |
| `wespeaker_en_voxceleb_resnet34` | Voice ID (opcional) | **Apache-2.0** | repositório `wenet-e2e/wespeaker` (LICENSE) e cartão `Wespeaker/wespeaker-voxceleb-resnet34`. O modelo foi treinado com o VoxCeleb; **não verifiquei as condições de uso desse conjunto de dados** |

**Antes de usar comercialmente** qualquer um dos modelos, leia a licença no site do autor: esta tabela é um levantamento, não aconselhamento jurídico.

## Inspirações (sem código copiado)

- [OpenUltron](https://github.com/codeWithNitish01/OpenUltron) (Apache-2.0) e [OpenJarvis](https://github.com/open-jarvis/OpenJarvis) (Apache-2.0), em que o OpenUltron se baseia: ideias de redigir segredos antes de enviar à nuvem, de ferramentas de leitura (detalhes em [decisoes.md](decisoes.md)), de agendador persistente em SQLite, de leitura de e-mail e envio de mensagens atrás de aprovação. Nenhum código foi copiado.
- [coucou](https://github.com/louis-cfm/coucou) (MIT): a ideia de um painel que abre ao passar o mouse e deixa o clique passar pelo resto. Usa outra pilha; nenhum código foi aproveitado.
