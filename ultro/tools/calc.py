"""Cálculo, conversões e utilidades de programação. Local, determinístico, sem eval.

O modelo erra conta: aqui o sistema calcula e o modelo só fala o resultado.
Cobre: contas ("vinte e cinco vezes quatro", "quinze por cento de trezentos"),
unidades (graus, km/milhas, kg/libras...), bases (decimal, binário, hexadecimal,
octal) e timestamp Unix -> data.
"""

from __future__ import annotations

import ast
import math
import operator
import re
from datetime import datetime, timezone

from ultro.core.ptnum import plain, words_to_digits
from ultro.tools.clock import TZ

MAX_EXPR = 120
MAX_ABS = 1e15
MAX_EXPONENT = 100

_TRIGGER = re.compile(
    r"quanto (e|da|dao|fica|vale|sera)\b|calcul|\bpor cento\b|raiz quadrada|elevado|vezes|dividido|multiplicado"
    r"|\bconvert|\bem (fahrenheit|celsius|hexadecimal|binario|octal|decimal)\b|timestamp|epoch|\b\d+ ?[+*/x^] ?\d+"
)

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Mod: operator.mod, ast.Pow: operator.pow}


def safe_eval(expression: str) -> float:
    """Avalia só números, + - * / % **, parênteses e sqrt(). Qualquer outra coisa é ValueError."""
    if len(expression) > MAX_EXPR:
        raise ValueError("expressão longa demais")

    def walk(node):
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            value = walk(node.operand)
            return -value if isinstance(node.op, ast.USub) else value
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            left, right = walk(node.left), walk(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
                raise ValueError("expoente grande demais")
            result = _OPS[type(node.op)](left, right)
            if abs(result) > MAX_ABS:
                raise ValueError("resultado grande demais")
            return result
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "sqrt"
                and len(node.args) == 1 and not node.keywords):
            return math.sqrt(walk(node.args[0]))
        raise ValueError("expressão não permitida")

    return walk(ast.parse(expression.strip(), mode="eval"))


def _format(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.6f}".rstrip("0").rstrip(".")


def _to_expression(spoken: str) -> str | None:
    """Fala (já com dígitos) -> expressão aritmética, ou None."""
    s = re.sub(r"(\d),(\d)", r"\1.\2", spoken)
    s = re.sub(r"(\d+)\s+virgula\s+(\d+)", r"\1.\2", s)
    s = re.sub(r"(\d+(?:\.\d+)?)\s*(?:por cento|%)\s+de\s+(\d+(?:\.\d+)?)", r"(\1/100*\2)", s)
    for words, symbol in (
        (r"raiz quadrada (?:de )?(\d+(?:\.\d+)?)", r"sqrt(\1)"),
        (r"(\d+(?:\.\d+)?) (?:ao quadrado)", r"(\1**2)"),
        (r"(\d+(?:\.\d+)?) (?:ao cubo)", r"(\1**3)"),
        (r"elevado (?:a|ao) ", "**"),
        (r"multiplicado por|vezes|\bx\b", "*"),
        (r"dividido por|dividido|\bsobre\b", "/"),
        (r"\bmais\b", "+"),
        (r"\bmenos\b", "-"),
        (r"\bresto de\b", "%"),
    ):
        s = re.sub(words, symbol, s)
    candidates = [m.group().replace("^", "**").strip() for m in re.finditer(r"(?:sqrt|[\d.+\-*/%()^\s])+", s)]
    valid = [c for c in candidates if re.search(r"\d", c) and re.search(r"[+\-*/%]|sqrt|\*\*", c)]
    return max(valid, key=len) if valid else None


# --- unidades ---------------------------------------------------------------

