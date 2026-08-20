"""CDI, Selic e IPCA a partir da API de séries do Banco Central (SGS).

Substitui o scraping de brasilindicadores.com.br dos scripts antigos. O SGS é
a fonte primária desses números e devolve JSON estável — não quebra quando um
site muda de HTML. Só usa urllib, sem dependência externa.

O resultado é cacheado no próprio banco: a taxa não muda dentro do dia, e o
painel não deve depender de rede para abrir.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta

SGS = {
    "cdi":   4389,   # CDI anualizado base 252, % a.a.
    "selic": 432,    # Selic meta definida pelo Copom, % a.a.
    "ipca":  433,    # IPCA mensal, % a.m.
}
_URL = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.{serie}/dados/ultimos/{n}?formato=json"
TIMEOUT = 6
VALIDADE_HORAS = 12


def _buscar(serie: int, n: int = 1) -> list[dict]:
    req = urllib.request.Request(
        _URL.format(serie=serie, n=n),
        headers={"User-Agent": "gastos/0.1", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.loads(r.read().decode("utf-8"))


def _do_cache(con, serie: int) -> tuple[float, str] | None:
    r = con.execute(
        "SELECT valor, data, buscado_em FROM indicador WHERE serie=? ORDER BY data DESC LIMIT 1",
        (serie,),
    ).fetchone()
    return (r["valor"], r["data"]) if r else None


def _fresco(con, serie: int) -> bool:
    r = con.execute(
        "SELECT buscado_em FROM indicador WHERE serie=? ORDER BY buscado_em DESC LIMIT 1",
        (serie,),
    ).fetchone()
    if not r:
        return False
    try:
        return datetime.fromisoformat(r["buscado_em"]) > datetime.now() - timedelta(hours=VALIDADE_HORAS)
    except ValueError:
        return False


def obter(con, nome: str, forcar: bool = False) -> dict:
    """Devolve {'nome', 'valor', 'data', 'origem'} — valor em % ao ano (ou a.m. no IPCA).

    Nunca levanta por falta de rede: cai para o cache e sinaliza a origem, para
    o painel poder mostrar que o número está velho em vez de não abrir.
    """
    serie = SGS[nome]

    if not forcar and _fresco(con, serie):
        cache = _do_cache(con, serie)
        if cache:
            return {"nome": nome, "valor": cache[0], "data": cache[1], "origem": "cache"}

    try:
        dados = _buscar(serie)
        if dados:
            d = dados[-1]
            dia, mes, ano = d["data"].split("/")
            iso = f"{ano}-{mes}-{dia}"
            valor = float(str(d["valor"]).replace(",", "."))
            con.execute(
                """INSERT INTO indicador (serie, data, valor, buscado_em) VALUES (?,?,?,?)
                   ON CONFLICT(serie, data) DO UPDATE SET
                     valor=excluded.valor, buscado_em=excluded.buscado_em""",
                (serie, iso, valor, datetime.now().isoformat(timespec="seconds")),
            )
            con.commit()
            return {"nome": nome, "valor": valor, "data": iso, "origem": "bcb"}
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, OSError):
        pass

    cache = _do_cache(con, serie)
    if cache:
        return {"nome": nome, "valor": cache[0], "data": cache[1], "origem": "cache-vencido"}
    return {"nome": nome, "valor": None, "data": None, "origem": "indisponível"}


def todos(con, forcar: bool = False) -> dict[str, dict]:
    return {n: obter(con, n, forcar) for n in SGS}


def cdi_anual(con) -> float:
    """CDI como fração (0,149 para 14,9%), para alimentar os cálculos de juros."""
    d = obter(con, "cdi")
    return (d["valor"] or 0.0) / 100.0


def ipca_mensal(con) -> float | None:
    """IPCA do mês como fração (0,005 para 0,5%), ou None se indisponível."""
    d = obter(con, "ipca")
    return (d["valor"] / 100.0) if d["valor"] is not None else None
