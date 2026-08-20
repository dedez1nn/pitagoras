"""Matemática financeira: taxa implícita de parcelamento e decisão parcelar/à vista.

Migrado de t.py e test.py. Aqui é o único lugar do sistema que trabalha em
float — taxas são inerentemente fracionárias e os métodos numéricos precisam
disso. Dinheiro entra e sai em reais (float) nesta fronteira; o resto do
sistema converte de/para centavos.
"""

from __future__ import annotations

from dataclasses import dataclass

from .ciclo import dias_ate_primeira_parcela
from .config import DIA_FECHAMENTO, DIA_VENCIMENTO

# Diferenças de poucos centavos entre pmt*n e o valor à vista vêm do
# arredondamento de preço da loja, não de juros reais.
MARGEM_ARREDONDAMENTO = 0.15


def taxa_mensal_equivalente(taxa_anual: float) -> float:
    """0,105 a.a. -> taxa mensal equivalente em juros compostos."""
    return (1 + taxa_anual) ** (1 / 12) - 1


def _f_pmt(i: float, pv: float, pmt: float, n: int) -> float:
    if i == 0:
        return pv / n - pmt
    fator = (1 + i) ** n
    return pv * i * fator / (fator - 1) - pmt


def _f_pmt_linha(i: float, pv: float, pmt: float, n: int, h: float = 1e-6) -> float:
    return (_f_pmt(i + h, pv, pmt, n) - _f_pmt(i - h, pv, pmt, n)) / (2 * h)


def taxa_implicita(
    pv: float, pmt: float, n: int,
    chute: float = 0.01, tol: float = 1e-10, max_iter: int = 1000,
) -> float:
    """Taxa de juros por período embutida num parcelamento, via Newton-Raphson.

    É a taxa que faz a parcela calculada bater com a parcela cobrada. Se o
    total parcelado bate com o valor à vista dentro da margem de
    arredondamento, é parcelamento sem juros e a resposta é exatamente zero.
    """
    if abs(pmt * n - pv) <= MARGEM_ARREDONDAMENTO:
        return 0.0

    i = chute
    for _ in range(max_iter):
        fi = _f_pmt(i, pv, pmt, n)
        if abs(fi) < tol:
            return i
        derivada = _f_pmt_linha(i, pv, pmt, n)
        if derivada == 0:
            raise ZeroDivisionError("derivada nula — tente outro chute inicial")
        novo = i - fi / derivada
        if novo <= -1:
            novo = (i - 1) / 2
        if abs(novo - i) < tol:
            return novo
        i = novo
    raise RuntimeError("não convergiu")


def simula_investimento(
    valor_inicial: float, taxa_anual: float, n_meses: int,
    retirada_mensal: float = 0.0, carencia_dias: int = 0,
) -> tuple[list[tuple[int, float]], bool, float]:
    """Evolução do saldo investido enquanto paga as parcelas.

    O saldo rende primeiro e a retirada sai depois (`saldo * (1+i) - parcela`),
    representando a parcela debitada no vencimento da fatura: o dinheiro rende
    quase o mês inteiro antes de sair. A carência é o período entre a compra e
    o vencimento da primeira parcela, em que nada é descontado.

    Se o saldo fica negativo, a simulação para e mantém o valor negativo — o
    déficit precisa aparecer, não ser mascarado por um zero.
    """
    i = round(taxa_mensal_equivalente(taxa_anual) * 100, 2) / 100
    valor = round(valor_inicial, 2)

    rendimento_carencia = 0.0
    if carencia_dias > 0:
        rendimento_carencia = round(valor * ((1 + i) ** (carencia_dias / 30) - 1), 2)
        valor = round(valor + rendimento_carencia, 2)

    historico = [(0, valor)]
    esgotou = False
    for mes in range(1, n_meses + 1):
        valor = round(valor * (1 + i) - retirada_mensal, 2)
        historico.append((mes, valor))
        if valor < 0:
            esgotou = True
            break

    return historico, esgotou, rendimento_carencia


