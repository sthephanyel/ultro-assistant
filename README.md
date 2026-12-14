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
│   ├── audio/
│   │   ├── asr.py       # reconhecedor Sherpa-ONNX (modelo, endpoint, idioma)
│   │   └── tts.py       # voz: divide a resposta em frases e fala (Piper)
│   ├── llm.py           # OpenRouter (HTTP + streaming) e Chat (janela deslizante)
│   ├── check.py         # python main.py --check
│   ├── config.py        # leitura do .env
│   ├── log.py           # log de diagnóstico em logs/ultro.log
│   ├── memory.py        # memória manual (memory.md) no prompt de sistema
│   ├── tools/           # dados externos por gatilho (hoje: clima de Recife)
│   └── persona.md       # quem é o Ultro e como deve falar (editar não exige Python)
├── scripts/download-models.sh
├── tests/               # sem rede, sem modelo e sem som
├── models/              # modelos baixados (fora do git)
├── .env.example         # modelo de configuração (versionado)
├── .env                 # suas chaves (fora do git)
├── memory.example.md    # modelo da memória (versionado)
├── memory.md            # seus fatos pessoais (fora do git)
└── logs/                # ultro.log (fora do git)
```

## Como rodar

Requisitos: Linux, **Python 3.10+**, microfone, chave do [OpenRouter](https://openrouter.ai). Se faltar o PortAudio: `sudo apt install libportaudio2`.

```bash
python3.10 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
./scripts/download-models.sh            # ASR (~475 MB) e voz (~20 MB), com sha256 conferido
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

Configuração no `.env` (variável já exportada no terminal vence o arquivo; valor vazio é ignorado):

| Variável | Padrão | Uso |
|---|---|---|
| `OPENROUTER_API_KEY` | — | obrigatória |
| `OPENROUTER_MODEL` | `anthropic/claude-haiku-5.5` | trocar de modelo é só mudar esta linha |
| `OPENROUTER_DATA_COLLECTION` | `deny` | `deny` só usa provedores que não guardam nem treinam com seus dados; modelos gratuitos costumam exigir `allow` |

## Memória

Escreva fatos curtos em `memory.md` (modelo em `memory.example.md`; reinicie o Ultro depois de editar). O arquivo inteiro vai no prompt de sistema, depois da persona. Enquanto não houver fatos, nada é enviado.

Escreva os fatos na **terceira pessoa** ("O usuário se chama Ana"). Em primeira pessoa ("Meu nome é Ana") o modelo confundiu o usuário com ele mesmo e respondeu "Sou o Ultro… meu nome é Ana". O cabeçalho do bloco e a persona também deixam explícito que as notas descrevem o usuário e que o Ultro não tem sobrenome, cidade nem vida pessoal.

Por quê:
- **Só você escreve.** O modelo nunca grava: um erro do reconhecimento de voz viraria "fato" guardado. O projeto Ultron (referência) deixa o LLM gravar sem confirmação e apaga as entradas mais antigas em silêncio; aqui é o contrário.
- **Nada é cortado em silêncio.** Acima de 2000 caracteres o `--check` avisa e o arquivo continua indo inteiro; o custo em tokens de cada chamada é seu.
- **Fora do git.** Tem dados pessoais, e `memory.md` está no `.gitignore`. Os fatos vão ao provedor do OpenRouter a cada chamada (ver `OPENROUTER_DATA_COLLECTION`).
- **No prompt de sistema, não na fala.** O prefixo fica estável entre chamadas, o que permite cache quando o prompt crescer.

## Dados da internet (clima)

