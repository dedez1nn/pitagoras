"""Parcelamentos, parcelar x à vista, investimento e indicadores."""

from __future__ import annotations

import json
import sys
from datetime import date

from .. import db, indicadores, juros
from ..config import DIA_FECHAMENTO, DIA_VENCIMENTO
from ..money import parse as parse_money
from ..money import fmt
from ..parser import _slug, mapa_categorias
from .comum import C, _erro


def cmd_parcelamento(args, con) -> int:
    cores = C(sys.stdout.isatty())
    if args.acao == "listar":
        parcs = db.listar_parcelamentos(con, so_ativos=not args.todos)
        if not parcs:
            print("nenhum parcelamento ativo." if not args.todos else "nenhum parcelamento cadastrado.")
            return 0
        cats = {c["id"]: c["nome"] for c in db.listar_categorias(con)}
        tv = 0
        for p in parcs:
            tv += p["valor_cents"] + p["iof_cents"]
            estado = "" if p["ativo"] else f" {cores.D}(concluído){cores.R}"
            marca = f" {cores.D}(investida){cores.R}" if p["investida"] else ""
            print(f"  {p['nome']:<20}{fmt(p['valor_cents']):>11}  "
                  f"{cores.D}{cats.get(p['categoria_id'], p['categoria_id']):<13}"
                  f"parcela {p['parcelas_lancadas']} de {p['n_parcelas']} meses{cores.R}{estado}{marca}")
        print(f"\n  {cores.B}{'total/mês':<20}{fmt(tv):>11}{cores.R}")
        return 0

    if args.acao == "registrar":
        if not args.nome or not args.valor or not args.n:
            return _erro(
                "uso: `gastos parcelamento registrar <nome> <valor_parcela> <n_parcelas> "
                "[--categoria cat] [--iof valor] [--data dd/mm/aaaa] [--investida]`", args)
        try:
            n_parcelas = int(args.n)
        except ValueError:
            return _erro(f"número de parcelas inválido: {args.n!r}", args)
        if n_parcelas < 1:
            return _erro("número de parcelas precisa ser ao menos 1", args)

        cats = db.listar_categorias(con)
        mapa = mapa_categorias(cats)
        cat_id = mapa.get(_slug(args.categoria)) if args.categoria else None
        if args.categoria and not cat_id:
            return _erro(
                "categoria desconhecida — informe uma de: " + ", ".join(c["nome"] for c in cats), args)
        if not cat_id:
            cat_id = db.sugerir_categoria(con, args.nome) or "lazer"

        data_compra = date.today()
        if args.data:
            try:
                dia, mes, *resto = args.data.split("/")
                ano = int(resto[0]) if resto else date.today().year
                if ano < 100:
                    ano += 2000
                data_compra = date(ano, int(mes), int(dia))
            except (ValueError, IndexError):
                return _erro(f"data inválida: {args.data!r}. Use dd/mm/aaaa", args)

        iof = parse_money(args.iof) if args.iof else 0
        resultado = db.registrar_parcelamento(
            con, args.nome, parse_money(args.valor), n_parcelas, cat_id,
            iof_cents=iof, data_compra=data_compra, investida=args.investida,
        )
        con.commit()
        nomes = {cc["id"]: cc["nome"] for cc in cats}
        n_lancadas, meses = resultado["parcelas_lancadas"], resultado["meses"]
        print(f"{cores.G}✓{cores.R} {args.nome} · {n_parcelas}x {fmt(parse_money(args.valor))} · "
              f"{nomes.get(cat_id, cat_id)}")
        if args.investida:
            total = (parse_money(args.valor) + iof) * n_parcelas
            print(f"  {cores.D}investida: {fmt(total)} caiu no porquinho em "
                  f"{data_compra.strftime('%d/%m')}; cada parcela sai de lá sozinha{cores.R}")
        if n_lancadas <= 1:
            print(f"  {cores.D}parcela 1 de {n_parcelas} meses lançada em {meses[0]}; "
                  f"as demais saem sozinhas a cada `gastos mes novo`{cores.R}")
        else:
            faixa = meses[0] if meses[0] == meses[-1] else f"{meses[0]} → {meses[-1]}"
            print(f"  {cores.Y}retroativo: parcelas 1 a {n_lancadas} de {n_parcelas} meses "
                  f"lançadas de uma vez ({faixa}){cores.R}")
            restantes = n_parcelas - n_lancadas
            if restantes == 1:
                print(f"  {cores.D}falta 1 parcela — sai sozinha a cada `gastos mes novo`{cores.R}")
            elif restantes > 1:
                print(f"  {cores.D}faltam {restantes} parcelas — saem sozinhas a cada `gastos mes novo`{cores.R}")
            else:
                print(f"  {cores.D}parcelamento concluído{cores.R}")
        return 0
    return 1


