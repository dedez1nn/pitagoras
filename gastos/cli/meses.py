"""Meses (criar, recebimento, apagar), orçamento e assinaturas."""

from __future__ import annotations

import json
import sys
from datetime import date

from .. import ciclo as ciclo_mod
from .. import acoes, db, orcamento, recorrencia, sincronizar
from ..money import parse as parse_money
from ..money import fmt
from ..parser import _slug, mapa_categorias, parse_linha
from .comum import C, _erro, _mes_alvo


def cmd_mes(args, con) -> int:
    cores = C(sys.stdout.isatty())
    if args.acao == "listar":
        for c in db.listar_meses(con):
            t = db.totais_mes(con, c["id"])
            cor = cores.estado(t["estado"])
            ci, cf = db.intervalo_conta(con, c)
            print(f"  {c['rotulo']:<8} conta {ci} → {cf}  cartão {c['inicio']} → {c['fim']}  "
                  f"{cor}{fmt(t['total_cents']):>12}{cores.R} / {fmt(c['recebimento_cents']):>11}"
                  f"  {t['n']:>3} lanç.")
        return 0

    if args.acao == "novo":
        try:
            r = acoes.novo_mes(con, args.rotulo, args.recebimento)
        except acoes.Recusado as e:
            return _erro(str(e), args)
        con.commit()
        c = r.mes
        print(f"mês {c['rotulo']} criado: {c['inicio']} → {c['fim']}, "
              f"recebimento {fmt(c['recebimento_cents'])}")
        if r.assinaturas:
            print(f"  {len(r.assinaturas)} assinaturas lançadas automaticamente")
        if r.parcelas:
            print(f"  {len(r.parcelas)} parcelas lançadas automaticamente")
        return 0

    if args.acao == "recebimento":
        c = _mes_alvo(con, args.rotulo)
        if not (args.recebimento or args.data or getattr(args, "automatico", False) or getattr(args, "incluir", None)):
            return _erro("informe o valor e/ou a data. Ex: `gastos mes recebimento Nov-26 "
                         "--recebimento 1000 --data 05/11`", args)
        if getattr(args, "incluir", None):
            ano, _ = ciclo_mod.parse_rotulo(c["rotulo"])
            lido = parse_linha(args.incluir, {}, hoje=date(ano, 1, 1))
            if not lido.data_explicita:
                return _erro(f"não entendi a data {args.incluir!r}. Ex: 27/11", args)
            quando = lido.data
            if quando.month == 12 and ciclo_mod.parse_rotulo(c["rotulo"])[1] == 1:
                quando = quando.replace(year=ano - 1)   # Jan-27 --incluir 28/12 é de 2026
            n = con.execute("UPDATE entrada_banco SET rotulo = ? WHERE data = ?",
                            (c["rotulo"], quando.isoformat())).rowcount
            if not n:
                return _erro(f"nenhuma entrada de renda em {quando:%d/%m/%Y}", args)
            sincronizar.atualizar_recebimentos(con)
            rec = con.execute("SELECT recebimento_cents FROM ciclo WHERE id = ?", (c["id"],)).fetchone()[0]
            con.commit()
            print(f"{c['rotulo']}: entrada(s) de {quando:%d/%m/%Y} contam neste mês; recebimento {fmt(rec)} "
                  "(os gastos ficam onde estão)")
            return 0
        if getattr(args, "automatico", False):
            con.execute("UPDATE ciclo SET recebimento_manual = 0 WHERE id = ?", (c["id"],))
            sincronizar.atualizar_recebimentos(con)
            rec = con.execute("SELECT recebimento_cents FROM ciclo WHERE id = ?", (c["id"],)).fetchone()[0]
            print(f"{c['rotulo']}: recebimento volta a vir das entradas do banco ({fmt(rec)})")
            return 0
        if args.recebimento:
            rec = parse_money(args.recebimento)
            con.execute("UPDATE ciclo SET recebimento_cents=?, recebimento_manual=1 WHERE id=?", (rec, c["id"]))
            print(f"{c['rotulo']}: recebimento agora é {fmt(rec)} (fixo: a sincronização não muda mais; "
                  "`--automatico` desfaz)")
        if args.data:
            ano, _ = ciclo_mod.parse_rotulo(c["rotulo"])
            lido = parse_linha(args.data, {}, hoje=date(ano, 1, 1))
            if not lido.data_explicita:
                return _erro(f"não entendi a data {args.data!r}. Ex: 05/11", args)
            quando = lido.data
            movidos = db.definir_recebimento_data(con, c["id"], quando)
            sincronizar.atualizar_recebimentos(con)   # as entradas mudam de mês junto
            print(f"{c['rotulo']}: o mês da conta começa em {quando:%d/%m/%Y}"
                  f" ({movidos} lançamento(s) da conta mudaram de mês)")
        con.commit()
        return 0

    if args.acao == "apagar":
        if not args.rotulo:
            return _erro("informe o rótulo. Ex: `gastos mes apagar Ago-26`", args)
        rotulo = ciclo_mod.normalizar_rotulo(args.rotulo) or args.rotulo
        c = db.obter_mes(con, rotulo)
        if c is None:
            return _erro(f"mês {rotulo} não existe", args)
        n = db.totais_mes(con, c["id"])["n"]
        try:
            db.remover_mes(con, c["id"])
        except ValueError as e:
            return _erro(str(e), args)
        con.commit()
        print(f"mês {rotulo} apagado ({n} lançamentos removidos)")
        return 0
    return 1


