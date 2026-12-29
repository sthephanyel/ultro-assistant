"""Tira segredos e dados pessoais de um texto ANTES de ele ir ao modelo (OpenRouter).

Aplica-se aos blocos de ferramentas que trazem conteúdo de fora ou do seu disco (busca, página, arquivo, GitHub, git,
estado da máquina, tarefas). Não se aplica à calculadora (um resultado de 16 dígitos passaria no Luhn por acaso) nem
ao CNPJ da ferramenta `brasil` (dado público que você mesmo pediu).

O que sai, trocado por um aviso curto:
- chaves conhecidas (OpenRouter/OpenAI, Tavily, NVIDIA, GitHub, AWS, Google, Slack), JWT, bloco de chave privada PEM,
  `Bearer <token>`;
- "senha/token/chave/secret = valor" (com ":" ou "="; "senha é ..." só para senha, pin e cvv, para não apagar frases
  comuns como "a chave é importante");
- número de cartão (13 a 19 dígitos que passam no Luhn) e CPF (com os dígitos verificadores válidos);
- o VALOR exato de qualquer variável de ambiente cujo nome tem KEY, TOKEN, SECRET, PASSWORD, PASSWD, SENHA ou PASS
  (8 caracteres ou mais), lidas na hora da chamada: pega a sua própria chave mesmo num formato que nenhuma regra conhece.

Limites: é regex. Não pega segredo num formato desconhecido, e-mail nem telefone. Reduz o vazamento, não o garante.
Nunca registra o conteúdo redigido, só quantas trocas fez.
"""

from __future__ import annotations

import logging
import os
import re

log = logging.getLogger("ultro.redact")

SECRET = "(segredo removido)"
_ENV_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|PASSWD|SENHA|PASS")
_MIN_ENV_VALUE = 8

_KEYS = re.compile(
    r"\b(?:sk-or-v1-[A-Za-z0-9]{20,}|sk-[A-Za-z0-9_-]{20,}|tvly-[A-Za-z0-9_-]{10,}|nvapi-[A-Za-z0-9_-]{20,}"
    r"|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}"
    r"|xox[abprs]-[A-Za-z0-9-]{10,}|ya29\.[A-Za-z0-9_-]{20,}|\d{8,10}:[A-Za-z0-9_-]{35})(?![A-Za-z0-9_-])")
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")
_PEM = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S)
_BEARER = re.compile(r"\b[Bb]earer\s+[A-Za-z0-9._~+/=-]{16,}")
_LABEL_STRICT = re.compile(
    r"\b(?:senha|password|passwd|pin|cvv|cvc|token|secret|segredo|chave|api[ _-]?key)\b\s*[:=]\s*[\"']?(?!\(segredo)([^\s,;\"')\]]{3,})", re.I)
_LABEL_SPOKEN = re.compile(r"\b(?:senha|password|pin|cvv|cvc)\b\s+(?:é|eh|e|is)\s+[\"']?(?!\(segredo)([^\s,;\"')\]]{3,})", re.I)
_CARD = re.compile(r"(?<![\d-])\d(?:[ -]?\d){12,18}(?![\d-])")
_CPF = re.compile(r"(?<!\d)(\d{3}\.?\d{3}\.?\d{3}-?\d{2})(?!\d)")


def _luhn(digits: str) -> bool:
    total = 0
    for i, char in enumerate(reversed(digits)):
        n = int(char)
        if i % 2:
            n = n * 2 - 9 if n * 2 > 9 else n * 2
        total += n
    return total % 10 == 0


def _cpf_ok(digits: str) -> bool:
    if len(digits) != 11 or len(set(digits)) == 1:
        return False
    for size in (9, 10):
        total = sum(int(d) * w for d, w in zip(digits[:size], range(size + 1, 1, -1)))
        if int(digits[size]) != (total * 10 % 11) % 10:
            return False
    return True


def _secret_values() -> list[str]:
    values = {v for k, v in os.environ.items() if _ENV_NAME.search(k.upper()) and len(v.strip()) >= _MIN_ENV_VALUE}
    return sorted(values, key=len, reverse=True)  # o maior primeiro: um valor que contém outro não vira resto


LONG_NUMBER = re.compile(r"\d(?:[\s.\-/]?\d){7,}")  # 8 dígitos ou mais, mesmo com pontuação: CPF, CNPJ, cartão, telefone

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")  # endereço de e-mail: dado pessoal que o redact não mascara


def sensitive(text: str) -> bool:
    """O texto tem segredo, CPF/CNPJ, cartão, telefone ou e-mail? Então NÃO sai do computador (Telegram, Tavily, interpretação)."""
    return bool(text) and (redact(text) != text or bool(LONG_NUMBER.search(text)) or bool(EMAIL.search(text)))


def redact(text: str) -> str:
    """O texto sem segredos nem CPF/cartão. Idempotente: redigir de novo não muda nada."""
    if not text:
        return text
    count = 0
    for value in _secret_values():
        if value in text:
            count += text.count(value)
            text = text.replace(value, SECRET)
    for pattern in (_PEM, _JWT, _BEARER, _KEYS):
        text, n = pattern.subn(SECRET, text)
        count += n
    for pattern in (_LABEL_STRICT, _LABEL_SPOKEN):
        text, n = pattern.subn(lambda m: m[0][: m.start(1) - m.start(0)] + SECRET, text)
        count += n

    def card(match: re.Match) -> str:
        nonlocal count
        digits = re.sub(r"\D", "", match[0])
        if 13 <= len(digits) <= 19 and _luhn(digits):
            count += 1
            return "(cartão removido)"
        return match[0]

    def cpf(match: re.Match) -> str:
        nonlocal count
        if _cpf_ok(re.sub(r"\D", "", match[1])):
            count += 1
            return "(CPF removido)"
        return match[0]

    text = _CARD.sub(card, text)
    text = _CPF.sub(cpf, text)
    if count:
        log.info("redigidos %d trecho(s) antes de enviar ao modelo", count)
    return text
