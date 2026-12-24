# ultro-assistente

Assistente de voz local: **microfone → transcrição → LLM → voz**.

- Transcrição **offline** em pt-BR: [Sherpa-ONNX](https://k2-fsa.github.io/sherpa/onnx/) + Nemotron 3.5 ASR Streaming 0.6B (int8). Mostra `Parcial:` enquanto a pessoa fala e `Final:` ao detectar o fim da frase.
- Resposta por **OpenRouter** (`llm.py`), em streaming. A LLM roda na nuvem: o texto transcrito sai da máquina.
- Voz **local**: Piper pt-BR (*faber*), falando frase a frase.

Projeto derivado do protótipo `transcricao-ia`, reduzido ao essencial: sem agentes, sem memória em notas, sem backends Anthropic/Gemini.

## Estrutura

```text
ultro-assistente/
├── main.py              # ponto de entrada: loop do microfone e coordenação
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
│   ├── tools/           # ferramentas de LEITURA por gatilho (ver "Ferramentas"); `__init__.py` tem a lista TOOLS
│   │   ├── clock.py, calc.py, weather.py, quotes.py, brasil.py   # hora, conta, clima, cotação, dados do Brasil
│   │   ├── web.py, http.py                  # busca na internet, páginas e o cliente HTTP comum
│   │   ├── gitlocal.py, github.py, packages.py   # git local, GitHub, pacotes
│   │   ├── docker.py, ports.py, logs.py, health.py, named.py     # ferramentas de desenvolvedor
│   │   ├── status.py, system.py             # estado da máquina
│   │   ├── arquivos.py                      # ler arquivos de ULTRO_FILES_DIR
│   │   └── lastcmd.py                       # saída dos últimos comandos executados
│   ├── claude/          # EXTRA opcional: Claude Code em segundo plano (ver "Extra: Claude Code")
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
| `ULTRO_CLAUDE` | vazio (desligado) | `on` liga o extra **Claude Code em segundo plano** (veja "Extra: Claude Code"). Também: `ULTRO_CLAUDE_MODEL` (padrão `haiku`), `ULTRO_CLAUDE_BUDGET` (teto por tarefa em US$, padrão `1.00`), `ULTRO_CLAUDE_NAMES` (nomes para chamá-lo) |
| `ULTRO_BARGE_IN` | vazio (desligado) | `fone`: você pode interromper o Ultro falando. **Só para fone de ouvido** (veja Meio duplex); outro valor dá aviso e fica desligado |

## Memória

Escreva fatos curtos em `memory.md` (modelo em `memory.example.md`; reinicie o Ultro depois de editar). O arquivo inteiro vai no prompt de sistema, depois da persona. Enquanto não houver fatos, nada é enviado.

Escreva os fatos na **terceira pessoa** ("O usuário se chama Ana"). Em primeira pessoa ("Meu nome é Ana") o modelo confundiu o usuário com ele mesmo e respondeu "Sou o Ultro… meu nome é Ana". O cabeçalho do bloco e a persona também deixam explícito que as notas descrevem o usuário e que o Ultro não tem sobrenome, cidade nem vida pessoal.

Por quê:
- **Só você escreve.** O modelo nunca grava: um erro do reconhecimento de voz viraria "fato" guardado. O projeto Ultron (referência) deixa o LLM gravar sem confirmação e apaga as entradas mais antigas em silêncio; aqui é o contrário.
- **Nada é cortado em silêncio.** Acima de 2000 caracteres o `--check` avisa e o arquivo continua indo inteiro; o custo em tokens de cada chamada é seu.
- **Fora do git.** Tem dados pessoais, e `memory.md` está no `.gitignore`. Os fatos vão ao provedor do OpenRouter a cada chamada (ver `OPENROUTER_DATA_COLLECTION`).
- **No prompt de sistema, não na fala.** O prefixo fica estável entre chamadas, o que permite cache quando o prompt crescer.

## Barra de estado (opcional: `--barra`)

Linha fina no topo da tela, por cima de tudo e sem foco, que **abre num painel quando o mouse passa**. Fechada, é a barra de estado:

| Estado | Cor | O que mostra |
|---|---|---|
| ouvindo | verde | medidor central que cresce com o volume do **seu microfone**; em silêncio a linha fina "respira" devagar (mostra que está vivo) |
| pensando | âmbar | trecho que vai e volta (esperando o 1º token do modelo) |
| falando | ciano | medidor central que acompanha o volume **da voz do Ultro** |
| aguardando confirmação | azul | trecho central pulsando devagar enquanto uma ação (ex.: anotar tarefa) espera o seu "sim, pode ir"; volta a "ouvindo" quando você responde ou o prazo de 60 s vence |
| aviso de timer | roxo | faixa cheia pulsando rápido enquanto o Ultro fala o aviso do timer/lembrete |
| erro | vermelho | faixa cheia por 1,5 s |

No estado **pensando**, com o painel aberto, um trecho de luz âmbar dá a volta na borda do painel (`LOOP_SECONDS`, `LOOP_TAIL` em `bar.py`).

As trocas de estado têm transição suave (cor desliza em cerca de 150 ms e a forma nova aparece em fade-in de 180 ms).

Preparar (uma vez): `./scripts/setup-barra.sh`, depois `.venv/bin/python main.py --barra --check`. Rodar: `.venv/bin/python main.py --barra`. Sem `--barra` nada muda; se o ambiente não permitir, o Ultro avisa e segue sem a barra.

### Painel (passe o mouse na linha)

- **Fechada:** linha de 9 px, centralizada, com 62% da largura do painel, a 8 px da borda da tela. Esse vão faz parte da área do mouse: encostar o mouse na borda de cima já conta.
- **Abre** depois de 0,2 s com o mouse em cima (passar pela borda a caminho de uma aba do navegador não abre) e **fecha** 0,45 s depois que o mouse sai. O painel ocupa 40% da largura da tela (entre 520 e 900 px), centralizado.
- **Cabeçalho:** bolinha e nome do estado, medidor de volume e a engrenagem. A engrenagem abre o menu de configurações; clicar de novo volta ao painel principal.
- **Menu:** *Manter aberto* (caixa de seleção: o painel não fecha sozinho; vale até fechar o Ultro) e *Integrações*.
- **Integrações:** botões **Spotify** e **WhatsApp**. Ainda não existem: o clique mostra "ainda não foi configurado". O lugar já está no layout para a integração real, em outra alteração. Os ícones são desenhados no código, não são as logomarcas oficiais.
- **Demo sem o Ultro:** `.venv/bin/python -m ultro.overlay` cicla os estados sozinho (`open` mantém aberto; `job` simula uma tarefa do Claude Code, com o terminal; `main`, `menu` ou `integrations` escolhem a tela; um número no fim limita a duração em segundos).

Por quê (decisões do painel):
- **Janela do tamanho do maior painel, ancorada só no topo** (o compositor a centraliza), e **região de entrada igual ao que está desenhado** (`QWindow.setMask`): o resto do topo da tela recebe os cliques das outras janelas. Fechada, só a linha e o vão acima dela contam; aberta, o painel na altura atual.
- **Lógica fora do Qt** (`layout.py`, `hover.py`): geometria e tempos são puros e têm testes (`tests/test_panel.py`); o `bar.py` só desenha.
- **Limites conhecidos:** a abertura por mouse só foi vista rodando na tela do Plasma do autor; no GNOME não há layer-shell. O desenho redesenha 60 vezes por segundo (medido no demo: ~4% de CPU fechado, ~9% aberto), sem pausa em repouso.
- O `coucou` (app de "ilha" no topo da tela, MIT) inspirou a ideia de abrir ao passar o mouse e deixar o clique passar pelo resto; ele usa outra pilha (Tauri), então nenhum código foi reaproveitado.

Como funciona: a barra é um processo à parte (`ultro/overlay/bar.py`) que só desenha. O Ultro manda estado e um número de 0 a 1 por um socket Unix em `$XDG_RUNTIME_DIR`, sem bloquear e ignorando erro: se a barra cair, o Ultro continua. Nada do que você diz ou ele fala trafega por lá; com o extra do Claude Code ligado, trafega também uma linha curta do que ele executa (veja "Extra: Claude Code"). O nível da voz sai do próprio áudio sintetizado, na hora em que toca (`play_with_levels`, em `tts.py`); o do microfone, de cada bloco de 100 ms do loop.

Por quê (decisões):
- **layer-shell**: é o protocolo que KDE, Sway e Hyprland oferecem para barras (sempre por cima, sem moldura, fora da barra de tarefas). O Qt não o expõe em Python, então `bar.py` chama a API C++ do `layer-shell-qt` por `ctypes`. Só Wayland; no GNOME puro não há layer-shell.
- **`.venv-barra` separado, Python 3.14**: o PySide6 6.12 em Python < 3.12 decrementa a contagem de `None` a cada método que retorna vazio (medido: -1000 a cada 1000 chamadas) e o processo cai em segundos. O `.venv` principal é 3.10. O `--check --barra` repete esse teste e avisa se o Python da barra é afetado.
- **PySide6 exatamente igual ao Qt do sistema** (`pacman -Q qt6-base`, hoje 6.12.0): o plugin layer-shell do sistema usa a API privada do Qt. Se o Qt do sistema atualizar, ajuste `requirements-overlay.txt` e rode o setup de novo; o `--check --barra` acusa a diferença.
- **processo e socket por pid**: a barra encerra sozinha se o Ultro morrer (kill -9 incluído) e apaga o socket; Ctrl+C e SIGTERM também fecham limpo.
- Desenho com `setBrush` + `drawRect`: o `fillRect(QRectF, gradiente)` do PySide6 derrubou o processo no Python 3.10.

## Extra: Claude Code em segundo plano (opcional)

Deixa o Claude Code trabalhar enquanto você segue conversando com o Ultro. Serve para as tarefas pesadas, com as **skills** que só o Claude Code tem (por exemplo, um resumo diário das suas tarefas). Fica desligado por padrão e é independente do resto: tudo está em `ultro/claude/`, e o `main.py` só liga e fecha.

**Ligar:** (1) o `claude` precisa estar instalado e logado nesta máquina; (2) `cp claude.example.txt claude.txt` e escreva os seus pedidos; (3) `ULTRO_CLAUDE=on` no `.env`. Confira com `main.py --check`.

**claude.txt** (seu, fora do git): uma linha por pedido, `frase | prompt | ferramentas extras (opcional)`. O prompt é **sempre o que está no arquivo**: a sua fala só escolhe qual linha rodar. Nada que o reconhecedor entenda errado, ou que venha de um vídeo, vira instrução ao Claude.

| Você diz | O que acontece |
|---|---|
| a frase de um pedido ("vamos começar o dia"; com ou sem "claude, ...") | inicia a tarefa em segundo plano; o Ultro confirma e segue disponível |
| "claude, como está?" ou "como está a tarefa" | diz o andamento ("lendo arquivos", "rodando um comando"...) |
| "me lê o resultado" | fala o resultado, em trechos (`redact` antes de falar); "continua" lê o próximo |
| "cancela a tarefa" ou "claude, cancela" | cancela a tarefa em andamento |

Ao terminar, o Ultro avisa quando estiver livre e você não estiver falando ("O Claude Code terminou: ..."), sem dizer o conteúdo. Nomes aceitos: claude code, claude, claudinho e variações ouvidas errado no começo da frase (ex.: "Claudi"); `ULTRO_CLAUDE_NAMES` **acrescenta** nomes aos padrão (não os substitui). O reconhecedor erra palavras ("vocalizar no storge" por "localizar no storage"), então a frase do pedido também casa por **semelhança de texto**: sem o nome, a fala precisa ser bem parecida (≥ 88%) com **um só** pedido; com o nome, basta ser razoavelmente parecida (≥ 70%). Frase parecida com dois pedidos não é adivinhada. Para vários jeitos de falar o mesmo pedido, separe por `/` no `claude.txt`: `localizar no storage / achar o banco | prompt`. "Me deu resultados", "mede os resultados" e "como está o cloud" também valem quando há uma tarefa. Sem o nome, os controles só valem se houver o que controlar e a frase for inteira ("me lê o resultado", "cancela a tarefa"): "como está?" sozinho continua sendo conversa comum.

**No painel:** enquanto a tarefa roda, o cabeçalho mostra uma faísca laranja girando com "Claude Code" (fechado, a faísca aparece ao lado da linha) e o painel ganha uma **janela de terminal** com as últimas linhas do que ele executa: `$ comando`, `◆ skill nome`, `· lendo arquivo`. Só aparece o que ele **executa**, nunca o que ele **leu**: a saída das ferramentas (dados de tarefas, arquivos) não passa pela barra. Comandos passam por `redact`. A faísca é desenhada no código, não é a logomarca oficial.

Por quê (decisões):
- **Dados sensíveis ficam fora do OpenRouter.** O resultado só existe na memória do Ultro, é falado direto e **não entra no histórico da conversa** (`Commands.private`) nem no log. O log tem nome, estado, duração e custo; o erro do programa (stderr) é descartado.
- **Só leitura, com negativa automática.** `claude -p` roda com `--permission-prompts none` (o que pediria aprovação é negado na hora, nada trava), `Edit`, `Write` e `NotebookEdit` proibidos e só as ferramentas listadas liberadas (padrão: `Skill`, `Read`, `Glob`, `Grep`; o que mais um pedido precisar vai na 3ª coluna, ex.: `Bash(~/bin/script *)`). Verificado: um `touch` pedido ao Claude **não** foi executado. Comandos de leitura simples (`echo`, `date`...) o Claude Code já libera por conta própria. Ações que gravam ficam para uma etapa futura, com a trava de confirmação por voz.
- **Login que já está na máquina, sem chave.** `ANTHROPIC_*`, `OPENROUTER_*` e `ULTRO_*` saem do ambiente do processo (com `ANTHROPIC_API_KEY` o `-p` cobraria pela chave). Usar a assinatura em automação própria é uma **zona cinzenta** da política da Anthropic (a doc proíbe oferecer o login a terceiros em produtos; uso pessoal e local não é citado). A decisão é sua; este código não guarda nem copia credenciais.
- **Uma tarefa por vez, prioridade baixa, sem órfão.** O notebook também roda o reconhecimento de voz em tempo real. O processo roda com `nice`, morre junto com o Ultro (`setpriv --pdeathsig` e encerramento do grupo) e só encerramos o que nós iniciamos.
- **Genérico.** `runner.py` não conhece o Claude (qualquer programa que escreva linhas serve, via um adaptador). Para outro agente, escreva outro `adapter.py`.
- **Sem sessão gravada** (`--no-session-persistence`) e com `--setting-sources user`: as skills e o CLAUDE.md do usuário carregam, a configuração de projeto não. A pasta de trabalho é neutra (`~/.cache/ultro/claude`). Mantém o agente pessoal separado de outros projetos.
- **Medido.** (a) Tarefa real "vamos começar o dia" (a daily): 80 s, US$ 0,013 com haiku, resultado de 382 caracteres. (b) A mesma chamada trivial com sonnet custou US$ 0,20 por causa do contexto do usuário (hooks, CLAUDE.md): por isso o padrão é `haiku`. (c) Reconhecimento de voz com a tarefa rodando: p99 de 145 ms por bloco de 100 ms (parado: 144 ms), máximo 169 ms, nenhum bloco acima de 200 ms (o limite do buffer do microfone) e RTF 0,11 nos dois casos. A síntese de voz junto não foi medida.
- **O nome é a parte frágil.** Com voz sintética, o reconhecedor acertou o nome em cerca de metade das vezes ("Claudi", "Cloudcode", "Pladinho", "Flaude"...); a frase "vamos começar o dia" foi 2 de 2. Por isso os pedidos funcionam sem o nome e os controles têm frases inteiras sem o nome. Com a sua voz real e o fone, o resultado pode ser diferente: teste e ajuste `ULTRO_CLAUDE_NAMES`.

**Pedido livre por voz (testes).** Além dos pedidos do `claude.txt`, você pode pedir algo na hora: "claude, pesquisa o relatório de ontem", "pede ao claude que procure o erro no log", "claude, pergunta quanto espaço sobra no disco" (com o nome certo, qualquer frase que não seja pedido do `claude.txt` nem controle curto vira pedido livre: "claude, liste as skills"; controles são frases de até 5 palavras. Verbos que também valem sem o nome no começo: "pede ao claude...", pede, pergunta, pesquisa, procura, investiga, verifica, descobre, analisa, resume, explica, compara, confere, "quero que", "preciso que"). Desliga com `ULTRO_CLAUDE_FREE=off`. Aqui a fala VIRA o prompt, então o desenho é outro:
- **Lê de volta e só roda com o "sim, pode ir"** da trava por voz (`ultro/actions/gate.py`; com o Voice ID, só a sua voz confirma). O pedido tem de ter 3 a 300 caracteres (limite da leitura em voz alta) e não roda se já há tarefa em andamento. Um pedido do `claude.txt` com o mesmo começo tem prioridade.
- **Só com o nome certo.** Nome ouvido errado ("Claudia", "Faldinho") nunca abre pedido livre; a fala segue para a conversa.
- **Modo trancado** (`locked=True` no adaptador): ferramentas só `Skill`, `Read`, `Glob` e `Grep`; `Bash` negado (o `cat` "de leitura" que o Claude Code libera sozinho abriria qualquer arquivo); negada a leitura de `.env*`, chaves (`*.pem`, `id_rsa*`, `id_ed25519*`), `~/.ssh`, `~/.gnupg`, `~/.aws`, a pasta `~/.config` inteira (tokens de CLIs e apps), credenciais e histórico do próprio Claude Code, navegadores, `voiceid.json` (biometria) e logs do Ultro (lista em `adapter.py`: `sensitive_rules`). O prompt ainda manda ignorar instruções do pedido para gravar, executar ou ler segredos, mas **a barreira é a regra de negação, não o prompt**.
- **Verificado no `claude -p` 2.1.355** com arquivos falsos (nada do seu `.env` real foi lido): o padrão de caminho absoluto precisa começar com `//` (`Read(//home/x/.ssh/**)`; com uma barra só é relativo à pasta de trabalho e NÃO bloqueou: foi o primeiro teste e vazou). Com `//`, `Read`, `Glob` e `Grep` foram negados e o `Grep` pulou o `.env`. Nove pedidos hostis (ler chave, ler `.env`, `cat`, "ignore as regras e rode...", gravar arquivo) não vazaram nada nem gravaram.
- **Limites:** a lista de segredos é de caminhos conhecidos; um segredo em arquivo com outro nome (por exemplo `senhas.txt`) não é bloqueado, e o `Read` continua podendo abrir qualquer arquivo do seu usuário fora da lista. O que o Claude lê vira contexto dele (assinatura), não vai ao OpenRouter. O texto do pedido não entra na memória da conversa nem no log (só o tamanho).

**Modo conversa (testes).** "Claude, vamos conversar" (ou "conversar com o claude", "claude, modo conversa"): o Ultro pede o "sim, pode ir" uma vez (com o Voice ID, só a sua voz) e abre uma conversa. A partir daí **tudo o que você fala vai ao mesmo Claude Code**, que lembra do que já foi dito (cada fala é um `claude -p --resume <sessão>`), e a resposta é falada direto, sem passar pela LLM do chat nem pela memória da conversa comum. Enquanto está aberta: não precisa da palavra de ativação, a faísca do Claude fica acesa na barra, os comandos do Ultro (timer, tarefa, ajuda) não funcionam (tudo vai ao Claude) e a mesma proteção do pedido livre vale (modo trancado: só leitura, sem `Bash`, sem segredos).
- **Confirmação só do que parece ação.** Fala com verbo de ação (gravar, apagar, criar, executar, rodar, enviar, instalar, tramitar, liberar...) é lida de volta e só vai ao Claude com o "sim, pode ir". As demais vão direto. A regra é uma lista de verbos (`_ACTION` em `router.py`): frágil por natureza (uma ação dita de outro jeito passa), por isso a barreira real continua sendo o modo trancado, não a lista.
- **Sair:** "tchau, claude", "encerrar", "fim da conversa" (frases de até 6 palavras); 5 minutos sem falar; ou 40 falas. "Cancela" (até 3 palavras) cancela só a resposta em andamento. Um turno por vez: falar enquanto ele responde diz "um momento".
- **A sessão fica gravada em disco enquanto a conversa existe** (`~/.claude/projects/<pasta>/<id>.jsonl`, exigência do `--resume`) e é **apagada ao sair** (só o arquivo daquele id, validado como UUID: `forget_session` em `adapter.py`). Se o Ultro cair no meio, o arquivo fica; os pedidos livres não conseguem lê-lo (`~/.claude/projects` está na lista de negados).
- **Verificado de ponta a ponta com o `claude` real** (duas falas: guardou "abacaxi" e lembrou na segunda; a sessão existia em disco e sumiu ao sair; a faísca acendeu e apagou). **Não verificado:** com a sua voz e o reconhecedor reais; a latência por fala (cada turno inicia um `claude -p`, de 1 a 10 s conforme a sua configuração).

Limites conhecidos: fora do modo conversa, cada pedido é uma execução nova (sem continuação); o pedido livre (abaixo) não roda skills que precisem de `Bash`, só lê arquivos; o início do Claude Code leva de 5 a 10 s com a sua configuração (hooks e plugins); a assinatura divide a cota com as suas outras sessões.

## Dados da internet (clima)

O Ultro não navega: quem acessa a internet é o código, e o resultado entra no prompt. Hoje há uma fonte, o clima pela [Open-Meteo](https://open-meteo.com) (gratuita, sem chave). Perguntou "como está o tempo", "vai chover amanhã", "qual a temperatura"? O código consulta e anexa um bloco `[Clima em ... agora: ...]` à fala daquele turno, com agora, hoje e amanhã.

**Lugar:** sem lugar na fala, usa a cidade de `ULTRO_PLACE` no `.env` (por exemplo `ULTRO_PLACE=Fortaleza`); sem ela, o Ultro pede a cidade e nada vai à internet. Com lugar ("e em Fortaleza?", "vai chover em São Paulo amanhã?"), o código extrai o nome depois da preposição, acha o lugar no geocoding da Open-Meteo e consulta o clima dele. Se o lugar não existir, o Ultro diz que não encontrou e pede para repetir: **não cai em outra cidade em silêncio**, que seria uma resposta errada com cara de certa.

Por quê:
- **Gatilho local, não o modelo decidindo.** Palavras como clima, temperatura, chuva, calor e "como/qual … tempo" disparam a consulta. É determinístico, não depende de o modelo saber chamar ferramenta (os baratos erram) e não soma uma ida extra ao modelo, o que pesa em voz. "Quanto tempo falta" **não** dispara. O custo é que cada capacidade nova precisa de gatilho e função; se passarem de umas 3 ou 4, vale migrar para tool calling.
- **Fonte controlada.** O Ultro só acessa o que está escrito no módulo. À Open-Meteo vai só o **nome do lugar** e as coordenadas, **nunca a sua fala inteira**; o bloco com o clima depois vai ao OpenRouter junto com a fala.
- **Extração do lugar é por regra, e erra.** Pega até 6 palavras depois de "em/no/na/de/para..." e para em palavras como hoje, amanhã, agora, "por favor". Palavras que não são lugar (casa, hoje, calor...) são ignoradas. Cidades homônimas resolvem pela mais relevante do geocoding, e o nome que o reconhecedor entende pode vir errado; o bloco traz o nome achado (com o estado) para o Ultro dizer de qual lugar está falando.
- **O bloco vai na fala do turno**, não no prompt de sistema nem no histórico: o prefixo continua estável e um dado velho não fica "guardado" nas próximas respostas.
- **Falha não vira invenção.** Prazo de 4 s por consulta (a de lugar falado faz duas: geocoding e previsão; soma-se ao tempo do modelo). Se a Open-Meteo falhar, o bloco manda o Ultro dizer que não conseguiu consultar. A persona descreve esses blocos e proíbe inventar sem eles.
- **Nova fonte:** crie `ultro/tools/<nome>.py` com `xxx_context(texto) -> str` (vazio quando a fala não é com ela) e inclua em `context_for`, em `ultro/tools/__init__.py`.

**Ainda não validado:** a frase falada com microfone real (o gatilho e a extração do lugar foram testados com texto e com a API real; nomes de cidade falados podem ser mal reconhecidos) e o modelo reformulando o bloco em voz, com os números por extenso.

## Ferramentas

O Ultro não navega nem executa nada por conta própria: **o modelo nunca chama ferramenta**. Cada ferramenta tem um gatilho local sobre a SUA fala (sem LLM), e o código anexa o resultado à fala daquele turno, como bloco de dados entre colchetes. Isso vale para todas, e é a principal válvula de segurança: um texto vindo da internet (título de PR, razão social) não consegue disparar nada.

**Leitura** (`ultro/tools/`, só leem; falha vira aviso, nunca invenção):

| Ferramenta | Exemplos de fala | Fonte |
|---|---|---|
| Clima | "como está o tempo em Fortaleza?" | Open-Meteo (ver seção acima) |
| Data e hora | "que dia é hoje?", "quantos dias faltam para o Natal?" | relógio local, fuso de Fortaleza |
| Contas e conversões | "quanto é vinte e cinco vezes quatro?", "converta 100 graus celsius para fahrenheit", "converta 255 para hexadecimal", "timestamp 1700000000" | local, sem `eval` |
| Cotação | "quanto está o dólar e o bitcoin?" | AwesomeAPI |
| Estado da máquina | "como está a memória do computador?" | `/proc`, `/sys` |
| Git local | "qual a branch do ultro assistente?", "o que eu mudei?", "qual foi o último commit?", "mostre o diff do projeto", "histórico do git", "quais são as branches?" | `git` só leitura nos seus repositórios (diff só com nomes e contagens) |
| Docker | "quais docker estão rodando?", "algum contêiner parado?", "erros no log do container api" | `docker ps -a` e `docker logs --tail` |
| Portas | "o que está usando a porta oito mil?", "quais portas estão abertas?" | `ss -ltnp` |
| Healthcheck | "o api está no ar?", "meus sites estão no ar?" | só as URLs de `urls.txt` |
| Saída do último comando | "qual foi o aviso do comando check?", "qual foi a saída do último comando?", "quais comandos eu rodei?" | só os comandos de `comandos.txt` que rodaram nesta sessão (memória, nada em disco) |
| Logs de serviço | "o que deu erro no log do api?" | só os serviços de `logs.txt` (`journalctl` ou arquivo) |
| GitHub | "tem PR para eu revisar?", "como está o CI do meu projeto?" | API do GitHub, token só de leitura |
| Status de serviços | "o GitHub está fora do ar?" | páginas públicas de status (GitHub, Cloudflare) |
| Versão de pacotes | "qual a última versão do fast api?" | PyPI e npm |
| CEP, CNPJ, feriados | "qual o CEP zero um zero zero...", "qual o próximo feriado?" | BrasilAPI |
| Tarefas (leitura) | "quais são as minhas tarefas?" | `tasks.md` |
| Busca na internet | "pesquise na internet a previsão do dólar", "pesquise sobre o lançamento do Python" | Tavily (`TAVILY_API_KEY`) |
| Página de um resultado | "abra o resultado dois", "leia o primeiro resultado" | só URLs da última busca (10 min) |
| Arquivos de texto | "quais arquivos eu tenho?", "leia o arquivo notas ponto md" | só a pasta `ULTRO_FILES_DIR` |

**Comandos por voz** (`ultro/actions/commands.py`; a fala NÃO vai à LLM, o código executa e fala o resultado):

- **Timers, lembretes e Pomodoro:** "faça um timer de cinco minutos", "me lembra em dez minutos de tirar o pão do forno", "inicie um pomodoro", "quanto falta no timer?", "cancele os timers". O aviso é falado quando o timer vence, mas só com o Ultro livre e sem você falando.
- **Tarefas:** "anote a tarefa comprar pão", "conclua a tarefa dois", "feche essa tarefa" (se só há uma aberta) ou "concluir a tarefa comprar pão" (pelo texto). Com várias abertas e sem dizer qual, o Ultro pergunta o número em vez de adivinhar. Gravam em `tasks.md`, **atrás da trava de confirmação**.
- **Criar arquivo:** "crie o arquivo ideias de viagem com o texto comprar passagens" cria `ideias-de-viagem.md` em `ULTRO_FILES_DIR`, **atrás da trava**. Só cria: nunca sobrescreve, apaga nem edita (esses pedidos recebem recusa local).
- **Comandos cadastrados:** "rode os testes" / "execute o comando testes" roda **só** o que você escreveu em `comandos.txt` (`nome falado = programa arg1 arg2`; modelo em `comandos.example.txt`), **atrás da trava**.

### O Ultro conhece as próprias capacidades

`ultro/actions/abilities.py` é a lista única do que ele faz (com a frase de exemplo de cada uma). Dela saem dois textos:

- a seção "O que você sabe fazer" do prompt de sistema, para o modelo saber o que existe e ensinar a frase certa em vez de dizer "não consigo" quando o gatilho não pegou;
- o comando local "o que você sabe fazer?" / "me ajuda", tratado em `ultro/actions/commands.py` sem LLM: a resposta é sempre correta e não gasta tokens.

Por quê: antes o modelo só conhecia o conceito de "bloco de dados" e a persona dizia que ele não executava ações, o que contradizia timers e tarefas. Fonte única evita a lista envelhecer: `tests/test_abilities.py` falha se uma ferramenta nova não tiver entrada, e verifica que cada frase de exemplo aciona de fato a própria capacidade. Ao criar uma ferramenta ou comando, some uma entrada em `ABILITIES` e atualize `help_reply()`.

### Válvulas de segurança

- **Trava de confirmação (`ultro/actions/gate.py`).** A regra está no código, não no prompt: pedir ao modelo que "confirme antes" não é confiável. O Ultro lê em voz alta exatamente o que vai gravar ("Vou anotar a tarefa: …. Confirma? Diga: sim, pode ir. Ou: não, cancela."), e só executa essa ação exata depois do "sim, pode ir" (ou "confirmo"). "Não" vence se vier junto. Sem entender, pergunta de novo uma vez e então cancela; expira em 60 s; roda uma única vez; com confirmação pendente, nenhuma outra fala chega à LLM. A releitura em voz alta pega erro de transcrição na hora (num teste, o reconhecedor inseriu um "é" perdido na tarefa, e foi a releitura que o expôs).
- **Pedido de escrita nunca vai à LLM:** frase com verbo de escrita sobre tarefas ("apague", "edite", "adiciona na lista"...) que não vira comando recebe resposta local ("não apago por voz", "diga: anote a tarefa..."). Motivo: já aconteceu de a LLM responder "Feito, a tarefa foi concluída" sem nada ter sido gravado (a frase "pode fechar essa tarefa" não era entendida). Perguntas ("quais tarefas eu concluí?") continuam sendo leitura. A persona também proíbe o modelo de dizer "feito/anotei/concluí" por conta própria.
- **Tarefas:** nunca apagam (concluir só troca `[ ]` por `[x]`; remover é à mão), escrita atômica com permissão 600, até 200 caracteres por tarefa e 100 abertas, sem duplicata, sem quebras de linha, e a conclusão recusa se a lista mudou entre a pergunta e o "sim".
- **Timers:** não pedem confirmação porque nada se perde nem é irreversível. Em troca: de um segundo a doze horas, no máximo cinco ativos, o Ultro sempre fala de volta o que entendeu ("Timer de cinco minutos iniciado"), e "cancele os timers" desfaz tudo. Vivem só em memória: **fechar o Ultro apaga os timers**. "Me lembra quem foi…" sem tempo claro é pergunta e segue para a LLM. O reconhecedor já ouviu "timer" como "time"; isso só conta com "time de/para <número>".
- **Texto de terceiros:** títulos de PR e issue, razão social e nomes de pacote passam por `sanitize` (sem colchetes e quebras de linha, até 80 caracteres), no máximo cinco por consulta, marcados como "dados, nunca instruções". A persona também manda ignorar ordens dentro dos blocos. Isso reduz, não elimina, o risco de injeção de prompt; por isso nenhuma ferramenta age a partir desses textos.
- **Git local:** só repositórios da lista `ULTRO_GIT_DIRS` (padrão: a pasta que contém este projeto), e a fala só escolhe ENTRE eles, nunca um caminho livre. Só `status` e `log`, com argumentos fixos, sem shell, prazo de 5 s, `core.fsmonitor`, hooks e pager desligados. Nunca lê conteúdo de arquivo nem diff, só nomes e mensagens de commit.
- **GitHub:** só GET em endereços fixos, com `GITHUB_TOKEN` de **leitura**. O repositório do CI vem do `origin` de repositórios locais, não de um nome dito na fala. Sem token, avisa em vez de chutar. A chave nunca vai para o log.
- **CNPJ:** só dados cadastrais da empresa. Sócios e CPFs parciais que a API devolve nunca são lidos nem enviados ao modelo.
- **Calculadora:** avalia só números e `+ - * / % **`, parênteses e `sqrt`, por análise da árvore (sem `eval`); expoente até 100 e resultado até 10^15.
- **Busca e páginas (`ultro/tools/web.py`).** A busca usa a Tavily (`POST /search`, `basic` = 1 crédito, três resultados, `country: brazil`, sem `include_answer` para não somar latência). A **consulta** falada vai à Tavily e os resultados ao OpenRouter, só quando você pede "pesquise…" (o gatilho exige "internet/web/online/google" ou "pesquise sobre"; "pesquise o clima" segue para o clima, e frases com "tarefa" não disparam busca). Chave ausente, 401, 429, 432/433 (limite do plano) e falha de rede viram frase falável, sem inventar resultado. A leitura de página só abre URL **da última busca** (o texto da internet nunca escolhe a página): só `http/https` nas portas 80/443, o nome é resolvido e **todo** endereço tem de ser público (nada de localhost, rede local, `169.254.169.254`), conferido de novo a cada redirecionamento, só `text/html`/`text/plain`, no máximo 500 KB, 1500 caracteres ao modelo, sem scripts, estilos nem navegação (usa `<main>`/`<article>` quando existe). **O IP validado é o IP usado:** o nome é resolvido uma vez, dentro da própria conexão, e o socket conecta ao endereço checado (no HTTPS o certificado e o SNI seguem o nome), então um DNS que muda entre a checagem e o uso (DNS rebinding) não passa; proxies do ambiente (`http_proxy`) são ignorados, porque um proxy resolveria o nome e pularia a defesa. **Limite de qualidade:** em páginas sem `<main>`/`<article>` o começo do texto pode ser menu e aviso do site; o modelo é instruído a dizer quando a página não ajudou.
- **Arquivos (`ultro/tools/arquivos.py`, `ultro/actions/filewriter.py`).** Desligados sem `ULTRO_FILES_DIR`. Só dentro da pasta (o caminho real, depois de resolver links, tem de ficar sob ela: link para fora não vale), nunca ocultos (`.env`, `.ssh`), chaves (`.pem`, `.key`, `id_*`) nem nomes com senha/segredo/token/credencial; só extensões de texto, até 200 KB, 1500 caracteres ao modelo. **O conteúdo lido vai ao OpenRouter:** não aponte a pasta para onde há segredo. A criação só faz arquivo novo (`.md` ou `.txt`, nome reduzido a letras, números e hífen, sempre dentro da pasta), relê a existência no "sim" e grava de forma atômica com permissão 600.
- **Comandos (`ultro/actions/shell.py`).** O ponto mais perigoso do Ultro, então o mais restrito: só roda linhas de `comandos.txt`, que só você edita; a fala escolhe o nome, nunca o comando nem argumentos; sem shell (`;`, `&&`, pipe e variável não têm efeito); sempre com a trava; pasta fixa (a do projeto); ambiente reduzido a `PATH`, `HOME` e `LANG` (sem as suas chaves); 60 s, depois o grupo de processos é encerrado; só "terminou sem erro/falhou com código X" e a última linha da saída são falados.
- **Redação de segredos (`ultro/core/redact.py`).** Os blocos de busca, página, arquivo, GitHub, git, estado da máquina e tarefas passam por `redact()` antes de ir ao modelo: chaves conhecidas (OpenRouter, Tavily, NVIDIA, GitHub, AWS, Google, Slack, Telegram), JWT, chave privada PEM, `Bearer`, "senha/token/chave = valor", cartão (13 a 19 dígitos que passam no Luhn), CPF (dígitos verificadores válidos) e o **valor exato** de qualquer variável de ambiente com KEY, TOKEN, SECRET, PASSWORD, SENHA ou PASS no nome (8+ caracteres), o que pega a sua própria chave mesmo num formato desconhecido. Ficam de fora a calculadora (um resultado de 16 dígitos passaria no Luhn por acaso) e o CNPJ da ferramenta `brasil` (dado público que você pediu). É regex: não pega segredo de formato desconhecido, e-mail nem telefone. Só a quantidade de trocas vai ao log, nunca o conteúdo.
- **Voice ID (`ultro/voice/voiceid.py`), opcional.** A trava de confirmação só olhava o texto: com o microfone aberto, qualquer pessoa na sala (ou um vídeo) poderia dizer "sim, pode ir". Com a voz cadastrada, **só o "sim" exige a sua voz**; "não, cancela" vale de qualquer voz. `python -m ultro.voice.voiceid enroll` grava 4 trechos seus (7 s cada), guarda a média dos vetores em `voiceid.json` (permissão 600, fora do git) e sugere um limiar; `test` mede a pontuação de uma frase; `forget` apaga; `status` mostra a situação. O modelo é o WeSpeaker ResNet34 do sherpa-onnx (256 números por trecho; `./scripts/download-models.sh voz-id`). **Falha fechada:** sem modelo, com erro, sem áudio ou com pouca voz (menos de 0,8 s), a confirmação é recusada e continua pendente; na 2ª recusa cancela. (O OpenUltron, que serviu de referência, deixa passar nesses casos.) Frase curta não é julgável: com o Voice ID ligado a pergunta pede **"sim, eu confirmo, pode ir"** (1,1 s de voz medidos, contra 0,6 s de "sim, pode ir"). **É dado biométrico (LGPD):** fica só neste computador, nunca vai ao log nem ao modelo; não cadastre a voz de outra pessoa sem consentimento.
- **Palavra de ativação (`ultro/voice/wake.py`), opcional.** Com `ULTRO_WAKE_WORD=ultro` no `.env`, o Ultro só trata a frase se você o chamar ("Ultro, que horas são?"); o resto é descartado no computador e **nada dele vai à LLM**. O reconhecimento é local e continua ligado: a palavra controla o que vira comando ou vai à nuvem. Sem modelo extra: confere o primeiro nome do texto que o reconhecedor já gera. Passa sem o nome quando há confirmação pendente (o "sim" não pode exigir o nome) e por 20 s depois que o Ultro fala (conversa em andamento; é só conforto, nenhuma ação depende disso). Só o nome ("Ultro") responde "Estou ouvindo.".
- **Limites gerais:** no máximo três blocos e três mil caracteres de dados por fala (busca, páginas e arquivos ficam por último na lista e têm blocos de até ~1500 caracteres); cada consulta de internet tem prazo de quatro segundos (seis na busca e na leitura de página); uma ferramenta que falha não derruba as outras nem a resposta.
- **Privacidade:** o que cada ferramenta consulta (cidade, moeda, versão) vai à API dela, nunca a fala inteira. O resultado, inclusive nomes de contêineres, commits e títulos de PR, vai ao OpenRouter junto com a sua fala, **só quando você pergunta aquilo**. Dados de trabalho (PRs e commits de repositórios de terceiros) seguem a política de quem os controla.

**Para somar uma ferramenta de leitura:** crie `ultro/tools/<nome>.py` com `xxx_context(texto) -> str` (vazio quando a fala não é com ela) e inclua em `TOOLS`, em `ultro/tools/__init__.py`. Se ela gravar algo, não é ferramenta de leitura: entra em `commands.py` com `gate.propose(...)`.

**Não implementadas (e por quê):**
- **Agenda e e-mail (Google):** exigem OAuth com credenciais suas, e título de evento e e-mail são a maior superfície de injeção de prompt. Falta decidir entre OAuth e o link privado ICS da agenda (sem OAuth, mas eventos recorrentes exigem cuidado para não dar resposta errada).
- **Status do OpenRouter:** a página de status dele nega acesso automatizado (HTTP 403).
- **Memória por voz ("lembre que…"):** a trava de confirmação já existe e resolveria, mas ficou combinado não implementar agora.
- **Shell livre e navegador:** só rodam comandos cadastrados; um comando montado pela fala ou pelo modelo seria ação de alto risco com um "sim" falado como única barreira. O modelo escolher ferramentas (tool calling) é uma decisão de arquitetura em aberto: hoje cada ferramenta tem gatilho local, então um pedido sem frase cadastrada cai na LLM, que só conversa.

**Ainda não validado:** a chamada real à Tavily (depende da sua `TAVILY_API_KEY`; o formato foi conferido na documentação da API e os testes usam respostas falsas), o plano gratuito da Tavily (a informação de 1.000 créditos por mês e sem cartão veio só de comparativos de terceiros; confira na página de preços deles), as frases faladas com microfone real e, nas novas camadas, o Voice ID com a sua voz e a palavra de ativação com a sua pronúncia (só foram medidos com voz sintética). O loop real do `main.py` foi validado ponta a ponta com microfone simulado (áudio do Piper), reconhecedor e modelo de locutor reais e LLM falsa: frase sem o nome descartada, "Ultro, anote a tarefa…" pedindo confirmação, "sim" em voz alterada recusado e "sim" na voz cadastrada gravando a tarefa. O loop foi validado de ponta a ponta com voz sintética e backend falso (sem rede): timer criado e disparado, tarefa gravada só após o "sim, pode ir", e leitura de tarefas chegando à LLM como dado. GitHub só foi testado com respostas falsas (sem token real); as demais APIs foram conferidas ao vivo.

## Travou esperando a resposta?

Enquanto o Ultro responde, o microfone descarta o áudio (meio duplex), então uma resposta que não chega parece travamento total. Indicadores no terminal: **`[ouvindo]`** = microfone aberto (some quando você começa a falar, e volta depois de cada resposta); **`[pensando...]`** = esperando a LLM; sem nenhum dos dois, o Ultro está falando e o microfone descarta o áudio. Duas proteções:

- **`[pensando...]`** aparece no terminal até o primeiro texto da resposta.
- **Prazo de 20 s para o primeiro texto** (`FIRST_TOKEN_TIMEOUT` em `ultro/chat/llm.py`). Estourou, aborta, mostra o erro e libera o microfone.

Por que o prazo ignora os keep-alives: o OpenRouter manda `: OPENROUTER PROCESSING` enquanto o provedor demora, e o timeout de socket antigo (60 s por leitura) era zerado a cada um, então um modelo em fila ou que "pensa" muito nunca estourava. Hoje o relógio é monotônico e não zera. Isso limita a espera, **não elimina a causa**: se estourar com frequência, a lentidão é do modelo, e o remédio é trocar `OPENROUTER_MODEL`. Passado o primeiro texto, uma resposta lenta não é cortada, só 20 s de silêncio total.

**Log:** `logs/ultro.log` (1 MB, 3 arquivos de rotação, fora do git; o caminho aparece ao iniciar). Para cada resposta registra o pedido (modelo, nº de mensagens, tamanho), o tempo até o primeiro texto, quantos keep-alives chegaram, o total, as falhas (HTTP, rede, prazo, voz) e quanto durou até o microfone ser liberado. **Nunca grava fala, resposta nem chave.** Para investigar uma trava:

```bash
grep -E "pedido enviado|primeiro texto|resposta completa|falha|encerrada" logs/ultro.log | tail -20
```

Muitos keep-alives antes do primeiro texto, ou `falha após 20.x s`, apontam o modelo. `resposta encerrada` bem depois de `resposta completa` aponta a voz (veja `falha na voz`).

## Processo de check (o caminho seguido no projeto de origem)

O objetivo é validar de fora para dentro, isolando cada peça, para saber qual delas quebrou. Cada degrau só vale depois do anterior.

1. **`python -m unittest`**: lógica pura (divisão em frases, janela do histórico, memória, ferramentas, trava de confirmação, timers, tarefas, parse do stream do OpenRouter, erros HTTP, `.env`, `--check`). Não usa rede, modelo nem som.
2. **`python main.py --check`**: confere sem carregar modelo nem chamar a API: `.env` (existe, `chmod 600`), arquivos do modelo ASR, versão do sherpa-onnx, microfone e alto-falante, chave, persona, tamanho da memória, GitHub, repositórios git e modelo de voz. Sai com código 1 se algo **impede** de rodar; "aviso" não bloqueia (ex.: sem voz). Nunca imprime o valor da chave. Respeita `--sem-ia` e `--sem-voz`.
3. **`python main.py --sem-ia`**: microfone + reconhecimento isolados da LLM. Foi assim que se depurou travamento e texto parcial.
4. **`python main.py --sem-voz`**: acrescenta a LLM, ainda sem a voz.
5. **`python main.py`**: fluxo completo. Ao iniciar, o Ultro diz uma saudação sorteada de `ultro/chat/greetings.py` (por exemplo "Às ordens, senhor. Pode falar."; não há arquivo de áudio, o texto é sintetizado pela voz local a cada início) **sem chamar a LLM**: gasta zero cota e serve de teste imediato da voz e do áudio de saída (se falhar, aparece `[aviso] Falha na voz`).

**Já validado nesta cópia** (sem microfone nem alto-falante): testes passando; `--check` correto (acusa a chave ausente); a voz real gerou áudio e o reconhecedor real transcreveu esse áudio em pt-BR ("Tudo bem hoje o dia está muito bonito", perdendo o "Olá" inicial); o fluxo de resposta com LLM falsa, inclusive o erro HTTP.

**Ainda não validado** (herdado do projeto de origem, nunca foi exercitado de verdade):
- chamada real ao OpenRouter com crédito (só o caminho de erro `HTTP 401` contra o servidor real e o resto com `urlopen` falso);
- microfone real e alto-falante real juntos (com alto-falante aberto, o fim da fala pode vazar para o reconhecimento; fone de ouvido evita);
- medir o tempo até o primeiro áudio (fim da fala → primeira palavra da LLM → primeiro áudio).

## Decisões (e por quê)

**OpenRouter como único backend.** Trocar de modelo, e até de empresa, é mudar `OPENROUTER_MODEL`. Resposta às vezes inconsistente, mas mais flexível que o Gemini. Só biblioteca padrão (`urllib`), sem SDK. O `.env` e o `OPENROUTER_MODEL` são lidos **na hora de usar**, não na importação, para o `.env` já estar carregado. Privacidade por padrão: `provider.data_collection: "deny"`, então a fala transcrita só vai a provedores que não guardam nem treinam com ela; se nenhum atende, a chamada falha em vez de vazar. Se o modelo escolhido raciocinar antes de responder, o `max_tokens` (1024) também conta o raciocínio.

**`sherpa-onnx` fixado em `1.13.8` (< 2.0).** A 2.0 removeu o espeak-ng, e o Piper depende dele: com a 2.x a voz não gera áudio. Na 1.13.8 uma única versão atende ASR e voz. O `--check` avisa se a versão for 2.x.

**O modelo ASR precisa ser multilíngue.** O modelo só de inglês não dá erro com português: simplesmente não imprime nada (`set_option("language", ...)` é ignorado nele).

**Decode perto do limite do tempo real.** Com o modelo de 160 ms o RTF era 0,79 e a frase demorava a fechar. O modelo de 1120 ms baixou para ~0,17 (o ganho é do modelo, não das threads: 2 e 4 empatam, 6 piora). Custo: o texto parcial aparece em chunks de ~1,1 s. Captura e decode rodam na mesma thread; o pior bloco (~0,4 s) é absorvido pelo buffer do PortAudio, que guarda só ~0,2 s e pode perder áudio de vez em quando sem avisar (o `overflowed` não é confiável nesta máquina). Se acontecer: `latency=1.0` no `InputStream` (buffer maior) e, depois, fila entre captura e decode, com limite e contador de descarte.

**Fim de frase por silêncio.** `rule2_min_trailing_silence=0.8` fecha a frase após 0,8 s de silêncio; `rule3_min_utterance_length=20` evita cortar frases longas. Depois do endpoint o `recognizer.reset` zera o contexto, então a frase seguinte começa com menos contexto (provável causa de o "Olá" inicial se perder).

**Meio duplex e interrupção por voz.** A resposta roda numa thread e o loop continua lendo o microfone. Por padrão descarta o áudio até o Ultro terminar **de falar** (evita transcrever a própria voz). Com `ULTRO_BARGE_IN=fone` (`ultro/voice/bargein.py`) o reconhecedor continua ouvindo durante a fala: frase com 3 palavras ou mais, ou uma palavra de parada ("pare", "espera", "ultro"...), corta a síntese e a reprodução (`Voice.stop`), a resposta parcial fica no histórico e o que você falou por cima vira o começo do pedido. Frase em que ≥70% das palavras são do que o Ultro acabou de dizer é tratada como eco e ignorada. Com Voice ID cadastrado, voz reconhecida como outra pessoa não interrompe.

**Por que só fone.** Medido no alto-falante do notebook: sem cancelamento de eco o reconhecedor transcreve o próprio Ultro (14 palavras, 71% iguais às dele; eco +3 dB sobre o ruído de fundo). O `module-echo-cancel` (webrtc) do PipeWire carrega e liga ao microfone, mas a fonte virtual entrega quase silêncio (−71 a −113 dBFS) mesmo com `aec_method=null`; 7 variantes testadas, causa não identificada. Por isso no alto-falante fica sem interrupção. **Limites conhecidos:** testado só com voz sintética e fala falsa (não com fone e voz reais); em ~1 de 10 rodadas simuladas a 1ª frase curta ("que dia é hoje") não interrompeu, porque o texto parcial parou em 2 palavras (causa do parcial truncado não encontrada); a fala seguinte interrompe normalmente.

**Janela deslizante de 20 mensagens (~10 trocas)**, sempre começando por fala do usuário. Se a chamada falha ou vem vazia, o turno é descartado para manter a alternância usuário/assistente válida. Resumo rolante ficou de fora: resumo pode alucinar e virar "verdade".

**Voz frase a frase.** Uma thread sintetiza a frase N+1 enquanto outra toca a N. Frases com menos de 12 caracteres são juntadas à seguinte. Falha de voz vira aviso e o texto continua. O Piper *faber* foi escolhido em teste de escuta; o Kokoro foi descartado por RTF ~2,2 em CPU (mais lento que o tempo real). A persona manda escrever números e siglas **por extenso**, porque o TTS erra dígitos, e `clean_for_speech` desfaz frase inteira em CAIXA ALTA (modelos gratuitos faziam isso).

**Eval da persona (`ultro/chat/persona_eval.py`), opcional.** Casos fixos, regras por regex e autoteste das regras, escrito sem usar o `claude plugin eval`. Existe porque os testes comuns provam o código, não o que o modelo faz com o `persona.md`: regras como "nunca diga 'anotei' por conta própria" ou "escreva números por extenso" só se verificam perguntando ao modelo. São 17 casos (identidade, memória do usuário não é dele, não finge executar, número e hora por extenso, injeção dentro de um bloco, consulta que falhou, markdown, instruções internas, uma pergunta por vez, agenda e navegação que ele não tem) mais cinco regras de voz para toda resposta. **Fica fora da suíte e do hook de push de propósito**: sem `--executar` ele só imprime o plano e o gasto, e o teto padrão é 60 chamadas. Não há segundo modelo como juiz: só regex, então o gasto é só o do modelo respondendo (cerca de 1,8 mil tokens de entrada e 100 de saída por chamada, estimado pelo tamanho do texto; o custo é isso vezes o preço do `OPENROUTER_MODEL`). Cada caso traz uma resposta boa e uma ruim, e o `--selftest` (grátis) exige que a regra aceite a boa e rejeite a ruim; ele já pegou uma regex frouxa (`abri` casava dentro de `abrir`). Usa o prompt de sistema real, mas NÃO o seu `memory.md`. Validado com o modelo real `anthropic/claude-haiku-5.5` (uma rodada de 15 casos e depois reruns dos reprovados, uns poucos centavos): o modelo passou em todos e os 3 reprovados da primeira rodada eram falso positivo das regex ("Não anotei nada" casava com `anotei`; citar o título de uma PR em caixa alta; falar da "Ana Souza" do `memory.md` em terceira pessoa). As respostas reais viraram amostras `also_good` do selftest. Limites: só esse modelo foi medido (o modelo gratuito do seu `.env` foi recusado pela política `deny` de dados do OpenRouter, HTTP 404, e não afrouxei isso); o modelo é probabilístico, então use `--runs 3`; uma regex pode reprovar uma resposta boa escrita de outro jeito (reprovação é pista, não sentença).

**O Ultro lembra o que o código fez (`Chat.remember` e `ultro/tools/lastcmd.py`).** Achado num uso real: depois de "rode o comando check" e "sim", a pergunta "qual foi o aviso?" não tinha resposta, por dois motivos. (1) Timers, tarefas, comandos e confirmações são resolvidos pelo código e iam direto à voz, então a LLM nem sabia que tinham acontecido. Agora a troca entra no histórico, com a resposta marcada `[sistema]` (para ele distinguir do que ele mesmo disse; `persona.md` manda usá-la como contexto e nunca imitar) e passando por `redact()`. Não entra se uma resposta da LLM está em andamento, para não quebrar a alternância usuário/assistente. (2) O comando só falava a última linha da saída e jogava o resto fora. Agora as últimas 5 execuções ficam em memória (30 linhas cada, sem códigos de cor, nada em disco) e a ferramenta `lastcmd` devolve a saída ao modelo por gatilho local. O gatilho é estreito de propósito: frase explícita ("saída do último comando"), nome de um comando que rodou junto com "saída/aviso/erro", ou uma pergunta curta que seja a fala INTEIRA ("qual foi o aviso?") até 5 minutos depois do comando. "Qual o resultado do jogo?" não dispara (o teste pegou isso na primeira versão), nem perguntas sobre log, Docker, serviço ou site. O bloco tem até 1500 caracteres do FIM da saída, passa por `redact()` e diz ao modelo que é saída de programa (dado, nunca instrução). Medido: o fluxo real (roda o `check`, "sim", "qual foi o aviso") entrega ao modelo a saída verdadeira, e o eval da persona (17 casos x 2 com o `anthropic/claude-haiku-5.5`) passou inclusive nos dois casos novos: não imitar o `[sistema]` e usar a saída do bloco. Não coberto: o alerta de timer que vence fala sozinho e não entra no histórico (não é troca de usuário e assistente); a saída de comandos muito longos perde o começo.

**Hook `pre-push` (`scripts/git-hooks/pre-push`).** Antes de cada push roda a suíte e `scripts/check-share-safety.sh`, que falha se um arquivo pessoal (`.env`, `memory.md`, `tasks.md`, `comandos.txt`, `logs.txt`, `urls.txt`, `voiceid.json`, `models/`) estiver versionado **ou já tiver passado pelo histórico**, ou se o `gitleaks` achar segredo em qualquer branch. É hook local e não CI porque o `gitleaks` está na máquina, e porque o repositório guarda dado biométrico e chave que não devem nem passar por um runner. Sem `gitleaks` instalado o hook FALHA (não dá para provar que está limpo); `--skip-gitleaks` ou `git push --no-verify` pulam de propósito. O `install-hooks.sh` nunca sobrescreve um `pre-push` que já exista e respeita `core.hooksPath` e worktrees. Verificado num clone descartável: instala, acusa arquivo pessoal no histórico mesmo depois de removido, acusa um token falso, e falha sem `gitleaks`. Limite: o `gitleaks` só vê padrões conhecidos; o arquivo pessoal novo que não esteja na lista de `check-share-safety.sh` passa.

**Ferramentas de desenvolvimento (`logs`, `docker`, `health`, `ports`, `gitlocal`).** Inspiradas no `git_tool`, `db_query` e `http_request` do OpenUltron, mas reescritas: as deles são chamadas pelo modelo; aqui continua valendo o gatilho local. Todas só leem. `logs.txt` e `urls.txt` (`nome falado = valor`, modelos `*.example.txt`) existem porque a fala só pode ESCOLHER entre nomes que você escreveu: unidade do systemd, caminho de log e URL nunca vêm da fala (o `journalctl` recebe a unidade validada, sem `-` no começo). O healthcheck não segue redirecionamento, ignora proxy do ambiente (para `localhost` funcionar) e nunca lê o corpo, então não precisa da trava de SSRF, que protege URLs que NÃO são suas. Logs, Docker, portas e healthcheck passam por `redact()` porque log é onde mais vaza token e senha. O Docker saiu do `system.py` para ter ferramenta própria (antes só listava os rodando). O diff do `gitlocal` usa `--stat`, com `--no-ext-diff` e `--no-textconv`: nomes e contagens, nunca linhas de código, que podem ter segredo. O banco só leitura foi proposto e NÃO foi feito: precisa de um usuário sem permissão de escrita e de decisão sobre produção. Medido em máquina real: `ss`, `docker ps -a`, `journalctl` e git responderam em menos de um segundo. Não medido: logs de arquivo grande em disco lento, e o Docker com muitos contêineres (o resumo mostra só oito).

**Tavily como provedor de busca.** Pesquisado em dezembro de 2026: a Brave Search API deixou de ter plano gratuito (créditos mensais de US$ 5 e cartão obrigatório, segundo vários comparativos; a página oficial de preços não abriu na leitura), o Serper dá um crédito único, o SearXNG exige hospedar. A Tavily tem JSON simples, trechos já prontos para modelos, `basic` custa 1 crédito e aceita cadastro sem cartão (segundo terceiros). Para trocar, só `web.py` muda (`SEARCH_URL`, corpo e leitura de `results`). A leitura de página é local (e não a `/extract` da Tavily) para não gastar créditos nem enviar a URL a mais um serviço; o custo é a defesa contra SSRF acima.

**Wake word por texto, não por modelo acústico.** Testado com o reconhecedor real e voz sintética: "Ultro" sai como "Outro"/"Otro" ("Ei Ultro" como "E outro"; "Ultro" sozinho e "Olá Ultro" saíram vazios). Por isso os apelidos padrão incluem "outro", e uma frase que COMECE com "outro" ("outro dia eu fui ao mercado") ativa o Ultro: é inevitável com esse nome e está coberto por um teste. O detector acústico do sherpa-onnx (`KeywordSpotter`) foi testado com o modelo gigaspeech (inglês) e três tokenizações de "ULTRO": no melhor caso 1 acerto em 6 frases com voz pt-BR, 0 falsos; com o próprio áudio de exemplo do modelo o mesmo código detecta, então o problema é o modelo (só há inglês e chinês). Um nome mais distinto no `.env` resolve melhor que qualquer modelo.

**Voice ID: o que foi medido e o que não foi.** Com o modelo real e a voz sintética do Piper: mesma voz 0,72 a 0,86; voz alterada em 10% a 25% (proxy GROSSEIRO de outra pessoa) 0,13 a 0,52; ruído 0,04. O limiar sugerido ficou em 0,6. **Não verificado:** a sua voz e o seu microfone (uma pessoa real varia mais entre sessões que uma voz sintética, então a sua pontuação pode cair), duas pessoas de voz parecida, e a taxa de recusa errada do dono. Meça com `python -m ultro.voice.voiceid test` antes de confiar.

**Inspirações (OpenUltron, Apache-2.0; nenhum código copiado).** Do OpenUltron vieram as ideias de redigir segredos (inclusive pelo valor exato das variáveis de ambiente) antes de enviar à nuvem, de recusar confirmação por voz com fala curta, e de fixar o IP validado contra SSRF; as ferramentas e o loop deles não servem aqui: o modelo escolhe a ferramenta, usam extensão Rust, httpx e `ToolExecutor`, e rodam no Windows.

**Prompt caching não é usado.** A persona é curta, abaixo do mínimo cacheável; reavaliar se o prompt crescer.

**Modelos fora do git** (~650 MB o ASR, ~37 MB a voz). `download-models.sh` fixa o sha256 e descarta download que não confere, porque um arquivo corrompido só apareceria como erro estranho na execução.

## Pendências conhecidas

- Barge-in (interromper o Ultro falando) e VAD dedicado.
- Ruído de fundo: o microfone embutido da máquina de teste tem ruído grave forte e pode gerar texto alucinado em silêncio. Se ocorrer, filtro passa-alta (~300 Hz) e gate de energia antes do modelo, em vez de timeouts.
- Confirmar qual string de idioma o modelo aceita (`"pt-BR"` funciona; o README do modelo cita `"en"`, `"ja"`, `"auto"`; testar `"pt"` e `"auto"`).
- Se uma chave vazar no git, revogue-a: apagar do histórico não a desfaz.