def cmd_assinaturas(args, con) -> int:
    cores = C(sys.stdout.isatty())
    if args.acao == "listar":
        subs = db.listar_assinaturas(con)
        if not subs:
            print("nenhuma assinatura cadastrada.")
            return 0
        tv = ti = 0
        for a in subs:
            tv += a["valor_cents"]; ti += a["iof_cents"]
            iof = f" {cores.D}+{fmt(a['iof_cents'], simbolo=False)} IOF{cores.R}" if a["iof_cents"] else ""
            print(f"  {a['nome']:<20}{fmt(a['valor_cents']):>11}{iof}")
        print(f"\n  {cores.B}{'total':<20}{fmt(tv + ti):>11}{cores.R} "
              f"{cores.D}({fmt(tv)} + {fmt(ti)} de IOF){cores.R}")
        return 0

    if args.acao == "add":
        if not args.nome or not args.valor:
            return _erro("uso: `gastos assinaturas add <nome> <valor> [--iof <valor>]`", args)
        iof = parse_money(args.iof) if args.iof else 0
        db.upsert_assinatura(con, args.nome, parse_money(args.valor), iof)
        con.commit()
        print(f"assinatura salva: {args.nome} · {fmt(parse_money(args.valor))}"
              + (f" + {fmt(iof)} IOF" if iof else ""))
        return 0

    if args.acao == "sugerir":
        cands = recorrencia.detectar(con)
        if getattr(args, "json", False):
            print(json.dumps([vars(c) for c in cands], ensure_ascii=False))
            return 0
        if not cands:
            print("nenhuma cobrança repetida no cartão que ainda não seja assinatura.")
            return 0
        nomes = {c["id"]: c["nome"] for c in db.listar_categorias(con)}
        print(f"{cores.B}Repetem todo mês no cartão e não são assinatura:{cores.R}")
        for i, c in enumerate(cands, 1):
            print(f"  {i}. {c.nome:<24}{fmt(c.valor_cents):>11}  {nomes.get(c.categoria_id, c.categoria_id):<12}"
                  f"{cores.D}{', '.join(c.meses)}{cores.R}")
        if not sys.stdin.isatty():
            return 0
        resp = input("\ncadastrar quais? (números separados por espaço, enter para nenhuma) ").split()
        escolhidas = []
        for r in resp:
            if not (r.isdigit() and 1 <= int(r) <= len(cands)):
                return _erro(f"não há sugestão número {r}", args)
            escolhidas.append(cands[int(r) - 1])
        for c in escolhidas:
            recorrencia.aceitar(con, c)
            print(f"assinatura salva: {c.nome} · {fmt(c.valor_cents)}")
        con.commit()
        return 0

    if args.acao == "lancar":
        c = _mes_alvo(con, args.mes)
        criados = db.lancar_assinaturas(con, c["id"], date.fromisoformat(c["inicio"]))
        con.commit()
        if criados:
            print(f"{len(criados)} assinaturas lançadas em {c['rotulo']}")
        else:
            print(f"{c['rotulo']} já tem todas as assinaturas lançadas")
        return 0
    return 1


