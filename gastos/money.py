"""Dinheiro em centavos.

Todo valor monetário trafega como int de centavos. Float em dinheiro acumula
erro de arredondamento justamente onde ele é mais visível — num total que não
fecha com a planilha —, então a conversão para float só acontece na borda, nos
cálculos de juros.
"""

from __future__ import annotations

import re
from decimal import Decimal, ROUND_HALF_UP

_LIXO = re.compile(r"[R$\s ]", re.IGNORECASE)


def parse(texto: str | int | float) -> int:
    """Converte texto em centavos, aceitando as formas usadas no dia a dia.

    Entende "40,69", "R$ 1.200,50", "1200.50" e "40". A regra de desempate
    entre ponto de milhar e ponto decimal é a posição: se o último separador
    tem exatamente dois dígitos depois, ele é decimal.
    """
    if isinstance(texto, int):
        return texto * 100
    if isinstance(texto, float):
        return int(Decimal(str(texto)).scaleb(2).quantize(Decimal("1"), ROUND_HALF_UP))

    s = _LIXO.sub("", str(texto))
    if not s:
        raise ValueError("valor vazio")

    negativo = s.startswith("-")
    s = s.lstrip("-+")

    if "," in s:
        # Vírgula presente: ela é o decimal, pontos são milhar.
        s = s.replace(".", "").replace(",", ".")
    elif s.count(".") > 1:
        s = s.replace(".", "")
    elif "." in s:
        inteiro, _, frac = s.partition(".")
        if len(frac) == 3 and len(inteiro) <= 3:
            # "1.200" é mil e duzentos, não um e vinte.
            s = inteiro + frac

    try:
        cents = int(Decimal(s).scaleb(2).quantize(Decimal("1"), ROUND_HALF_UP))
    except Exception as exc:
        raise ValueError(f"valor inválido: {texto!r}") from exc

    return -cents if negativo else cents


def fmt(cents: int, simbolo: bool = True) -> str:
    """Formata centavos no padrão brasileiro: 1234567 -> 'R$ 12.345,67'."""
    sinal = "-" if cents < 0 else ""
    inteiro, resto = divmod(abs(cents), 100)
    milhar = f"{inteiro:,}".replace(",", ".")
    corpo = f"{sinal}{milhar},{resto:02d}"
    return f"R$ {corpo}" if simbolo else corpo


def para_reais(cents: int) -> float:
    """Só para os cálculos de juros, que são inerentemente fracionários."""
    return cents / 100.0
