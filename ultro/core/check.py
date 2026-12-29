"""`python main.py --check`: confere o ambiente sem carregar modelo nem chamar a API.

Cada verificação devolve (status, nome, detalhe):
  ok     tudo certo
  aviso  não impede de rodar, mas algo fica de fora (ex.: sem voz)
  falta  impede de rodar o que foi pedido

Nunca imprime o valor de uma chave, só se ela existe.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

from ultro.voice import asr, tts
from ultro.core import config
from ultro.chat import llm, memory
from ultro.voice import bargein, voiceid
from ultro.actions import shell
from ultro.core import db
from ultro.tools import arquivos, gitlocal, health, logs, named

OK, WARN, MISSING = "ok", "aviso", "falta"


def check_env_file(path: Path):
    if not path.is_file():
        return [(WARN, ".env", "não encontrado; copie .env.example para .env (variáveis do terminal continuam valendo)")]
    results = [(OK, ".env", "encontrado")]
    if path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        results.append((WARN, ".env permissões", f"legível por outros usuários; rode: chmod 600 {path}"))
    return results


def check_agenda(path: Path | None = None):
    path = path or Path(os.environ.get(db.ENV) or db.DB_FILE).expanduser()
    if not path.exists():
        return (OK, "agenda", "sem lembretes ainda (o arquivo ultro.db é criado no primeiro uso)")
    if path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        return (WARN, "agenda", f"{path.name} legível por outros usuários; rode: chmod 600 {path}")
    return (OK, "agenda", f"{path.name} com permissão restrita")


def check_telegram(env=None):
    from ultro.notify.telegram import Telegram

    channel, problem = Telegram.from_env(env)
    if problem:
        return (WARN, "Telegram", f"{problem}; o envio fica desligado")
    if channel is None:
        return (OK, "Telegram", "não configurado (opcional: TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID)")
    return (OK, "Telegram", "configurado; só envia, para o chat fixo do .env (mensagens, lembretes e alerta de erros)")


def check_memory(path: Path = memory.MEMORY_FILE):
    size = len(memory.read_memory(path))
    if size == 0:
        return (OK, "memória", "vazia (nada vai para o prompt); escreva fatos em memory.md")
    if size > memory.MAX_CHARS:
        return (WARN, "memória", f"{size} caracteres (acima de {memory.MAX_CHARS}): vai inteira em toda chamada e aumenta o custo")
    return (OK, "memória", f"{size} caracteres")


def check_github(env):
    if env.get("GITHUB_TOKEN"):
        return (OK, "GitHub", "GITHUB_TOKEN definido (use um token com permissão só de leitura)")
    return (WARN, "GitHub", "sem GITHUB_TOKEN: perguntas sobre PRs, issues e CI avisam que não estão configuradas")


def check_git_dirs():
    repos = gitlocal.find_repos()
    if not repos:
        return (WARN, "git local", "nenhum repositório nas pastas de ULTRO_GIT_DIRS (padrão: a pasta que contém este projeto)")
    return (OK, "git local", f"{len(repos)} repositório(s) consultável(is) (só leitura)")


def check_search(env):
    if env.get("TAVILY_API_KEY"):
        return (OK, "busca na internet", "TAVILY_API_KEY definida (a consulta falada vai à Tavily e os resultados ao modelo)")
    return (WARN, "busca na internet", "sem TAVILY_API_KEY: \"pesquise na internet\" avisa que não está configurada")


def check_files_dir(env):
    raw = env.get("ULTRO_FILES_DIR")
    if not raw:
        return (WARN, "pasta de arquivos", "sem ULTRO_FILES_DIR: ler e criar arquivos por voz ficam desligados")
    folder = Path(raw).expanduser()
    if not folder.is_dir():
        return (WARN, "pasta de arquivos", f"{folder} não existe")
    return (OK, "pasta de arquivos", f"{len(arquivos._candidates(folder))} arquivo(s) legível(is); o conteúdo lido vai ao modelo")


def check_shell(path: Path = shell.ALLOW_FILE):
    count = len(shell.load_allowed(path))
    if not count:
        return (OK, "comandos por voz", "nenhum cadastrado (comandos.txt; modelo em comandos.example.txt)")
    return (OK, "comandos por voz", f"{count} comando(s) cadastrado(s); cada um pede confirmação por voz")


def check_dev_lists(logs_path: Path = logs.LOGS_FILE, urls_path: Path = health.URLS_FILE):
    n_logs = len(named.load_named(logs_path, logs._valid))
    n_urls = len(named.load_named(urls_path, health._valid))
    if not n_logs and not n_urls:
        return (OK, "ferramentas de dev", "sem logs.txt nem urls.txt (opcionais; modelos em logs.example.txt e urls.example.txt)")
    return (OK, "ferramentas de dev", f"{n_logs} log(s) em logs.txt e {n_urls} URL(s) em urls.txt (só leitura)")


def check_barge_in(env):
    try:
        on = bargein.BargeIn.from_env(env).enabled
    except ValueError as exc:
        return (WARN, "interrupção por voz", str(exc))
    if on:
        return (OK, "interrupção por voz", "ligada (ULTRO_BARGE_IN=fone): só com fone de ouvido; no alto-falante ele se corta sozinho")
    return (OK, "interrupção por voz", "desligada (opcional; só para fone de ouvido: ULTRO_BARGE_IN=fone)")


def check_claude(env):
    from ultro import claude

    try:
        on = claude.enabled(env)
    except ValueError as exc:
        return (WARN, "Claude Code (extra)", str(exc))
    if not on:
        return (OK, "Claude Code (extra)", "desligado (opcional; em segundo plano e só leitura: ULTRO_CLAUDE=on, ver docs/claude-code.md)")
    if not claude.available():
        return (WARN, "Claude Code (extra)", "ligado, mas o comando claude não está no PATH: instale e faça login nesta máquina")
    from ultro.claude.router import load_requests

    count = len(load_requests())
    note = f"{count} pedido(s) em claude.txt" if count else "nenhum pedido em claude.txt (modelo: claude.example.txt)"
    return (OK, "Claude Code (extra)", f"ligado, só leitura; {note}")


def check_voice_id(profile: Path = voiceid.PROFILE, model: Path = voiceid.MODEL):
    """Opcional. Cadastrado sem o modelo = TODA confirmação é recusada (falha fechada), então isso bloqueia."""
    if not Path(profile).is_file():
        return (OK, "Voice ID", "não cadastrado (opcional; só a sua voz confirmaria ações): python -m ultro.voice.voiceid enroll")
    if not Path(model).is_file():
        return (MISSING, "Voice ID", f"voz cadastrada, mas falta o modelo {Path(model).name}: toda confirmação seria recusada. "
                "Rode ./scripts/download-models.sh voz-id (ou apague o cadastro: python -m ultro.voice.voiceid forget)")
    return (OK, "Voice ID", f"voz cadastrada, limiar {voiceid.VoiceID(profile=profile).threshold:.2f} (não calibrado: python -m ultro.voice.voiceid test)")


def check_files(name: str, files, severity: str, hint: str):
    missing = [str(f) for f in files if not Path(f).exists()]
    if missing:
        return (severity, name, f"faltando: {', '.join(missing)}. {hint}")
    return (OK, name, "arquivos presentes")


def check_sherpa(version: str, use_voice: bool):
    if int(version.split(".")[0]) >= 2 and use_voice:
        return (WARN, "sherpa-onnx", f"{version}: a série 2.x não gera voz (sem espeak-ng); use 1.13.x")
    return (OK, "sherpa-onnx", version)


def check_audio(query_devices, use_voice: bool):
    results = []
    for kind, severity, field in (
        ("entrada (microfone)", MISSING, "max_input_channels"),
        ("saída (alto-falante)", WARN if use_voice else OK, "max_output_channels"),
    ):
        try:
            found = any(d[field] > 0 for d in query_devices())
        except Exception as exc:  # PortAudio indisponível etc.
            results.append((MISSING, f"áudio {kind}", f"erro ao listar dispositivos: {exc}"))
            continue
        results.append((OK, f"áudio {kind}", "dispositivo encontrado") if found
                       else (severity, f"áudio {kind}", "nenhum dispositivo encontrado"))
    return results


def check_api_key(env):
    if env.get("OPENROUTER_API_KEY"):
        model = env.get("OPENROUTER_MODEL") or llm.DEFAULT_MODEL
        return (OK, "LLM (openrouter)", f"chave definida; modelo: {model}")
    return (MISSING, "LLM (openrouter)", "defina OPENROUTER_API_KEY no .env ou no terminal")


def check_overlay(probe):
    """Só roda com --barra. Falha aqui é aviso: o Ultro funciona sem a barra."""
    error = probe()
    if error is None:
        return (OK, "barra de estado", "PySide6 e layer-shell carregam")
    return (WARN, "barra de estado", f"{error} (ver docs/barra-e-painel.md)")


def run(use_ai: bool = True, use_voice: bool = True, env=None, sherpa_version=None,
        query_devices=None, print_=print, use_bar: bool = False, overlay_probe=None) -> int:
    """Imprime o relatório e devolve 1 se algo impede de rodar, senão 0."""
    env = os.environ if env is None else env
    if sherpa_version is None:
        import sherpa_onnx
        sherpa_version = sherpa_onnx.__version__
    if query_devices is None:
        import sounddevice as sd
        query_devices = sd.query_devices

    use_voice = use_ai and use_voice
    results = [
        *check_env_file(config.ENV_FILE),
        check_files("modelo de reconhecimento", asr.MODEL_FILES, MISSING,
                    "rode ./scripts/download-models.sh asr"),
        check_sherpa(sherpa_version, use_voice),
        *check_audio(query_devices, use_voice),
    ]
    if use_ai:
        results.append(check_api_key(env))
        results.append(check_files("persona", [llm.PERSONA_FILE], MISSING, ""))
        results.append(check_memory())
        results.append(check_agenda())
        results.append(check_telegram(env))
        results.extend([check_github(env), check_git_dirs(), check_search(env), check_files_dir(env), check_shell(), check_dev_lists(), check_voice_id(), check_barge_in(env), check_claude(env)])
    if use_voice:
        voice_files = ([tts.VOICE_DIR / "tokens.txt", tts.VOICE_DIR / "espeak-ng-data",
                        *tts.VOICE_DIR.glob("*.onnx")] if tts.VOICE_DIR.is_dir() else [tts.VOICE_DIR])
        results.append(check_files("modelo de voz", voice_files, WARN,
                                   "rode ./scripts/download-models.sh voz (sem ele, só texto)"))

    if use_bar:
        if overlay_probe is None:
            from ultro import overlay
            overlay_probe = overlay.probe
        results.append(check_overlay(overlay_probe))

    marks = {OK: "[ ok  ]", WARN: "[aviso]", MISSING: "[FALTA]"}
    for status, name, detail in results:
        print_(f"{marks[status]} {name}: {detail}")

    blockers = sum(1 for s, _, _ in results if s == MISSING)
    warnings = sum(1 for s, _, _ in results if s == WARN)
    print_(f"\n{blockers} problema(s) bloqueante(s), {warnings} aviso(s).")
    return 1 if blockers else 0