def cmd_orcamento(args, con) -> int:
    """Orçado x real e a divisão sugerida; `definir` e `aplicar` mudam."""
    cores = C(sys.stdout.isatty() and not args.json)
    mes = _mes_alvo(con, args.mes)
    sug = orcamento.sugerir(con, mes)

    if args.acao == "definir":
        if not (args.categoria and args.pct):
            return _erro("informe a categoria e a porcentagem. Ex: `orcamento definir lazer 40`", args)
        cat = mapa_categorias(db.listar_categorias(con)).get(_slug(args.categoria))
        try:
            pct = float(args.pct.rstrip("%").replace(",", "."))
            meses = orcamento.definir(con, cat or args.categoria, pct, mes)
        except ValueError as e:
            return _erro(str(e), args)
        con.commit()
        total = orcamento.soma(con, mes)
        print(f"{cat or args.categoria}: {pct:g}% em {', '.join(meses)}")
        if round(total, 1) != 100:
            falta = 100 - total
            print(f"{cores.Y}a divisão de {mes['rotulo']} soma {total:g}%: "
                  f"{'sobram' if falta > 0 else 'passam'} {abs(falta):g} pontos{cores.R}")
        return 0

    if args.acao == "aplicar":
        try:
            meses = orcamento.aplicar(con, sug, mes)
        except ValueError as e:
            return _erro(str(e), args)
        con.commit()
        print(f"divisão sugerida aplicada em {', '.join(meses)}")
        return 0

    if args.json:
        print(json.dumps(sug, ensure_ascii=False))
        return 0
    if not sug["meses_base"]:
        print("ainda não há mês fechado e completo para comparar")
        return 0

    print(f"{cores.B}Orçamento de {sug['mes']}{cores.R} contra a média de "
          f"{', '.join(sug['meses_base'])} (fatia do recebimento)")
    print(f"  {cores.D}{'':<14}{'orçado':>8}{'real':>8}{'sugerido':>10}{cores.R}")
    for c in sug["categorias"]:
        dif = c["real_pct"] - c["orcado_pct"]
        cor = "" if c["id"] == orcamento.SOBRA else cores.V if dif > 5 else cores.G if dif < -5 else ""
        sugerido = f"{c['sugerido_pct']}%" if c["sugerido_pct"] is not None else "-"
        print(f"  {c['nome']:<14}{c['orcado_pct']:>7.0f}%{cor}{c['real_pct']:>7.0f}%{cores.R}{sugerido:>10}")
    if sug["cabe"]:
        print(f"\n  {cores.D}sugerido: cada categoria com o que se gasta nela, o resto para "
              f"Investimento. `orcamento aplicar` usa essa divisão de {sug['mes']} em diante.{cores.R}")
    else:
        print(f"\n  {cores.V}o gasto médio é {sug['gasto_pct']:.0f}% do recebimento: nenhuma divisão "
              f"fecha.{cores.R} Para caber, falta cortar {fmt(sug['cortar_cents'])} por mês.")
        print(f"  {cores.D}`orcamento definir <categoria> <pct>` muda uma categoria de cada vez.{cores.R}")
    return 0


def registrar(sub) -> None:
    c = sub.add_parser("mes", help="cria e inspeciona meses")
    c.add_argument("acao", choices=["listar", "novo", "recebimento", "apagar"])
    c.add_argument("rotulo", nargs="?"); c.add_argument("--recebimento")
    c.add_argument("--data", help="dia em que o recebimento caiu (início do mês da conta), ex: 05/11")
    c.add_argument("--incluir", help="com `recebimento`: a entrada de renda desta data (adiantamento) "
                                     "conta neste mês, sem mover os gastos. Ex: --incluir 27/11")
    c.add_argument("--automatico", action="store_true",
                   help="com `recebimento`: volta a calcular pelas entradas de renda do banco")
    c.set_defaults(func=cmd_mes)

    s = sub.add_parser("assinaturas", help="assinaturas recorrentes")
    s.add_argument("acao", choices=["listar", "add", "lancar", "sugerir"])
    s.add_argument("nome", nargs="?"); s.add_argument("valor", nargs="?")
    s.add_argument("--iof"); s.add_argument("--mes")
    s.add_argument("--json", action="store_true", help="com `sugerir`: só lista, em JSON")
    s.set_defaults(func=cmd_assinaturas)

    oc = sub.add_parser("orcamento", help="orçado x real dos últimos meses, sugestão e ajuste da divisão")
    oc.add_argument("acao", nargs="?", default="ver", choices=["ver", "definir", "aplicar"])
    oc.add_argument("categoria", nargs="?"); oc.add_argument("pct", nargs="?", help="ex: 40")
    oc.add_argument("--mes", help="a partir de qual mês (padrão: o atual)")
    oc.add_argument("--json", action="store_true")
    oc.set_defaults(func=cmd_orcamento)
