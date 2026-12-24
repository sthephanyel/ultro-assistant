# Estrutura do projeto

Árvore de arquivos e o que cada módulo faz. Volta ao [README](../README.md).


```text
ultro-assistente/
├── main.py              # ponto de entrada: loop do microfone e coordenação
├── LICENSE              # MIT
├── docs/                # documentação por assunto (o README é só a porta de entrada)
├── ultro/
│   ├── core/            # base compartilhada
│   │   ├── config.py    # leitura do .env
│   │   ├── common.py    # fuso e sanitize
│   │   ├── log.py       # log de diagnóstico em logs/ultro.log
│   │   ├── redact.py    # tira segredos, CPF e cartão dos blocos antes de ir ao modelo
│   │   ├── ptnum.py     # "vinte e cinco" <-> 25, e números por extenso para a voz
│   │   ├── check.py     # python main.py --check
│   │   └── persona.md   # quem é o Ultro e como deve falar (editar não exige Python)
│   ├── chat/            # conversa com o modelo
│   │   ├── llm.py       # OpenRouter (HTTP + streaming) e Chat (janela deslizante)
│   │   ├── memory.py    # memória manual (memory.md) no prompt de sistema
│   │   ├── greetings.py # saudações faladas ao iniciar (uma sorteada)
│   │   └── persona_eval.py  # eval OPCIONAL da persona contra o modelo real (python -m ultro.chat.persona_eval)
│   ├── actions/         # o que o código executa sem a LLM (e as ações que gravam algo, com confirmação)
│   │   ├── commands.py  # comandos por voz tratados antes da LLM: timers, tarefas, criar arquivo, comandos cadastrados, confirmação
│   │   ├── gate.py      # trava de confirmação por voz ("sim, pode ir") para ações que gravam algo
│   │   ├── timers.py    # timers, lembretes e Pomodoro (em memória)
│   │   ├── tasks.py     # tarefas em tasks.md (com confirmação)
│   │   ├── filewriter.py  # criar arquivo de texto novo em ULTRO_FILES_DIR (com confirmação, nunca sobrescreve)
│   │   ├── shell.py     # rodar só os comandos de comandos.txt (com confirmação, sem shell)
│   │   ├── files.py     # escrita atômica
│   │   └── abilities.py # lista única do que o Ultro faz (vira prompt e resposta de "o que você sabe fazer?")
│   ├── voice/           # áudio: ouvir, falar e saber quem fala
│   │   ├── asr.py       # reconhecedor Sherpa-ONNX (modelo, endpoint, idioma)
│   │   ├── tts.py       # voz: divide a resposta em frases e fala (Piper)
│   │   ├── bargein.py   # interrupção por voz (só fone): decide se o texto ouvido durante a fala é um pedido ou eco
│   │   ├── wake.py      # palavra de ativação (opcional)
│   │   └── voiceid.py   # Voice ID: só a sua voz confirma ações (python -m ultro.voice.voiceid)
│   ├── tools/           # ferramentas de LEITURA por gatilho (ver [ferramentas.md](ferramentas.md)); `__init__.py` tem a lista TOOLS
│   │   ├── clock.py, calc.py, weather.py, quotes.py, brasil.py   # hora, conta, clima, cotação, dados do Brasil
│   │   ├── web.py, http.py                  # busca na internet, páginas e o cliente HTTP comum
│   │   ├── gitlocal.py, github.py, packages.py   # git local, GitHub, pacotes
│   │   ├── docker.py, ports.py, logs.py, health.py, named.py     # ferramentas de desenvolvedor
│   │   ├── status.py, system.py             # estado da máquina
│   │   ├── arquivos.py                      # ler arquivos de ULTRO_FILES_DIR
│   │   └── lastcmd.py                       # saída dos últimos comandos executados
│   ├── claude/          # EXTRA opcional: Claude Code em segundo plano (ver [claude-code.md](claude-code.md))
│   │   ├── runner.py    # executor genérico de tarefas externas (não conhece o Claude)
│   │   ├── adapter.py   # como chamar o `claude -p` e entender a saída dele
│   │   └── router.py    # frases por voz, claude.txt e o texto falado
│   └── overlay/         # barra/painel de topo (--barra)
│       ├── __init__.py  # cliente: manda estado e nível ao processo da barra por um socket Unix
│       ├── bar.py       # processo da barra: janela Qt (layer-shell) com linha fina e painel
│       ├── layout.py    # geometria do painel (pura, testada): tamanhos, região do mouse, o que está sob o ponto
│       ├── hover.py     # quando o painel abre e fecha (atrasos e animação; puro, testado)
│       ├── levels.py, motion.py             # nível de áudio e suavização do medidor
│       └── __main__.py  # python -m ultro.overlay: demo sem microfone nem modelo
├── scripts/download-models.sh
├── scripts/install-hooks.sh, check-share-safety.sh, git-hooks/pre-push   # trava de push (suíte + gitleaks)
├── scripts/setup-barra.sh   # cria .venv-barra (só para --barra)
├── requirements-overlay.txt
├── tests/               # sem rede, sem modelo e sem som
├── models/              # modelos baixados (fora do git)
├── .env.example         # modelo de configuração (versionado)
├── .env                 # suas chaves (fora do git)
├── memory.example.md    # modelo da memória (versionado)
├── memory.md            # seus fatos pessoais (fora do git)
├── tasks.md             # suas tarefas (fora do git)
├── claude.example.txt   # modelo dos pedidos do extra Claude Code (versionado); claude.txt é o seu, fora do git
├── comandos.example.txt # modelo da lista de comandos por voz (versionado)
├── voiceid.json         # o cadastro da sua voz (fora do git; dado biométrico)
├── comandos.txt         # os comandos que você libera (fora do git)
├── logs.example.txt     # modelo da lista de logs (versionado); logs.txt é o seu (fora do git)
├── urls.example.txt     # modelo da lista de URLs do healthcheck (versionado); urls.txt é o seu (fora do git)
└── logs/                # ultro.log (fora do git)
```

**Por que essas pastas.** Eram 20 módulos soltos em `ultro/`. Regra para módulo novo: `core/` não depende de nada acima dele (config, log, redação, checagem); `chat/` é o que fala com o modelo; `actions/` é o que o código executa sem a LLM (tudo que grava ou roda algo passa pela trava `gate`); `voice/` é áudio (ouvir, falar, quem fala); `tools/` só lê dados externos. Os caminhos de `python -m` mudaram junto: `ultro.voice.voiceid` e `ultro.chat.persona_eval`.