def taxa_real_anual(taxa_anual: float, ipca_mensal: float) -> float:
    """Retorno anual real (acima da inflação), pela equação de Fisher.

    O IPCA do BCB vem mensal; anualiza compondo antes de descontar da taxa
    nominal — comparar taxa anual com IPCA mensal direto subestimaria a
    inflação acumulada do ano.
    """
    ipca_anual = (1 + ipca_mensal) ** 12 - 1
    return (1 + taxa_anual) / (1 + ipca_anual) - 1


def projetar_investimento(
    valor_inicial: float, cdi_anual: float, ipca_mensal: float | None,
    horizontes: list[int] = [3, 6, 12, 24],
) -> list[dict]:
    """Saldo projetado em cada horizonte, nominal (CDI) e real (CDI - IPCA).

    "Real" mede o que o dinheiro realmente compra depois — é o número que
    importa pra decidir se vale deixar aplicado. Some com IPCA indisponível
    devolve só o nominal.
    """
    real_anual = taxa_real_anual(cdi_anual, ipca_mensal) if ipca_mensal is not None else None
    out = []
    for n in horizontes:
        nominal, _, _ = simula_investimento(valor_inicial, cdi_anual, n)
        item = {"meses": n, "nominal": round(nominal[-1][1], 2)}
        if real_anual is not None:
            real, _, _ = simula_investimento(valor_inicial, real_anual, n)
            item["real"] = round(real[-1][1], 2)
        out.append(item)
    return out


@dataclass
class Cenario:
    nome: str
    parcelamento: str
    timing: str
    saldo_final: float
    esgotou: bool
    taxa_implicita: float
    recomendado: bool


def comparar(
    valor_vista: float, opcoes: list[dict], taxa_cdi_anual: float,
    dia_fechamento: int = DIA_FECHAMENTO, dia_vencimento: int = DIA_VENCIMENTO,
) -> tuple[list[Cenario], Cenario]:
    """Compara opções de parcelamento contra pagar à vista (referência R$ 0,00).

    Cada opção é simulada em dois dias de compra que maximizam a carência: o
    dia seguinte ao vencimento (a fatura acabou de ser paga) e o dia 1 do mês.

    Uma opção cuja taxa implícita supera a cdi mensal é marcada como não
    recomendada mesmo que a carência deixe o número final positivo — esse
    ganho vem do float do cartão, não do parcelamento, e some se você comprar
    em outro dia.

    opcoes: [{'nome': str, 'pmt': float, 'n_meses': int}]
    """
    cdi_mensal = round(taxa_mensal_equivalente(taxa_cdi_anual) * 100, 2) / 100

    dia_apos_venc = dia_vencimento + 1
    car_apos_venc = dias_ate_primeira_parcela(dia_apos_venc, dia_fechamento, dia_vencimento)
    car_dia_1 = dias_ate_primeira_parcela(1, dia_fechamento, dia_vencimento)

    resultados = [Cenario("À vista", "-", "-", 0.0, False, 0.0, True)]

    for op in opcoes:
        taxa = taxa_implicita(valor_vista, op["pmt"], op["n_meses"])
        sem_juros = taxa == 0.0
        recomendado = sem_juros or taxa <= cdi_mensal

        for rotulo, carencia in [
            (f"dia {dia_apos_venc} — após venc. ({car_apos_venc}d)", car_apos_venc),
            (f"dia 1 do mês ({car_dia_1}d)", car_dia_1),
        ]:
            hist, esgotou, _ = simula_investimento(
                valor_vista, taxa_cdi_anual, op["n_meses"], op["pmt"], carencia
            )
            resultados.append(Cenario(
                nome=op["nome"],
                parcelamento=f"{op['n_meses']}x R$ {op['pmt']:,.2f}",
                timing=rotulo,
                saldo_final=hist[-1][1],
                esgotou=esgotou,
                taxa_implicita=taxa,
                recomendado=recomendado,
            ))

    candidatos = [r for r in resultados if r.recomendado]
    melhor = max(candidatos or resultados, key=lambda r: r.saldo_final)
    return resultados, melhor
