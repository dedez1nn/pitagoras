"""Importa a planilha.ods para o banco.

Lê o content.xml direto do zip em vez de usar uma biblioteca de ODS: as
células já vêm tipadas (office:value para dinheiro, office:date-value para
datas), então os valores entram sem passar por parse de texto formatado — e o
total importado bate com o da planilha até o centavo.

O layout esperado é o da aba Ago-26:
  A3            recebimento do ciclo
  E1            período, no formato "GASTOS (18 jul - 18 ago)"
  A5:B9         orçamento: categoria | percentual
  G:K           lançamentos: nome | categoria | IOF | valor | data
  A15:C21       assinaturas: nome | valor | IOF
"""

from __future__ import annotations

import re
import unicodedata
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from .config import MESES_ABREV
from .money import parse as parse_money

NS_T = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
NS_O = "{urn:oasis:names:tc:opendocument:xmlns:office:1.0}"

# Nomes como aparecem na planilha -> id de categoria no banco.
ALIAS_CATEGORIA = {
    "inv": "investimento", "investimento": "investimento",
    "educacao": "educacao", "lazer": "lazer",
    "assinaturas": "assinaturas", "jogos": "jogos",
}

MES_NUM = {m.lower(): i + 1 for i, m in enumerate(MESES_ABREV)}
_PERIODO = re.compile(
    r"\((\d{1,2})\s*([a-zç]{3})[a-zç]*\s*[-–—]\s*(\d{1,2})\s*([a-zç]{3})", re.IGNORECASE
)


def _slug(texto: str) -> str:
    s = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def categoria_id(texto: str) -> str | None:
    return ALIAS_CATEGORIA.get(_slug(texto))


def _cents(valor) -> int:
    """office:value vem como float; passa por Decimal para não perder centavo."""
    if valor in (None, ""):
        return 0
    return int((Decimal(str(valor)) * 100).quantize(Decimal("1")))


@dataclass
class Celula:
    texto: str = ""
    valor: float | None = None
    data: date | None = None
    tipo: str | None = None

    def __bool__(self) -> bool:
        return bool(self.texto) or self.valor is not None or self.data is not None


@dataclass
class AbaImportada:
    rotulo: str
    inicio: date | None = None
    fim: date | None = None
    recebimento_cents: int = 0
    orcamento: dict[str, float] = field(default_factory=dict)
    lancamentos: list[dict] = field(default_factory=list)
    assinaturas: list[dict] = field(default_factory=list)


def _ler_grade(tabela: ET.Element) -> list[list[Celula]]:
    """Expande number-columns-repeated para uma grade indexável por coluna."""
    grade: list[list[Celula]] = []
    for linha in tabela.iter(NS_T + "table-row"):
        rep_linha = int(linha.get(NS_T + "number-rows-repeated", "1"))
        celulas: list[Celula] = []
        for c in linha.iter(NS_T + "table-cell"):
            rep = int(c.get(NS_T + "number-columns-repeated", "1"))
            # Repetições enormes são só o preenchimento até o fim da planilha.
            if rep > 200:
                rep = 1
            dv = c.get(NS_O + "date-value")
            cel = Celula(
                texto="".join(c.itertext()).strip(),
                valor=(float(c.get(NS_O + "value")) if c.get(NS_O + "value") else None),
                data=(date.fromisoformat(dv[:10]) if dv else None),
                tipo=c.get(NS_O + "value-type"),
            )
            celulas.extend([cel] * rep)
        grade.extend([celulas] * min(rep_linha, 200))
    return grade


def _cel(grade, r: int, c: int) -> Celula:
    try:
        return grade[r][c]
    except IndexError:
        return Celula()


def _periodo(grade, rotulo: str) -> tuple[date | None, date | None]:
    """Lê "GASTOS (18 jul - 18 ago)" do cabeçalho e resolve os anos."""
    from .ciclo import parse_rotulo

    ano_fim, _ = parse_rotulo(rotulo)
    for r in range(0, min(4, len(grade))):
        for c in range(0, min(12, len(grade[r]))):
            m = _PERIODO.search(_cel(grade, r, c).texto)
            if not m:
                continue
            d1, m1, d2, m2 = int(m.group(1)), _slug(m.group(2)), int(m.group(3)), _slug(m.group(4))
            n1, n2 = MES_NUM.get(m1), MES_NUM.get(m2)
            if not n1 or not n2:
                continue
            ano_ini = ano_fim - 1 if n1 > n2 else ano_fim
            try:
                return date(ano_ini, n1, d1), date(ano_fim, n2, d2)
            except ValueError:
                return None, None
    return None, None


