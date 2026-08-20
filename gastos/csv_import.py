"""Importa extrato bancário em CSV (Inter, Nubank, ...) para o banco.

Cada banco exporta um layout diferente — o formato é detectado pelo cabeçalho,
não pela extensão do arquivo, então um `gastos importar extrato.csv` funciona
para qualquer um dos dois sem flag.

Só saída de dinheiro (valor negativo) vira gasto. Entrada (Pix recebido,
resgate, transferência recebida) é o banco te devolvendo ou te pagando, não
você gastando. Pagamento de fatura também fica de fora: é a conta corrente
saldando compras que — se já lançadas uma a uma — já viraram gasto na hora da
compra; contar de novo duplicaria. Aplicação é a exceção: sai da conta como as
outras, mas vira gasto na categoria "investimento", que é exatamente o que
essa categoria mede.

Extrato tem janela móvel — baixar de novo cobre datas já importadas — então
cada movimento é conferido contra o banco (mesma data, valor e nome) antes de
virar lançamento novo.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .money import parse as parse_money

_FATURA = re.compile(r"pagamento\s+de\s+fatura", re.IGNORECASE)
_ENTRADA = re.compile(
    r"recebid[ao]|\bresgate\b|cr[ée]dito em conta", re.IGNORECASE
)
_APLICACAO = re.compile(r"aplica[cç][ãa]o", re.IGNORECASE)

_DATA_BR = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{2,4})$")


class FormatoDesconhecido(ValueError):
    pass


@dataclass
class Movimento:
    data: date
    nome: str
    valor_cents: int          # sinal original do extrato: negativo = saída
    categoria_sugerida: str | None = None
    origem_txt: str = ""      # histórico/descrição bruta, só para o regex de filtro


@dataclass
class RelatorioImportacao:
    formato: str
    lidos: int = 0
    inseridos: int = 0
    duplicados: int = 0
    ignorados_entrada: int = 0
    ignorados_fatura: int = 0
    sem_categoria: list[dict] = field(default_factory=list)


def _data_br(texto: str) -> date:
    m = _DATA_BR.match(texto.strip())
    if not m:
        raise ValueError(f"data inválida: {texto!r}")
    dia, mes, ano = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if ano < 100:
        ano += 2000
    return date(ano, mes, dia)


def detectar_formato(texto: str) -> str:
    for linha in texto.splitlines()[:8]:
        baixo = linha.strip().lower()
        if baixo.startswith("data,valor,identificador"):
            return "nubank"
        if "data lançamento" in baixo and ";" in linha:
            return "inter"
    raise FormatoDesconhecido(
        "formato de extrato não reconhecido — modelos aceitos: Inter, Nubank"
    )


def _ler_inter(texto: str) -> list[Movimento]:
    linhas = texto.splitlines()
    inicio = next(
        (i for i, l in enumerate(linhas) if l.strip().lower().startswith("data lançamento")),
        None,
    )
    if inicio is None:
        raise FormatoDesconhecido("cabeçalho do extrato Inter não encontrado")

    leitor = csv.DictReader(linhas[inicio:], delimiter=";")
    out = []
    for row in leitor:
        data_txt = (row.get("Data Lançamento") or "").strip()
        valor_txt = (row.get("Valor") or "").strip()
        if not data_txt or not valor_txt:
            continue
        try:
            d = _data_br(data_txt)
            valor_cents = parse_money(valor_txt)
        except ValueError:
            continue

        historico = (row.get("Histórico") or "").strip()
        descricao = (row.get("Descrição") or "").strip()
        nome = descricao or historico or "(sem nome)"
        out.append(Movimento(
            data=d, nome=nome, valor_cents=valor_cents,
            origem_txt=f"{historico} {descricao}",
        ))
    return out


def _ler_nubank(texto: str) -> list[Movimento]:
    leitor = csv.DictReader(io.StringIO(texto))
    out = []
    for row in leitor:
        data_txt = (row.get("Data") or "").strip()
        valor_txt = (row.get("Valor") or "").strip()
        if not data_txt or not valor_txt:
            continue
        try:
            d = _data_br(data_txt)
            valor_cents = parse_money(valor_txt)
        except ValueError:
            continue

        nome = (row.get("Descrição") or "").strip() or "(sem nome)"
        out.append(Movimento(data=d, nome=nome, valor_cents=valor_cents, origem_txt=nome))
    return out


_LEITORES = {"inter": _ler_inter, "nubank": _ler_nubank}


def ler_csv(caminho: Path) -> tuple[str, list[Movimento]]:
    texto = Path(caminho).read_text(encoding="utf-8-sig", errors="replace")
    formato = detectar_formato(texto)
    return formato, _LEITORES[formato](texto)


def extrair_gastos(movimentos: list[Movimento]) -> tuple[list[Movimento], dict[str, int]]:
    """Separa os movimentos que são gasto de verdade — ver docstring do módulo."""
    gastos = []
    ignorados = {"entradas": 0, "fatura": 0}
    for m in movimentos:
        if _FATURA.search(m.origem_txt):
            ignorados["fatura"] += 1
            continue
        if m.valor_cents >= 0 or _ENTRADA.search(m.origem_txt):
            ignorados["entradas"] += 1
            continue
        if _APLICACAO.search(m.origem_txt):
            m.categoria_sugerida = "investimento"
        gastos.append(m)
    return gastos, ignorados


def _duplicado(con, data_iso: str, valor_cents: int, nome: str) -> bool:
    return con.execute(
        "SELECT 1 FROM lancamento WHERE data = ? AND valor_cents = ? AND LOWER(nome) = LOWER(?) LIMIT 1",
        (data_iso, valor_cents, nome),
    ).fetchone() is not None


def importar(con, caminho: Path) -> RelatorioImportacao:
    from . import db

    formato, movimentos = ler_csv(caminho)
    gastos, ignorados = extrair_gastos(movimentos)
    rel = RelatorioImportacao(
        formato=formato, lidos=len(movimentos),
        ignorados_entrada=ignorados["entradas"], ignorados_fatura=ignorados["fatura"],
    )

    vistos_no_lote: set[tuple[str, int, str]] = set()
    for m in gastos:
        valor_abs = abs(m.valor_cents)
        chave = (m.data.isoformat(), valor_abs, m.nome.strip().lower())
        if chave in vistos_no_lote or _duplicado(con, *chave):
            rel.duplicados += 1
            continue

        cat = m.categoria_sugerida or db.sugerir_categoria(con, m.nome)
        if not cat:
            rel.sem_categoria.append({
                "data": m.data.isoformat(), "nome": m.nome, "valor_cents": valor_abs,
            })
            continue

        db.inserir_lancamento(con, m.data, m.nome, cat, valor_abs, origem="extrato")
        rel.inseridos += 1
        vistos_no_lote.add(chave)

    return rel
