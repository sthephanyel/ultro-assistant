# Barra de estado e painel (opcional: `--barra`)

Volta ao [README](../README.md).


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

Como funciona: a barra é um processo à parte (`ultro/overlay/bar.py`) que só desenha. O Ultro manda estado e um número de 0 a 1 por um socket Unix em `$XDG_RUNTIME_DIR`, sem bloquear e ignorando erro: se a barra cair, o Ultro continua. Nada do que você diz ou ele fala trafega por lá; com o extra do Claude Code ligado, trafega também uma linha curta do que ele executa (veja [claude-code.md](claude-code.md)). O nível da voz sai do próprio áudio sintetizado, na hora em que toca (`play_with_levels`, em `tts.py`); o do microfone, de cada bloco de 100 ms do loop.

Por quê (decisões):
- **layer-shell**: é o protocolo que KDE, Sway e Hyprland oferecem para barras (sempre por cima, sem moldura, fora da barra de tarefas). O Qt não o expõe em Python, então `bar.py` chama a API C++ do `layer-shell-qt` por `ctypes`. Só Wayland; no GNOME puro não há layer-shell.
- **`.venv-barra` separado, Python 3.14**: o PySide6 6.12 em Python < 3.12 decrementa a contagem de `None` a cada método que retorna vazio (medido: -1000 a cada 1000 chamadas) e o processo cai em segundos. O `.venv` principal é 3.10. O `--check --barra` repete esse teste e avisa se o Python da barra é afetado.
- **PySide6 exatamente igual ao Qt do sistema** (`pacman -Q qt6-base`, hoje 6.12.0): o plugin layer-shell do sistema usa a API privada do Qt. Se o Qt do sistema atualizar, ajuste `requirements-overlay.txt` e rode o setup de novo; o `--check --barra` acusa a diferença.
- **processo e socket por pid**: a barra encerra sozinha se o Ultro morrer (kill -9 incluído) e apaga o socket; Ctrl+C e SIGTERM também fecham limpo.
- Desenho com `setBrush` + `drawRect`: o `fillRect(QRectF, gradiente)` do PySide6 derrubou o processo no Python 3.10.