def ler_aba(tabela: ET.Element) -> AbaImportada | None:
    rotulo = tabela.get(NS_T + "name", "").strip()
    grade = _ler_grade(tabela)
    if not grade:
        return None

    aba = AbaImportada(rotulo=rotulo)
    aba.inicio, aba.fim = _periodo(grade, rotulo)

    # Recebimento: A3.
    a3 = _cel(grade, 2, 0)
    aba.recebimento_cents = _cents(a3.valor) if a3.valor is not None else 0

    # Orçamento: coluna A com o nome e coluna B com o percentual.
    for r in range(3, min(12, len(grade))):
        cat = categoria_id(_cel(grade, r, 0).texto)
        pct = _cel(grade, r, 1)
        if cat and pct.tipo == "percentage" and pct.valor is not None:
            aba.orcamento[cat] = float(pct.valor)

    # Lançamentos.
    #
    # As colunas não são fixas: linhas que carregam outros blocos à esquerda
    # (o de assinaturas, por exemplo) empurram o registro, e o LibreOffice
    # colapsa células vazias de formas diferentes por linha. O que é estável é
    # o registro em si — nome, categoria, IOF, valor e data são cinco células
    # contíguas terminando na data. Então a data é a âncora, e os outros
    # campos são lidos para trás a partir dela.
    for r in range(len(grade)):
        col_data = next((c for c, cel in enumerate(grade[r]) if cel.data), None)
        if col_data is None or col_data < 4:
            continue
        base = col_data - 4
        cat = categoria_id(_cel(grade, r, base + 1).texto)
        valor = _cel(grade, r, base + 3)
        if not cat or valor.valor is None:
            continue
        aba.lancamentos.append({
            "data": grade[r][col_data].data,
            "nome": _cel(grade, r, base).texto or "(sem nome)",
            "categoria_id": cat,
            "valor_cents": _cents(valor.valor),
            "iof_cents": _cents(_cel(grade, r, base + 2).valor),
        })

    # Assinaturas: bloco iniciado pelo cabeçalho NOME | VALOR na coluna A.
    inicio_subs = None
    for r in range(len(grade)):
        if _slug(_cel(grade, r, 0).texto) == "nome" and _slug(_cel(grade, r, 1).texto) == "valor":
            inicio_subs = r + 1
            break
    if inicio_subs is not None:
        for r in range(inicio_subs, len(grade)):
            nome = _cel(grade, r, 0).texto
            valor = _cel(grade, r, 1)
            if not nome or valor.valor is None:
                break
            aba.assinaturas.append({
                "nome": nome,
                "valor_cents": _cents(valor.valor),
                "iof_cents": _cents(_cel(grade, r, 2).valor),
            })

    return aba


def ler_ods(caminho: Path) -> list[AbaImportada]:
    with zipfile.ZipFile(caminho) as z:
        raiz = ET.fromstring(z.read("content.xml"))
    abas = []
    for tabela in raiz.iter(NS_T + "table"):
        nome = tabela.get(NS_T + "name", "")
        if _slug(nome) in ("resumo", ""):
            continue  # a aba Resumo é derivada; o banco recalcula
        aba = ler_aba(tabela)
        if aba and (aba.lancamentos or aba.recebimento_cents):
            abas.append(aba)
    return abas


def importar(con, caminho: Path, substituir: bool = False) -> dict:
    """Grava as abas no banco. Devolve um relatório para conferência."""
    from . import db

    abas = ler_ods(Path(caminho))
    rel = {"ciclos": [], "assinaturas": 0, "total_cents": 0}

    for aba in abas:
        existente = db.obter_ciclo(con, aba.rotulo)
        if existente and not substituir:
            rel["ciclos"].append({"rotulo": aba.rotulo, "status": "já existe, pulado", "n": 0})
            continue
        if existente:
            con.execute("DELETE FROM ciclo WHERE id = ?", (existente["id"],))

        ciclo_id = db.criar_ciclo(
            con, aba.rotulo, aba.recebimento_cents,
            inicio=aba.inicio, fim=aba.fim,
            orcamentos=aba.orcamento or None,
        )
        for l in aba.lancamentos:
            con.execute(
                """INSERT INTO lancamento
                   (ciclo_id, data, nome, categoria_id, valor_cents, iof_cents,
                    origem, criado_em)
                   VALUES (?,?,?,?,?,?,'import',datetime('now'))""",
                (ciclo_id, l["data"].isoformat(), l["nome"], l["categoria_id"],
                 l["valor_cents"], l["iof_cents"]),
            )
        total = sum(l["valor_cents"] + l["iof_cents"] for l in aba.lancamentos)
        rel["total_cents"] += total
        rel["ciclos"].append({
            "rotulo": aba.rotulo, "status": "importado",
            "n": len(aba.lancamentos), "total_cents": total,
            "inicio": aba.inicio, "fim": aba.fim,
        })

        # As assinaturas viram cadastro, para os próximos ciclos se lançarem sozinhos.
        for s in aba.assinaturas:
            db.upsert_assinatura(con, s["nome"], s["valor_cents"], s["iof_cents"])
            rel["assinaturas"] += 1

    return rel
