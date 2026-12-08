"""Projeção do fechamento: quanto o mês deve fechar, no ritmo de costume.

    projeção = o que já está lançado
             + ritmo diário do gasto variável nos meses anteriores
               × dias que faltam

Só o gasto variável tem ritmo. Assinaturas e parcelas são fixas: entram no
começo do mês (ou quando a fatura mostra) e já estão no "lançado", então
projetá-las seria contar de novo.

O ritmo é o dos meses anteriores, não o deste. Testado nos meses fechados
(projetando cada um nos dias 5, 10, 15, 20 e 25 e comparando com o real), o
ritmo do próprio mês errou em média 30% e sempre para cima, porque o gasto
variável se concentra no começo do período. O dos 3 meses anteriores errou
14%, com 24% no dia 5 e 7% no dia 25.

Conta e cartão andam em períodos diferentes dentro do mesmo mês (calendário x
fatura), então cada um é projetado no seu. Tudo é por categoria e somado,
então o total projetado é a soma das categorias.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import date

from . import db

MESES_BASE = 3
_PARCELA = re.compile(r"\s\d{1,2}/\d{1,2}$")   # "Loja 2/4"


def _fixo(l: sqlite3.Row) -> bool:
    return (l["assinatura_id"] is not None or l["parcelamento_id"] is not None
            or bool(_PARCELA.search(l["nome"])))


def _periodos(con, mes) -> dict[str, tuple[date, date]]:
    return {"conta": db.intervalo_conta(con, mes),
            "cartao": (date.fromisoformat(mes["inicio"]), date.fromisoformat(mes["fim"]))}


def _variavel(con, mes) -> dict[tuple[str, str], int]:
    """Gasto variável do mês por (categoria, meio)."""
    out: dict[tuple[str, str], int] = {}
    for l in con.execute("SELECT * FROM lancamento WHERE ciclo_id = ? AND categoria_id != 'investimento'",
                         (mes["id"],)):
        if not _fixo(l):
            k = (l["categoria_id"], l["meio"])
            out[k] = out.get(k, 0) + l["valor_cents"] + l["iof_cents"]
    return out


def _ritmo_historico(con, mes) -> tuple[dict[tuple[str, str], float], list[str]]:
    """Média do gasto variável por dia, por (categoria, meio), nos meses
    anteriores que têm algum gasto (mês vazio é falta de dado, não economia)."""
    anteriores = []
    for m in con.execute("SELECT * FROM ciclo WHERE fim < ? ORDER BY fim DESC", (mes["inicio"],)):
        v = _variavel(con, m)
        if sum(v.values()) > 0:
            anteriores.append((m, v))
        if len(anteriores) == MESES_BASE:
            break
    soma: dict[tuple[str, str], float] = {}
    for m, v in anteriores:
        per = _periodos(con, m)
        for (cat, meio), cents in v.items():
            ini, fim = per[meio]
            soma[(cat, meio)] = soma.get((cat, meio), 0.0) + cents / ((fim - ini).days + 1)
    n = len(anteriores)
    return {k: s / n for k, s in soma.items()}, [m["rotulo"] for m, _ in anteriores]


def projetar(con: sqlite3.Connection, mes: sqlite3.Row, hoje: date | None = None) -> dict:
    """Projeção do mês, no total e por categoria.

    `base` diz de onde veio o ritmo: "historico" (meses anteriores), "mes"
    (sem histórico, o ritmo do próprio mês) ou "encerrado" (não falta dia).
    """
    hoje = hoje or date.today()
    rec = mes["recebimento_cents"]

    faltam, corridos = {}, {}
    for meio, (ini, fim) in _periodos(con, mes).items():
        total = (fim - ini).days + 1
        c = min(max((hoje - ini).days + 1, 0), total)
        corridos[meio], faltam[meio] = c, total - c

    ritmo, base_meses = _ritmo_historico(con, mes)
    base = "historico"
    if not base_meses:
        base = "mes"
        ritmo = {k: v / corridos[k[1]] for k, v in _variavel(con, mes).items() if corridos[k[1]]}
    if not any(faltam.values()):
        base = "encerrado"

    categorias = {}
    for r in db.resumo_categorias(con, mes["id"]):
        proj = r["gasto_cents"]
        if r["id"] != "investimento":   # investimento é meta, não gasto
            proj += round(sum(ritmo.get((r["id"], meio), 0.0) * faltam[meio] for meio in faltam))
        orcado = r["orcado_cents"]
        categorias[r["id"]] = {
            "projecao_cents": proj,
            "pct_do_orcamento": (proj / orcado * 100) if orcado else 0.0,
            "estado": "good" if r["id"] == "investimento" else db._estado(proj, orcado),
        }

    total = sum(v["projecao_cents"] for k, v in categorias.items() if k != "investimento")
    return {
        "total_cents": total,
        "pct": (total / rec * 100) if rec else 0.0,
        "estado": db._estado(total, rec),
        "categorias": categorias,
        "base": base,
        "meses_base": base_meses,
    }
