"""Hesaplanan gösterge: hazır göstergeler üzerinde dört işlem.

Formülde göstergeler adıyla ve köşeli ayraçla yazılır: [islem_hacmi] / [emir_sayisi].
Her gösterge kendi tablosundan aynı kırılımla hesaplanır, işlem sonuçlar üzerinde yapılır;
böylece oran her düzeyde (şube, ay, toplam) doğru çıkar. Metin SQL'e hiç karışmaz.
"""

import math
import re
from collections.abc import Callable
from dataclasses import dataclass

from .models import METRICS
from .models import Metric
from .query import QueryError

MAX_PARTS, MAX_DEPTH = 5, 20
_TOKEN = re.compile(r"\s*(?:\[([a-z0-9_]+)\]|(\d+(?:[.,]\d+)?)|([-+*/()]))")


@dataclass(frozen=True)
class Formula(Metric):
    parts: tuple[Metric, ...] = ()
    tree: tuple = ()


def parse(text: str) -> tuple:
    """Formülü ağaca çevirir: ("m", ad), ("n", sayı) veya (işlem, sol, sağ)."""
    tokens, at = [], 0
    text = text.strip()
    while at < len(text):
        found = _TOKEN.match(text, at)
        if found is None:
            raise QueryError(f"Formül anlaşılamadı: “{text[at:at + 20].strip()}”")
        name, number, sign = found.groups()
        tokens.append(("m", name) if name else ("n", float(number.replace(",", ".")))
                      if number else (sign,))
        at = found.end()
    tokens.append(("son",))
    i = 0

    def take(*signs: str) -> str | None:
        nonlocal i
        if tokens[i][0] in signs:
            i += 1
            return tokens[i - 1][0]
        return None

    def chain(signs: tuple, below: Callable) -> tuple:
        left = below()
        while sign := take(*signs):
            left = (sign, left, below())
        return left

    def factor(depth: int) -> tuple:
        nonlocal i
        if depth > MAX_DEPTH:
            raise QueryError(f"Formülde en çok {MAX_DEPTH} iç içe parantez veya eksi olabilir")
        if take("-"):
            return ("-", ("n", 0.0), factor(depth + 1))
        if take("("):
            inside = total(depth + 1)
            if not take(")"):
                raise QueryError("Formülde kapanmamış parantez var")
            return inside
        if tokens[i][0] not in ("m", "n"):
            raise QueryError("Formül eksik: işlemin iki yanında da gösterge veya sayı olmalı")
        i += 1
        return tokens[i - 1]

    def total(depth: int = 0) -> tuple:
        return chain(("+", "-"), lambda: chain(("*", "/"), lambda: factor(depth)))

    tree = total()
    if tokens[i][0] != "son":
        raise QueryError("Formülde göstergelerin arasına işlem koyun")
    return tree


def _walk(tree: tuple):
    yield tree
    if tree[0] not in ("m", "n"):
        yield from _walk(tree[1])
        yield from _walk(tree[2])


def value(tree: tuple, values: dict[str, float | None]) -> float | None:
    """Boş değer sonucu boş yapar; sıfıra bölme de boştur."""
    if tree[0] == "n":
        return tree[1]
    if tree[0] == "m":
        return values[tree[1]]
    a, b = value(tree[1], values), value(tree[2], values)
    if a is None or b is None or (tree[0] == "/" and b == 0):
        return None
    out = a / b if tree[0] == "/" else a * b if tree[0] == "*" else a + b if tree[0] == "+" else a - b
    return out if math.isfinite(out) else None


def build(
    name: str, label: str, text: str, unit: str,
    dimensions: Callable[[Metric], list[str]], shared: Callable[[Metric], list[str]],
    base: dict[str, Metric] = METRICS,
) -> Formula:
    """Metric gibi davranan tanım; kırılımlar bütün göstergelerin ortak alanlarıdır."""
    tree = parse(text)
    nodes = list(_walk(tree))
    names = list(dict.fromkeys(n[1] for n in nodes if n[0] == "m"))
    if not names:
        raise QueryError("Formülde en az bir gösterge kullanın")
    if len(names) > MAX_PARTS:
        raise QueryError(f"Formülde en çok {MAX_PARTS} gösterge kullanılabilir")
    for n in names:
        if n not in base or not base[n].custom:
            raise QueryError(f"Bilinmeyen gösterge: {n}")
    parts = tuple(base[n] for n in names)
    money = any("currency" in p.always for p in parts)
    if unit == "tutar" and not money:
        raise QueryError("Tutar biçimi için formülde tutar göstergesi olmalı")
    tables = {p.table for p in parts}
    # Ayrı tablolarda aynı adlı alan başka anlama gelebilir ("durum"); yalnız ortak anlamlılar kalır.
    fields = [dimensions(p) if len(tables) == 1 else shared(p) for p in parts]
    return Formula(
        name=name, label=label, table=tables.pop() if len(tables) == 1 else "", expr="", unit=unit,
        dims=tuple(d for d in fields[0] if all(d in f for f in fields)),
        always=("currency",) if money else (), date="period" if all(p.date for p in parts) else "",
        kind="ratio", needs=tuple(dict.fromkeys(d for p in parts for d in p.needs)),
        signed=any(n[0] == "-" for n in nodes) or any(p.signed for p in parts),
        parts=parts, tree=tree)