def cmd_parcela(args, con) -> int:
    cores = C(sys.stdout.isatty())
    vista = parse_money(args.valor) / 100.0

    opcoes = []
    for i, spec in enumerate(args.opcao, start=1):
        try:
            n_txt, pmt_txt = spec.split("x", 1)
            opcoes.append({
                "nome": f"opção {i}",
                "n_meses": int(n_txt),
                "pmt": parse_money(pmt_txt) / 100.0,
            })
        except (ValueError, IndexError):
            return _erro(f"opção inválida: {spec!r}. Use o formato 10x110,00", args)

    if not opcoes:
        return _erro("informe ao menos uma opção. Ex: `gastos parcela 1000,00 10x110,00`", args)

    cdi = (parse_money(args.cdi) / 10000.0) if args.cdi else indicadores.cdi_anual(con)
    if not cdi:
        return _erro("sem CDI disponível — passe --cdi 14,9", args)

    resultados, melhor = juros.comparar(vista, opcoes, cdi, DIA_FECHAMENTO, DIA_VENCIMENTO)

    print(f"À vista: {cores.B}{fmt(round(vista * 100))}{cores.R}   "
          f"CDI: {cdi * 100:.2f}% a.a.   "
          f"{cores.D}fatura fecha dia {DIA_FECHAMENTO}, vence dia {DIA_VENCIMENTO}{cores.R}\n")
    print(f"  {'Opção':<10}{'Parcelamento':<18}{'Quando comprar':<30}{'Ganho':>12}  Situação")
    for r in resultados:
        obs = []
        if r.esgotou:
            obs.append("esgotou antes do fim")
        if not r.recomendado:
            obs.append(f"{cores.V}NÃO RECOMENDADO (juros {r.taxa_implicita*100:.2f}% a.m. > CDI){cores.R}")
        cor = cores.G if r.saldo_final > 0 else ""
        print(f"  {r.nome:<10}{r.parcelamento:<18}{r.timing:<30}"
              f"{cor}R$ {r.saldo_final:>9,.2f}{cores.R}  {'; '.join(obs)}")

    print(f"\n  {cores.B}→ {melhor.nome}{cores.R} ({melhor.parcelamento}, {melhor.timing})")
    if melhor.saldo_final <= 0:
        print(f"  {cores.Y}nenhuma opção supera pagar à vista{cores.R}")
    else:
        print(f"  {cores.G}ganho de R$ {melhor.saldo_final:,.2f} deixando o dinheiro no CDI{cores.R}")
    return 0


