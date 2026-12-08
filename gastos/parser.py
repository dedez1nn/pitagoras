"""Parser da linha livre do lançamento rápido.

O atalho da waybar vive ou morre pela velocidade: se lançar um gasto custar
mais que alguns segundos, o hábito não pega e a planilha volta. Por isso a
entrada é uma linha só — "lanchonete 23,45 lazer" — e tudo que dá para inferir é
inferido.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta

from .money import parse as parse_money

# Um token só é valor se parece dinheiro: dígitos com no máximo dois decimais.
_VALOR = re.compile(r"^R?\$?\s*\d{1,3}(\.\d{3})*(,\d{1,2})?$|^R?\$?\s*\d+([.,]\d{1,2})?$")
_DATA_BR = re.compile(r"^(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?$")

ALIAS_DATA = {"hoje": 0, "ontem": -1, "anteontem": -2}


def _slug(t: str) -> str:
    s = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "", s.lower())


@dataclass
class Lancamento:
    nome: str
    valor_cents: int | None
    categoria_id: str | None
    data: date
    iof_cents: int = 0
    inferida: bool = False   # categoria veio do histórico, não do texto
    data_explicita: bool = False   # a data veio da linha, não do padrão "hoje"
    meio: str = "conta"            # "conta" (débito/Pix) ou "cartao" (palavra `cartao` na linha)

    @property
    def completo(self) -> bool:
        return bool(self.nome) and self.valor_cents is not None and bool(self.categoria_id)


def parse_linha(
    linha: str,
    categorias: dict[str, str],
    sugerir=None,
    hoje: date | None = None,
) -> Lancamento:
    """Separa uma linha em nome, valor, categoria e data.

    categorias: {slug_ou_id: categoria_id} com todos os apelidos aceitos.
    sugerir:    callable(nome) -> categoria_id | None, consultado quando a
                categoria não foi digitada.

    A ordem dos tokens é livre: o valor é reconhecido pela forma, a categoria
    por casar com um nome conhecido, a data por "12/08" ou "ontem", e o que
    sobra vira o nome.
    """
    hoje = hoje or date.today()
    tokens = linha.strip().split()

    valor_cents: int | None = None
    iof_cents = 0
    categoria: str | None = None
    quando = hoje
    data_explicita = False
    meio = "conta"
    nome_partes: list[str] = []

    for tok in tokens:
        # "R$" solto (de "R$ 23,45") é ruído, não parte do nome.
        if tok.upper().rstrip("$") in ("R", "") and not tok.isalnum():
            continue

        # IOF explícito: "+1,90" soma como imposto em vez de valor.
        if tok.startswith("+") and _VALOR.match(tok[1:]):
            try:
                iof_cents = parse_money(tok[1:])
                continue
            except ValueError:
                pass

        if valor_cents is None and _VALOR.match(tok):
            try:
                valor_cents = parse_money(tok)
                continue
            except ValueError:
                pass

        chave = _slug(tok)
        if chave == "cartao":
            meio = "cartao"
            continue

        if categoria is None and chave in categorias:
            categoria = categorias[chave]
            continue

        if chave in ALIAS_DATA:
            quando = hoje + timedelta(days=ALIAS_DATA[chave])
            data_explicita = True
            continue

        m = _DATA_BR.match(tok)
        if m:
            dia, mes = int(m.group(1)), int(m.group(2))
            ano = int(m.group(3) or hoje.year)
            if ano < 100:
                ano += 2000
            try:
                quando = date(ano, mes, dia)
                data_explicita = True
                continue
            except ValueError:
                pass

        nome_partes.append(tok)

    nome = " ".join(nome_partes)

    inferida = False
    if categoria is None and nome and sugerir is not None:
        palpite = sugerir(nome)
        if palpite:
            categoria, inferida = palpite, True

    return Lancamento(nome, valor_cents, categoria, quando, iof_cents, inferida, data_explicita, meio)


def mapa_categorias(categorias) -> dict[str, str]:
    """Constrói os apelidos aceitos: id, nome e formas sem acento."""
    mapa: dict[str, str] = {}
    for c in categorias:
        cid, nome = c["id"], c["nome"]
        for apelido in (cid, nome, nome.replace("ç", "c")):
            mapa[_slug(apelido)] = cid
    mapa.setdefault("inv", "investimento")
    mapa.setdefault("edu", "educacao")
    mapa.setdefault("assin", "assinaturas")
    return mapa
