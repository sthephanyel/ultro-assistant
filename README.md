# ultro-assistente

Assistente de voz local: **microfone → transcrição → LLM → voz**.

- Transcrição **offline** em pt-BR: [Sherpa-ONNX](https://k2-fsa.github.io/sherpa/onnx/) + Nemotron 3.5 ASR Streaming 0.6B (int8). Mostra `Parcial:` enquanto a pessoa fala e `Final:` ao detectar o fim da frase.
- Resposta por **OpenRouter** (`llm.py`), em streaming. A LLM roda na nuvem: o texto transcrito sai da máquina.
- Voz **local**: Piper pt-BR (*faber*), falando frase a frase.

Projeto derivado do protótipo `transcricao-ia`, reduzido ao essencial: sem agentes, sem memória em notas, sem backends Anthropic/Gemini.

> **Em desenvolvimento.** Funciona e tem testes, mas as interfaces ainda mudam. Feito para Linux (testado em Arch + KDE Plasma, Wayland + PipeWire).

![Painel do Ultro: estados da voz e o terminal do Claude Code em segundo plano](docs/img/painel.gif)

*O painel que abre ao passar o mouse no topo da tela, ciclando pelos estados (ouvindo, falando, pensando, aguardando confirmação, lembrete, erro, em espera). A linha do "terminal" mostra o que o Claude Code executa em segundo plano. É uma demonstração do visual, desenhada fora da tela e sem áudio (`python -m ultro.overlay --demo open job` mostra ao vivo; o GIF é gerado por `scripts/make-panel-gif.py`).*

## O que tem

- **Conversa por voz** com resposta em streaming, falando frase a frase; **interrupção por voz** com fone de ouvido.
- **Ferramentas por gatilho local** (hora, clima, timers, tarefas, git, Docker, busca na internet...): o modelo da conversa nunca chama ferramenta, o código decide.
- **Trava de confirmação por voz** para qualquer ação com efeito colateral, com **Voice ID** opcional (só a sua voz confirma).
- **Segredos redigidos** antes de qualquer envio ao modelo; consulta de páginas protegida contra SSRF.
- **Barra e painel** no topo da tela (opcional, PySide6 + layer-shell).
- **Extra opcional:** o Claude Code trabalhando em segundo plano, ou numa conversa por voz, só leitura.

## Como rodar

Requisitos: Linux, **Python 3.10+**, microfone, chave do [OpenRouter](https://openrouter.ai). Se faltar o PortAudio: `sudo apt install libportaudio2`.

```bash
python3.10 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
./scripts/download-models.sh            # ASR (~475 MB) e voz (~20 MB), com sha256 conferido
./scripts/download-models.sh voz-id     # opcional (26 MB): modelo de locutor do Voice ID
cp .env.example .env && chmod 600 .env  # preencha OPENROUTER_API_KEY
python main.py --check
python main.py
```

| Comando | O que faz |
|---|---|
| `python main.py` | transcreve, responde e fala (Ctrl+C encerra) |
| `python main.py --sem-voz` | responde só em texto |
| `python main.py --sem-ia` | só transcreve: sem LLM, sem voz, sem chave |
| `python main.py --check` | confere o ambiente e sai |
| `python -m unittest` | testes (da raiz do projeto) |
| `python -m ultro.voice.voiceid enroll` | cadastra a sua voz (4 trechos de 7 s); liga o Voice ID sozinho |
| `python -m ultro.voice.voiceid test` | fala uma frase e mostra a pontuação contra o limiar (seria aceito ou recusado) |
| `python -m ultro.voice.voiceid status` | mostra se há cadastro, se o modelo existe e o limiar |
| `python -m ultro.voice.voiceid forget` | apaga o cadastro da voz (volta a confirmar só pelo texto) |
| `python -m ultro.chat.persona_eval` | **opcional**: mostra o plano e o gasto estimado do eval da persona (não chama nada); `--selftest` confere as regras de graça; `--executar` chama o modelo de verdade |
| `./scripts/install-hooks.sh` | liga o hook `pre-push` neste clone (uma vez) |
| `./scripts/check-share-safety.sh` | prova que nenhum arquivo pessoal ou segredo está no git (o hook já roda) |

Configuração no `.env` (variável já exportada no terminal vence o arquivo; valor vazio é ignorado):

| Variável | Padrão | Uso |
|---|---|---|
| `OPENROUTER_API_KEY` | — | obrigatória |
| `OPENROUTER_MODEL` | `anthropic/claude-haiku-5.5` | trocar de modelo é só mudar esta linha |
| `OPENROUTER_DATA_COLLECTION` | `deny` | `deny` só usa provedores que não guardam nem treinam com seus dados; modelos gratuitos costumam exigir `allow` |
| `ULTRO_CLAUDE` | vazio (desligado) | `on` liga o extra **Claude Code em segundo plano** (veja [docs/claude-code.md](docs/claude-code.md)). Também: `ULTRO_CLAUDE_MODEL` (padrão `haiku`), `ULTRO_CLAUDE_BUDGET` (teto por tarefa em US$, padrão `1.00`), `ULTRO_CLAUDE_NAMES` (nomes para chamá-lo) |
| `ULTRO_BARGE_IN` | vazio (desligado) | `fone`: você pode interromper o Ultro falando. **Só para fone de ouvido** (veja "Meio duplex" em [docs/decisoes.md](docs/decisoes.md)); outro valor dá aviso e fica desligado |

## Documentação

| Assunto | Arquivo |
|---|---|
| Árvore de arquivos e módulos | [docs/estrutura.md](docs/estrutura.md) |
| Memória (o que o Ultro lembra de você) | [docs/memoria.md](docs/memoria.md) |
| Barra de estado e painel | [docs/barra-e-painel.md](docs/barra-e-painel.md) |
| Claude Code em segundo plano, pedido livre, modo conversa | [docs/claude-code.md](docs/claude-code.md) |
| Ferramentas, clima, travas de segurança, Voice ID, palavra de ativação | [docs/ferramentas.md](docs/ferramentas.md) |
| Se travar esperando a resposta | [docs/solucao-de-problemas.md](docs/solucao-de-problemas.md) |
| Decisões, processo de check e pendências | [docs/decisoes.md](docs/decisoes.md) |
| Licenças de código, bibliotecas e modelos | [docs/licencas.md](docs/licencas.md) |

## Licença

Código sob [MIT](LICENSE). Os modelos baixados pelo `scripts/download-models.sh` têm licenças próprias: veja [docs/licencas.md](docs/licencas.md).
