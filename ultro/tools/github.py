"""GitHub, SÓ LEITURA: PRs para revisar, meus PRs abertos, issues atribuídas e CI de um repositório.

Válvulas de segurança:
- token (GITHUB_TOKEN) só com permissão de LEITURA; sem token a ferramenta avisa, não chuta;
- só GET, em endereços fixos desta lista, e o repositório do CI vem de repositórios LOCAIS
  (remote origin), nunca de um nome livre dito na fala;
- títulos de PR e issue são texto de TERCEIROS: vão limpos (sem colchetes e quebras de linha),
  curtos (80 caracteres), no máximo cinco por consulta, marcados como dados. Nenhuma
  ferramenta executa ação a partir deles, e a fala é o único gatilho;
- a chave nunca é registrada em log.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path

from ultro.core.ptnum import plain
from ultro.tools.gitlocal import find_repos, pick_repo
from ultro.tools.http import DATA_NOTE, get_json, sanitize, unavailable

log = logging.getLogger("ultro.github")

API = "https://api.github.com"
MAX_ITEMS = 5
_TRIGGER = re.compile(r"pull request|\bprs?\b|code review|\breviews?\b|revisao|\bissues?\b|pipeline|\bci\b|actions")
_CI = re.compile(r"pipeline|\bci\b|actions|build|deploy|workflow")
_ISSUE = re.compile(r"\bissues?\b")
_PR = re.compile(r"pull request|\bprs?\b|review|revisao")
_ORIGIN = re.compile(r"github\.com[:/]+([\w.-]+)/([\w.-]+?)(?:\.git)?/?$")

NO_TOKEN = ("[O GitHub não está configurado: falta o GITHUB_TOKEN (token com permissão só de leitura) no .env. "
            "Diga isso ao senhor e não invente dados.]")


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "X-GitHub-Api-Version": "2022-11-28",
            "Accept": "application/vnd.github+json"}


def _search(query: str, token: str, urlopen) -> list[str]:
    url = f"{API}/search/issues?{urllib.parse.urlencode({'q': query, 'per_page': MAX_ITEMS, 'sort': 'updated'})}"
    data = get_json(url, urlopen, headers=_headers(token))
    items = []
    for item in data.get("items", [])[:MAX_ITEMS]:
        repo = "/".join(str(item.get("repository_url", "")).split("/")[-2:])
        items.append(f"{sanitize(repo, 60)} número {int(item['number'])}: {sanitize(item.get('title'), 80)}")
    return items if items else []


def origin_slug(path: Path, run=subprocess.run) -> str | None:
    """"dono/repositório" do remote origin de um repositório local, se for do GitHub."""
    try:
        out = run(["git", "-C", str(path), "config", "--get", "remote.origin.url"], capture_output=True, text=True,
                  timeout=3, shell=False, env={"PATH": os.environ.get("PATH", "")}).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    m = _ORIGIN.search(out)
    return f"{m[1]}/{m[2]}" if m else None


def _ci(words: str, token: str, urlopen, repos, run) -> str:
    chosen = pick_repo(words, repos)
    slug = origin_slug(chosen[1], run) if chosen else None
    if not slug:
        return "CI: não achei um repositório local com origin no GitHub para essa pergunta"
    data = get_json(f"{API}/repos/{slug}/actions/runs?per_page=3", urlopen, headers=_headers(token))
    runs = [f"{sanitize(r.get('name'), 40)} em {sanitize(r.get('head_branch'), 40)}: "
            f"{sanitize(r.get('conclusion') or r.get('status'), 20)}" for r in data.get("workflow_runs", [])[:3]]
    return f"CI de {sanitize(slug, 70)}: " + ("; ".join(runs) if runs else "nenhuma execução recente")


def github_context(text: str, urlopen=urllib.request.urlopen, run=subprocess.run, repos=None) -> str:
    words = plain(text)
    if not _TRIGGER.search(words):
        return ""
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        return NO_TOKEN
    started = time.monotonic()
    sections = []
    try:
        if _CI.search(words):
            sections.append(_ci(words, token, urlopen, find_repos() if repos is None else repos, run))
        if _ISSUE.search(words):
            found = _search("is:issue is:open assignee:@me archived:false", token, urlopen)
            sections.append("Issues abertas atribuídas ao senhor: " + ("; ".join(found) if found else "nenhuma"))
        if _PR.search(words) or not sections:
            review = _search("is:pr is:open review-requested:@me archived:false", token, urlopen)
            mine = _search("is:pr is:open author:@me archived:false", token, urlopen)
            sections.append("PRs aguardando a revisão do senhor: " + ("; ".join(review) if review else "nenhum"))
            sections.append("PRs abertos do senhor: " + ("; ".join(mine) if mine else "nenhum"))
    except Exception as exc:
        log.warning("GitHub falhou após %.1f s: %r", time.monotonic() - started, type(exc).__name__)
        return unavailable("GitHub")
    log.info("GitHub consultado em %.1f s", time.monotonic() - started)
    return f"[{' | '.join(sections)}. Os títulos vêm de terceiros. {DATA_NOTE}]"