def cmd_investir(args, con) -> int:
    """Aportar é só `gastos add <valor> investimento` — o categoria já existe
    e conta pro orçamento do mês. Aqui é só o saldo acumulado e o resgate."""
    cores = C(sys.stdout.isatty())
    if args.acao == "saldo":
        saldo = db.saldo_investido(con)
        cdi = indicadores.cdi_anual(con)
        ipca = indicadores.ipca_mensal(con)
        print(f"  {cores.B}investido{cores.R}: {fmt(saldo)}")
        if saldo <= 0:
            print(f"  {cores.D}nada investido ainda — `gastos add <valor> investimento`{cores.R}")
            return 0
        if not cdi:
            print(f"  {cores.Y}CDI indisponível — sem projeção{cores.R}")
            return 0
        proj = juros.projetar_investimento(saldo / 100.0, cdi, ipca)
        print(f"  {cores.D}CDI {cdi*100:.2f}% a.a."
              + (f" · IPCA {ipca*100:.2f}% a.m." if ipca else "") + f"{cores.R}\n")
        print(f"  {'Meses':<8}{'Nominal':>14}{'Real (acima da inflação)':>28}")
        for p in proj:
            nominal_txt = f"R$ {p['nominal']:,.2f}"
            real_txt = f"R$ {p['real']:,.2f}" if "real" in p else "—"
            print(f"  {p['meses']:<8}{nominal_txt:>14}{real_txt:>28}")
        return 0

    if args.acao == "resgatar":
        if not args.valor:
            return _erro(
                "informe o valor. Ex: `gastos investir resgatar 68,00 jogo --lancamento 42`", args)
        valor = parse_money(args.valor)
        lanc_id = None
        if args.lancamento:
            try:
                lanc_id = int(args.lancamento)
            except ValueError:
                return _erro(f"id de lançamento inválido: {args.lancamento!r}", args)
            if not con.execute("SELECT 1 FROM lancamento WHERE id=?", (lanc_id,)).fetchone():
                return _erro(f"lançamento {lanc_id} não existe", args)
        novo_id = db.registrar_resgate(con, valor, args.nome, lanc_id)
        con.commit()
        saldo = db.saldo_investido(con)
        ligado = f" · associado ao lançamento {lanc_id}" if lanc_id else ""
        print(f"{cores.G}✓{cores.R} resgate de {fmt(valor)}{f' ({args.nome})' if args.nome else ''}"
              f"{ligado}")
        print(f"  {cores.D}saldo investido agora: {fmt(saldo)}{cores.R}")
        return 0
    return 1


def cmd_indicadores(args, con) -> int:
    dados = indicadores.todos(con, forcar=args.atualizar)
    if args.json:
        print(json.dumps(dados, ensure_ascii=False))
        return 0
    for nome, d in dados.items():
        v = f"{d['valor']:.2f}%" if d["valor"] is not None else "—"
        unidade = "a.m." if nome == "ipca" else "a.a."
        print(f"  {nome.upper():<6}{v:>8} {unidade}   {d['data'] or ''}  ({d['origem']})")
    return 0


def registrar(sub) -> None:
    pm = sub.add_parser("parcelamento", help="registra uma compra parcelada e materializa as parcelas")
    pm.add_argument("acao", choices=["listar", "registrar"])
    pm.add_argument("nome", nargs="?"); pm.add_argument("valor", nargs="?")
    pm.add_argument("n", nargs="?", help="número de parcelas")
    pm.add_argument("--categoria"); pm.add_argument("--iof"); pm.add_argument("--data")
    pm.add_argument("--todos", action="store_true", help="ao listar, inclui os já concluídos")
    pm.add_argument("--investida", action="store_true",
                     help="deposita o valor total no porquinho na hora da compra; cada parcela sai de lá")
    pm.set_defaults(func=cmd_parcelamento)

    pc = sub.add_parser("parcela", help="compara parcelar vs pagar à vista")
    pc.add_argument("valor", help="valor à vista")
    pc.add_argument("opcao", nargs="*", help="ex: 10x110,00 12x95,00")
    pc.add_argument("--cdi", help="CDI anual em %% (padrão: busca no BCB)")
    pc.set_defaults(func=cmd_parcela)

    iv = sub.add_parser("investir", help="saldo investido, projeção de rendimento e resgates")
    iv.add_argument("acao", choices=["saldo", "resgatar"])
    iv.add_argument("valor", nargs="?", help="só para resgatar")
    iv.add_argument("nome", nargs="?", help="só para resgatar")
    iv.add_argument("--lancamento", help="id do lançamento que esse resgate pagou")
    iv.set_defaults(func=cmd_investir)

    i = sub.add_parser("indicadores", help="CDI, Selic e IPCA (BCB)")
    i.add_argument("--atualizar", action="store_true")
    i.add_argument("--json", action="store_true")
    i.set_defaults(func=cmd_indicadores)