_UNITS = {  # nome falado (sem acento, singular) -> unidade canônica
    "celsius": "c", "centigrado": "c", "fahrenheit": "f", "km": "km", "quilometro": "km", "milha": "mi",
    "kg": "kg", "quilo": "kg", "quilograma": "kg", "libra": "lb", "metro": "m", "pe": "ft", "polegada": "in",
    "cm": "cm", "centimetro": "cm", "litro": "l", "galao": "gal",
}
_NAMES = {"c": "graus Celsius", "f": "graus Fahrenheit", "km": "quilômetros", "mi": "milhas", "kg": "quilos",
          "lb": "libras", "m": "metros", "ft": "pés", "in": "polegadas", "cm": "centímetros", "l": "litros",
          "gal": "galões"}
_CONVERT = {
    ("c", "f"): lambda v: v * 9 / 5 + 32, ("f", "c"): lambda v: (v - 32) * 5 / 9,
    ("km", "mi"): lambda v: v / 1.609344, ("mi", "km"): lambda v: v * 1.609344,
    ("kg", "lb"): lambda v: v * 2.2046226, ("lb", "kg"): lambda v: v / 2.2046226,
    ("m", "ft"): lambda v: v * 3.2808399, ("ft", "m"): lambda v: v / 3.2808399,
    ("cm", "in"): lambda v: v / 2.54, ("in", "cm"): lambda v: v * 2.54,
    ("l", "gal"): lambda v: v / 3.785411784, ("gal", "l"): lambda v: v * 3.785411784,
}


def _unit(word: str) -> str | None:
    word = word.rstrip("s") if word.rstrip("s") in _UNITS else word
    word = {"galoes": "galao", "pes": "pe", "graus": ""}.get(word, word)
    return _UNITS.get(word)


def _convert_units(digits: str) -> str | None:
    m = re.search(r"(-?\d+(?:[.,]\d+)?)\s*(?:graus? )?([a-z]+)\s+(?:em|para|pra)\s+(?:graus? )?([a-z]+)", digits)
    if not m:
        return None
    src, dst = _unit(m[2]), _unit(m[3])
    func = _CONVERT.get((src, dst))
    if not func:
        return None
    value = float(m[1].replace(",", "."))
    return f"{_format(value)} {_NAMES[src]} = {_format(round(func(value), 4))} {_NAMES[dst]}"


# --- bases e timestamp ------------------------------------------------------

def _convert_base(digits: str) -> str | None:
    m = re.search(r"\b(\d+) (?:em|para|pra) (hexadecimal|hexa|binario|octal)\b", digits)
    if m:
        n = int(m[1])
        form, name = {"hexadecimal": (f"{n:X}", "hexadecimal"), "hexa": (f"{n:X}", "hexadecimal"),
                      "binario": (f"{n:b}", "binário"), "octal": (f"{n:o}", "octal")}[m[2]]
        return f"{n} em decimal = {form} em {name}"
    m = re.search(r"\bbinario ([01]+) (?:em|para|pra) decimal\b", digits)
    if m:
        return f"{m[1]} em binário = {int(m[1], 2)} em decimal"
    return None


def _convert_timestamp(digits: str) -> str | None:
    m = re.search(r"(?:timestamp|epoch)\D{0,20}(\d{9,13})\b", digits)
    if not m:
        return None
    seconds = int(m[1])
    if seconds > 10**11:  # milissegundos
        seconds //= 1000
    when = datetime.fromtimestamp(seconds, timezone.utc)
    return (f"timestamp {m[1]} = {when:%Y-%m-%d %H:%M:%S} UTC, "
            f"{when.astimezone(TZ):%Y-%m-%d %H:%M:%S} em Fortaleza")


def calc_context(text: str) -> str:
    words = plain(text)
    if not _TRIGGER.search(words):
        return ""
    digits = words_to_digits(words)
    for convert in (_convert_timestamp, _convert_base, _convert_units):
        result = convert(digits)
        if result:
            return f"[Conversão feita pelo sistema: {result}. Use exatamente este resultado, números por extenso.]"
    expression = _to_expression(digits)
    if expression is None:
        return ""
    try:
        value = safe_eval(expression)
    except (ValueError, ZeroDivisionError, SyntaxError, OverflowError):
        return ""
    return (f"[Cálculo feito pelo sistema: {expression} = {_format(value)}. "
            "Use exatamente este resultado, não refaça a conta, números por extenso.]")