O Ultro não navega: quem acessa a internet é o código, e o resultado entra no prompt. Hoje há uma fonte, o clima pela [Open-Meteo](https://open-meteo.com) (gratuita, sem chave). Perguntou "como está o tempo", "vai chover amanhã", "qual a temperatura"? O código consulta e anexa um bloco `[Clima em ... agora: ...]` à fala daquele turno, com agora, hoje e amanhã.

**Lugar:** sem lugar na fala, usa **Recife (PE)**, o padrão (`DEFAULT_PLACE` em `ultro/tools/weather.py`). Com lugar ("e em Fortaleza?", "vai chover em São Paulo amanhã?"), o código extrai o nome depois da preposição, acha o lugar no geocoding da Open-Meteo e consulta o clima dele. Se o lugar não existir, o Ultro diz que não encontrou e pede para repetir: **não cai em Recife em silêncio**, que seria uma resposta errada com cara de certa.

Por quê:
- **Gatilho local, não o modelo decidindo.** Palavras como clima, temperatura, chuva, calor e "como/qual … tempo" disparam a consulta. É determinístico, não depende de o modelo saber chamar ferramenta (os baratos erram) e não soma uma ida extra ao modelo, o que pesa em voz. "Quanto tempo falta" **não** dispara. O custo é que cada capacidade nova precisa de gatilho e função; se passarem de umas 3 ou 4, vale migrar para tool calling.
- **Fonte controlada.** O Ultro só acessa o que está escrito no módulo. À Open-Meteo vai só o **nome do lugar** e as coordenadas, **nunca a sua fala inteira**; o bloco com o clima depois vai ao OpenRouter junto com a fala.
- **Extração do lugar é por regra, e erra.** Pega até 6 palavras depois de "em/no/na/de/para..." e para em palavras como hoje, amanhã, agora, "por favor". Palavras que não são lugar (casa, hoje, calor...) são ignoradas. Cidades homônimas resolvem pela mais relevante do geocoding, e o nome que o reconhecedor entende pode vir errado; o bloco traz o nome achado (com o estado) para o Ultro dizer de qual lugar está falando.
- **O bloco vai na fala do turno**, não no prompt de sistema nem no histórico: o prefixo continua estável e um dado velho não fica "guardado" nas próximas respostas.
- **Falha não vira invenção.** Prazo de 4 s por consulta (a de lugar falado faz duas: geocoding e previsão; soma-se ao tempo do modelo). Se a Open-Meteo falhar, o bloco manda o Ultro dizer que não conseguiu consultar. A persona descreve esses blocos e proíbe inventar sem eles.
- **Nova fonte:** crie `ultro/tools/<nome>.py` com `xxx_context(texto) -> str` (vazio quando a fala não é com ela) e inclua em `context_for`, em `ultro/tools/__init__.py`.

**Ainda não validado:** a frase falada com microfone real (o gatilho e a extração do lugar foram testados com texto e com a API real; nomes de cidade falados podem ser mal reconhecidos) e o modelo reformulando o bloco em voz, com os números por extenso.

## Travou esperando a resposta?

Enquanto o Ultro responde, o microfone descarta o áudio (meio duplex), então uma resposta que não chega parece travamento total. Indicadores no terminal: **`[ouvindo]`** = microfone aberto (some quando você começa a falar, e volta depois de cada resposta); **`[pensando...]`** = esperando a LLM; sem nenhum dos dois, o Ultro está falando e o microfone descarta o áudio. Duas proteções:

- **`[pensando...]`** aparece no terminal até o primeiro texto da resposta.
- **Prazo de 20 s para o primeiro texto** (`FIRST_TOKEN_TIMEOUT` em `ultro/llm.py`). Estourou, aborta, mostra o erro e libera o microfone.

Por que o prazo ignora os keep-alives: o OpenRouter manda `: OPENROUTER PROCESSING` enquanto o provedor demora, e o timeout de socket antigo (60 s por leitura) era zerado a cada um, então um modelo em fila ou que "pensa" muito nunca estourava. Hoje o relógio é monotônico e não zera. Isso limita a espera, **não elimina a causa**: se estourar com frequência, a lentidão é do modelo, e o remédio é trocar `OPENROUTER_MODEL`. Passado o primeiro texto, uma resposta lenta não é cortada, só 20 s de silêncio total.

**Log:** `logs/ultro.log` (1 MB, 3 arquivos de rotação, fora do git; o caminho aparece ao iniciar). Para cada resposta registra o pedido (modelo, nº de mensagens, tamanho), o tempo até o primeiro texto, quantos keep-alives chegaram, o total, as falhas (HTTP, rede, prazo, voz) e quanto durou até o microfone ser liberado. **Nunca grava fala, resposta nem chave.** Para investigar uma trava:

```bash
grep -E "pedido enviado|primeiro texto|resposta completa|falha|encerrada" logs/ultro.log | tail -20
```

Muitos keep-alives antes do primeiro texto, ou `falha após 20.x s`, apontam o modelo. `resposta encerrada` bem depois de `resposta completa` aponta a voz (veja `falha na voz`).

## Processo de check (o caminho seguido no projeto de origem)

O objetivo é validar de fora para dentro, isolando cada peça, para saber qual delas quebrou. Cada degrau só vale depois do anterior.

1. **`python -m unittest`**: lógica pura (divisão em frases, janela do histórico, memória, parse do stream do OpenRouter, erros HTTP, `.env`, `--check`). Não usa rede, modelo nem som.
2. **`python main.py --check`**: confere sem carregar modelo nem chamar a API: `.env` (existe, `chmod 600`), arquivos do modelo ASR, versão do sherpa-onnx, microfone e alto-falante, chave, persona, tamanho da memória e modelo de voz. Sai com código 1 se algo **impede** de rodar; "aviso" não bloqueia (ex.: sem voz). Nunca imprime o valor da chave. Respeita `--sem-ia` e `--sem-voz`.
3. **`python main.py --sem-ia`**: microfone + reconhecimento isolados da LLM. Foi assim que se depurou travamento e texto parcial.
4. **`python main.py --sem-voz`**: acrescenta a LLM, ainda sem a voz.
5. **`python main.py`**: fluxo completo. Ao iniciar, o Ultro diz "Às ordens, senhor. Pode falar." **sem chamar a LLM**: gasta zero cota e serve de teste imediato da voz e do áudio de saída (se falhar, aparece `[aviso] Falha na voz`).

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

**Meio duplex.** A resposta roda numa thread e o loop continua lendo o microfone, mas descarta o áudio até o Ultro terminar **de falar**. Evita estouro do buffer e transcrever a própria voz. Custo: não dá para interromper o Ultro falando (barge-in, ainda não feito).

**Janela deslizante de 20 mensagens (~10 trocas)**, sempre começando por fala do usuário. Se a chamada falha ou vem vazia, o turno é descartado para manter a alternância usuário/assistente válida. Resumo rolante ficou de fora: resumo pode alucinar e virar "verdade".

**Voz frase a frase.** Uma thread sintetiza a frase N+1 enquanto outra toca a N. Frases com menos de 12 caracteres são juntadas à seguinte. Falha de voz vira aviso e o texto continua. O Piper *faber* foi escolhido em teste de escuta; o Kokoro foi descartado por RTF ~2,2 em CPU (mais lento que o tempo real). A persona manda escrever números e siglas **por extenso**, porque o TTS erra dígitos, e `clean_for_speech` desfaz frase inteira em CAIXA ALTA (modelos gratuitos faziam isso).

**Prompt caching não é usado.** A persona é curta, abaixo do mínimo cacheável; reavaliar se o prompt crescer.

**Modelos fora do git** (~650 MB o ASR, ~37 MB a voz). `download-models.sh` fixa o sha256 e descarta download que não confere, porque um arquivo corrompido só apareceria como erro estranho na execução.

## Pendências conhecidas

- Barge-in (interromper o Ultro falando) e VAD dedicado.
- Ruído de fundo: o microfone embutido da máquina de teste tem ruído grave forte e pode gerar texto alucinado em silêncio. Se ocorrer, filtro passa-alta (~300 Hz) e gate de energia antes do modelo, em vez de timeouts.
- Confirmar qual string de idioma o modelo aceita (`"pt-BR"` funciona; o README do modelo cita `"en"`, `"ja"`, `"auto"`; testar `"pt"` e `"auto"`).
- Hook de `pre-push` com `gitleaks` (existia no projeto de origem) ainda não foi portado. Se a chave vazar, revogue-a: apagar do git não a desfaz.
