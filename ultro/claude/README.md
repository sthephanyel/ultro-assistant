# ultro/claude: Claude Code em segundo plano (extra opcional)

Descrição completa, como ligar, decisões e medições: seção **"Extra: Claude Code em segundo plano"** do README da raiz.

- `runner.py`: executor genérico (uma tarefa por vez, `nice`, morte junto com o pai, resultado só em memória). Não conhece o Claude.
- `adapter.py`: monta o `claude -p` (só leitura, sem chaves, sem sessão gravada) e converte a saída `stream-json` em eventos.
- `router.py`: lê `claude.txt`, entende as frases e os nomes, e decide o texto falado. O prompt vem do arquivo; a única exceção é o pedido livre, que a fala vira prompt só depois de lida de volta e confirmada pela trava, no modo `locked` (sem Bash, sem ler segredos).
- Modo conversa (`router.py`): sessão `--resume`, apagada ao sair (`adapter.forget_session`); descrição na seção do README da raiz.
- `__init__.py`: `from_env()`, o único ponto que o resto do Ultro usa.

Regra para mudar: nada daqui pode mandar o conteúdo de uma tarefa para a LLM do chat, para o log ou para a barra (só a linha do que está sendo executado).
