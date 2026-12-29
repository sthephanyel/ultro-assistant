"""Lista única do que o Ultro sabe fazer. Dela saem DOIS textos, para nunca divergirem:

- a seção "O que você sabe fazer" do prompt de sistema (o modelo passa a conhecer as
  capacidades e a frase certa de cada uma);
- a resposta falada do comando local "o que você sabe fazer?" (ultro/actions/commands.py), que não
  passa pela LLM e portanto é sempre correta.

Ao criar uma ferramenta nova em ultro/tools/__init__.py (ou um comando novo), some uma
entrada aqui: tests/test_abilities.py falha se a chave faltar ou se a frase de exemplo
não acionar a própria capacidade.
"""

from __future__ import annotations

import re

from ultro.core.ptnum import plain

# chave (nome em TOOLS, "timers", "filewrite" ou "shell") -> (o que faz, frases de exemplo, escritas como se fala)
ABILITIES: dict[str, tuple[str, tuple[str, ...]]] = {
    "clock": ("dizer hora, data, dia da semana e contar dias", ("que horas são?", "quantos dias faltam para o Natal?")),
    "calc": ("fazer contas, porcentagens, conversões de unidade e de base", ("quanto é quinze por cento de duzentos?",)),
    "weather": ("dizer o clima e a previsão, da sua cidade ou de outro lugar", ("como está o tempo em Fortaleza?",)),
    "quotes": ("consultar a cotação de dólar, euro e bitcoin", ("qual a cotação do dólar?",)),
    "brasil": ("consultar CEP, CNPJ e feriados nacionais", ("qual o próximo feriado?",)),
    "packages": ("dizer a última versão de um pacote do PyPI ou do npm", ("qual a última versão do pacote requests?",)),
    "status": ("dizer se o GitHub ou a Cloudflare estão fora do ar", ("o GitHub está fora do ar?",)),
    "github": ("listar pull requests, issues e o resultado do CI no GitHub", ("tenho pull requests abertas?",)),
    "gitlocal": ("mostrar o status, o último commit, o resumo do diff, o histórico e as branches dos repositórios locais",
                 ("o que eu mudei no repositório?", "qual foi o último commit?", "mostre o diff do projeto", "quais são as branches?")),
    "system": ("dizer o estado do computador: memória, processador, disco e bateria", ("como está o computador?",)),
    "docker": ("dizer quais contêineres Docker estão rodando, parados ou reiniciando e os erros do log de um contêiner",
               ("quais docker estão rodando?", "algum contêiner parado?")),
    "ports": ("dizer o que está escutando em uma porta ou quais portas estão abertas",
              ("o que está usando a porta oito mil?", "quais portas estão abertas?")),
    "health": ("dizer se um site ou serviço que você cadastrou em urls.txt está no ar", ("meus sites estão no ar?",)),
    "lastcmd": ("dizer a saída, o aviso ou o erro do último comando cadastrado que você rodou, e quais comandos rodou",
                ("qual foi a saída do último comando?", "quais comandos eu rodei?")),
    "logs": ("mostrar os erros recentes no log de um serviço que você cadastrou em logs.txt", ("o que deu erro no log do api?",)),
    "tasks": ("ler a lista de tarefas, anotar uma tarefa e concluir uma pelo número, com confirmação por voz",
              ("quais são as minhas tarefas?", "anote a tarefa comprar pão")),
    "websearch": ("pesquisar na internet e ler os principais resultados (a consulta vai à Tavily)",
                  ("pesquise na internet a previsão do dólar para amanhã", "pesquise sobre o lançamento do Python")),
    "autosearch": ("buscar sozinho na internet quando você pergunta sobre algo de hoje ou recente que nenhuma outra ferramenta responde "
                   "(a pergunta vai à Tavily; some com ULTRO_AUTO_SEARCH=off)",
                   ("quem ganhou o jogo ontem?", "o comércio vai abrir na quinta-feira?")),
    "webfetch": ("abrir e resumir uma página dos resultados da última busca", ("abra o resultado dois", "leia o primeiro resultado")),
    "files": ("listar e ler arquivos de texto da sua pasta de arquivos", ("quais arquivos eu tenho?", "leia o arquivo notas")),
    "filewrite": ("criar um arquivo de texto novo na sua pasta de arquivos, com confirmação por voz",
                  ("crie o arquivo ideias com o texto comprar um domínio",)),
    "shell": ("rodar um comando que você cadastrou no arquivo comandos.txt, com confirmação por voz", ("rode o comando testes",)),
    "telegram": ("mandar uma mensagem para o seu Telegram (chat fixo do .env), com confirmação por voz; também avisa lembretes e erros do Ultro",
                 ("manda no Telegram comprar pão", "manda isso no Telegram")),
    "agenda": ("agendar lembretes por data e hora, que continuam valendo se o Ultro for fechado, e listar ou cancelar; "
               "repete todo dia, de segunda a sexta ou toda semana",
               ("me lembra amanhã às nove de ligar para o João", "me avisa todo dia às oito e meia de tomar o remédio",
                "quais são os meus compromissos?")),
    "timers": ("criar timers, lembretes e Pomodoro, listar e cancelar",
               ("faça um timer de cinco minutos", "me avise daqui a dez minutos para tomar água", "inicie um Pomodoro")),
}

