# Memória

Volta ao [README](../README.md).


Escreva fatos curtos em `memory.md` (modelo em `memory.example.md`; reinicie o Ultro depois de editar). O arquivo inteiro vai no prompt de sistema, depois da persona. Enquanto não houver fatos, nada é enviado.

Escreva os fatos na **terceira pessoa** ("O usuário se chama Ana"). Em primeira pessoa ("Meu nome é Ana") o modelo confundiu o usuário com ele mesmo e respondeu "Sou o Ultro… meu nome é Ana". O cabeçalho do bloco e a persona também deixam explícito que as notas descrevem o usuário e que o Ultro não tem sobrenome, cidade nem vida pessoal.

Por quê:
- **Só você escreve.** O modelo nunca grava: um erro do reconhecimento de voz viraria "fato" guardado. O projeto Ultron (referência) deixa o LLM gravar sem confirmação e apaga as entradas mais antigas em silêncio; aqui é o contrário.
- **Nada é cortado em silêncio.** Acima de 2000 caracteres o `--check` avisa e o arquivo continua indo inteiro; o custo em tokens de cada chamada é seu.
- **Fora do git.** Tem dados pessoais, e `memory.md` está no `.gitignore`. Os fatos vão ao provedor do OpenRouter a cada chamada (ver `OPENROUTER_DATA_COLLECTION`).
- **No prompt de sistema, não na fala.** O prefixo fica estável entre chamadas, o que permite cache quando o prompt crescer.
