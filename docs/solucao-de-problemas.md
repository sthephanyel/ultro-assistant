# Travou esperando a resposta?

Volta ao [README](../README.md).


Enquanto o Ultro responde, o microfone descarta o áudio (meio duplex), então uma resposta que não chega parece travamento total. Indicadores no terminal: **`[ouvindo]`** = microfone aberto (some quando você começa a falar, e volta depois de cada resposta); **`[pensando...]`** = esperando a LLM; sem nenhum dos dois, o Ultro está falando e o microfone descarta o áudio. Duas proteções:

- **`[pensando...]`** aparece no terminal até o primeiro texto da resposta.
- **Prazo de 20 s para o primeiro texto** (`FIRST_TOKEN_TIMEOUT` em `ultro/chat/llm.py`). Estourou, aborta, mostra o erro e libera o microfone.

Por que o prazo ignora os keep-alives: o OpenRouter manda `: OPENROUTER PROCESSING` enquanto o provedor demora, e o timeout de socket antigo (60 s por leitura) era zerado a cada um, então um modelo em fila ou que "pensa" muito nunca estourava. Hoje o relógio é monotônico e não zera. Isso limita a espera, **não elimina a causa**: se estourar com frequência, a lentidão é do modelo, e o remédio é trocar `OPENROUTER_MODEL`. Passado o primeiro texto, uma resposta lenta não é cortada, só 20 s de silêncio total.

**Log:** `logs/ultro.log` (1 MB, 3 arquivos de rotação, fora do git; o caminho aparece ao iniciar). Para cada resposta registra o pedido (modelo, nº de mensagens, tamanho), o tempo até o primeiro texto, quantos keep-alives chegaram, o total, as falhas (HTTP, rede, prazo, voz) e quanto durou até o microfone ser liberado. **Nunca grava fala, resposta nem chave.** Para investigar uma trava:

```bash
grep -E "pedido enviado|primeiro texto|resposta completa|falha|encerrada" logs/ultro.log | tail -20
```

Muitos keep-alives antes do primeiro texto, ou `falha após 20.x s`, apontam o modelo. `resposta encerrada` bem depois de `resposta completa` aponta a voz (veja `falha na voz`).