LIMITS = ("Ele só executa o que está nesta lista, nunca apaga nem edita arquivos, e não altera nada sem sua confirmação. "
          "A internet só pela busca e pelas páginas dos resultados.")

_HELP = re.compile(
    r"o que (voce )?(sabe|consegue|pode|faz)( fazer)?\b|o que voce faz|para que voce serve|"
    r"quais (sao )?(os |as )?(seus |suas )?(comandos|ferramentas|funcoes|recursos|capacidades|habilidades)|"
    r"^(me )?(ajud\w+|ajuda)( ai| a)?$|como (eu )?(te |lhe )?(uso|utilizo)|lista (de )?(comandos|ferramentas)"
)


def abilities_prompt() -> str:
    """Seção do prompt de sistema."""
    lines = ["O que você sabe fazer (o código executa isto quando o usuário diz a frase; você só conhece e orienta):"]
    for what, examples in ABILITIES.values():
        lines.append(f"- {what}. Exemplos: " + " | ".join(f"\"{e}\"" for e in examples))
    lines.append(
        "- Se o usuário perguntar o que você faz, ou pedir algo desta lista de um jeito que o sistema não reconheceu "
        "(você não recebeu bloco de dados nem confirmação), NÃO diga que não consegue: explique que consegue e "
        "ensine a frase de exemplo mais próxima. Se o pedido não está na lista, diga com clareza que ainda não faz isso."
    )
    return "\n".join(lines)


def is_help(text: str) -> bool:
    return bool(_HELP.search(plain(text)))


def help_reply() -> str:
    """Resposta falada (sem dígitos, curta), lida direto pela voz."""
    return (
        "Posso dizer hora e data, fazer contas e conversões, e dar o clima de qualquer lugar. "
        "Consulto cotação, CEP, CNPJ, feriados, versão de pacotes e se o GitHub caiu. "
        "Mostro pull requests e issues, os commits, o diff e as branches dos seus repositórios, e o estado do computador. "
        "Para desenvolvimento, digo os contêineres Docker, as portas abertas, se os seus serviços estão no ar e os erros nos logs deles. "
        "Guardo suas tarefas e crio timers, lembretes e Pomodoro. "
        "Pesquiso na internet e abro as páginas dos resultados. Leio arquivos de texto da sua pasta e crio arquivos novos. "
        "Rodo os comandos que você cadastrou e lembro a saída deles. "
        "Basta pedir naturalmente, por exemplo: faça um timer de cinco minutos. "
        "Só executo o que está nessa lista, nunca apago nem edito arquivos, e só anoto, crio ou rodo algo depois da sua confirmação."
    )
