"""Ciclo de fatura — a unidade de tempo real deste app.

O mês do cartão não é o mês do calendário: ele fecha dia 18. Um gasto de 20 de
julho e um de 5 de agosto caem na mesma fatura, e é por fatura que o orçamento
faz sentido. Todo o resto do sistema é organizado em cima disso.

Cada ciclo guarda seu próprio intervalo no banco em vez de recalcular a partir
de uma regra global. Isso permite que o ciclo importado da planilha mantenha o
intervalo exato que ela usava (18/jul a 18/ago, com as duas pontas inclusivas)
enquanto os ciclos novos seguem a regra canônica sem sobreposição.
"""

from __future__ import annotations

import calendar
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta

from .config import DIA_FECHAMENTO, MESES_ABREV

_ROTULO = re.compile(r"^([A-Za-z]{3})-(\d{2})$")
_ROTULO_LIVRE = re.compile(r"^([A-Za-zçÇ]+)[\s\-/]*(\d{2,4})?$")
_MES_POR_NOME = {
    "jan": "Jan", "janeiro": "Jan",
    "fev": "Fev", "fevereiro": "Fev",
    "mar": "Mar", "marco": "Mar",
    "abr": "Abr", "abril": "Abr",
    "mai": "Mai", "maio": "Mai",
    "jun": "Jun", "junho": "Jun",
    "jul": "Jul", "julho": "Jul",
    "ago": "Ago", "agosto": "Ago",
    "set": "Set", "setembro": "Set",
    "out": "Out", "outubro": "Out",
    "nov": "Nov", "novembro": "Nov",
    "dez": "Dez", "dezembro": "Dez",
}


def _slug(texto: str) -> str:
    s = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return s.lower()


@dataclass(frozen=True)
class Ciclo:
    rotulo: str
    inicio: date
    fim: date
    recebimento_cents: int = 0

    def contem(self, d: date) -> bool:
        return self.inicio <= d <= self.fim

    @property
    def dias(self) -> int:
        return (self.fim - self.inicio).days + 1

    def dia_corrido(self, hoje: date) -> int:
        """Quantos dias do ciclo já passaram, limitado ao intervalo."""
        if hoje < self.inicio:
            return 0
        if hoje > self.fim:
            return self.dias
        return (hoje - self.inicio).days + 1


def _clamp_dia(ano: int, mes: int, dia: int) -> date:
    """Fevereiro não tem dia 31; encosta no último dia do mês."""
    return date(ano, mes, min(dia, calendar.monthrange(ano, mes)[1]))


def rotulo_de(ano: int, mes: int) -> str:
    return f"{MESES_ABREV[mes - 1]}-{ano % 100:02d}"


def parse_rotulo(rotulo: str) -> tuple[int, int]:
    """'Ago-26' -> (2026, 8)."""
    m = _ROTULO.match(rotulo.strip())
    if not m:
        raise ValueError(f"rótulo de ciclo inválido: {rotulo!r}")
    abrev, aa = m.group(1).capitalize(), int(m.group(2))
    if abrev not in MESES_ABREV:
        raise ValueError(f"mês desconhecido em {rotulo!r}")
    return 2000 + aa, MESES_ABREV.index(abrev) + 1


def normalizar_rotulo(texto: str, hoje: date | None = None) -> str | None:
    """Aceita o nome do mês por extenso ou abreviado, acentuado ou não, com
    separador solto e ano de 2 ou 4 dígitos — ou sem ano, assumindo o
    corrente — e devolve o rótulo canônico ("Mmm-AA") que o resto do sistema
    entende. "Set-26" já canônico passa direto. None se não reconhecer nada;
    quem chama decide a mensagem de erro.
    """
    m = _ROTULO_LIVRE.match(texto.strip())
    if not m:
        return None
    abrev = _MES_POR_NOME.get(_slug(m.group(1)))
    if not abrev:
        return None
    ano_txt = m.group(2)
    ano = int(ano_txt) % 100 if ano_txt else (hoje or date.today()).year % 100
    return f"{abrev}-{ano:02d}"


def rotulo_para_data(d: date, dia_fechamento: int = DIA_FECHAMENTO) -> str:
    """Em qual fatura uma compra cai.

    Comprou até o dia do fechamento, entra na fatura que fecha neste mês.
    Comprou depois, só entra na do mês seguinte.
    """
    if d.day <= dia_fechamento:
        return rotulo_de(d.year, d.month)
    ano, mes = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    return rotulo_de(ano, mes)


def intervalo_canonico(rotulo: str, dia_fechamento: int = DIA_FECHAMENTO) -> tuple[date, date]:
    """Intervalo de um ciclo novo: do dia seguinte ao fechamento anterior até o fechamento."""
    ano, mes = parse_rotulo(rotulo)
    fim = _clamp_dia(ano, mes, dia_fechamento)
    ano_ant, mes_ant = (ano - 1, 12) if mes == 1 else (ano, mes - 1)
    inicio = _clamp_dia(ano_ant, mes_ant, dia_fechamento) + timedelta(days=1)
    return inicio, fim


def proximo_rotulo(rotulo: str) -> str:
    ano, mes = parse_rotulo(rotulo)
    return rotulo_de(ano + 1, 1) if mes == 12 else rotulo_de(ano, mes + 1)


def dias_ate_primeira_parcela(dia_compra: int, dia_fechamento: int, dia_vencimento: int) -> int:
    """Dias entre a compra e o vencimento da fatura em que ela cai.

    Usa um mês genérico de 30 dias, a mesma aproximação das calculadoras de
    cartão. Comprar logo após o fechamento maximiza esse prazo — é o "float"
    do cartão, e é ele que faz um parcelamento sem juros render dinheiro.
    """
    gap = (dia_vencimento - dia_fechamento) % 30 or 30
    if dia_compra <= dia_fechamento:
        ate_fechamento = dia_fechamento - dia_compra
    else:
        ate_fechamento = (dia_fechamento + 30) - dia_compra
    return ate_fechamento + gap
