"""Interface de linha de comando — a espinha do sistema.

Todas as outras superfícies (waybar, rofi, painel) são clientes destes mesmos
comandos, então o comportamento é o mesmo em qualquer lugar.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from . import db, indicadores, juros, ods_export, ods_import
from .config import DIA_FECHAMENTO, DIA_VENCIMENTO, PORTA_PAINEL
from .money import fmt
from .money import parse as parse_money
from .parser import _slug, mapa_categorias, parse_linha

# Cores só quando a saída é um terminal — em pipe ou no rofi, texto limpo.
class C:
    def __init__(self, ativo: bool):
        self.R = "\033[0m" if ativo else ""
        self.B = "\033[1m" if ativo else ""
        self.D = "\033[2m" if ativo else ""
        self.G = "\033[32m" if ativo else ""
        self.Y = "\033[33m" if ativo else ""
        self.V = "\033[31m" if ativo else ""

    def estado(self, e: str) -> str:
        return {"good": self.G, "warn": self.Y, "crit": self.V}.get(e, "")


def _barra(pct: float, largura: int = 22) -> str:
    cheio = max(0, min(largura, round(pct / 100 * largura)))
    return "█" * cheio + "░" * (largura - cheio)


def _ciclo_alvo(con, rotulo: str | None):
    c = db.obter_ciclo(con, rotulo) if rotulo else db.ciclo_atual(con)
    if c is None:
        raise SystemExit(
            f"nenhum ciclo {'chamado ' + rotulo if rotulo else 'cadastrado'}. "
            "Rode `gastos importar planilha.ods` ou `gastos ciclo novo`."
        )
    return c


# ------------------------------------------------------------------ add

def cmd_add(args, con) -> int:
    cores = C(sys.stdout.isatty() and not args.json)
    cats = db.listar_categorias(con)
    mapa = mapa_categorias(cats)
    nomes = {c["id"]: c["nome"] for c in cats}

    l = parse_linha(
        " ".join(args.linha), mapa,
        sugerir=lambda n: db.sugerir_categoria(con, n),
    )

    if l.valor_cents is None:
        return _erro("faltou o valor. Ex: `gastos add ifood 40,69 lazer`", args)
    if not l.nome:
        return _erro("faltou o nome. Ex: `gastos add ifood 40,69 lazer`", args)
    if not l.categoria_id:
        return _erro(
            "não deu pra descobrir a categoria — informe uma de: "
            + ", ".join(nomes.values()), args)

    lanc_id = db.inserir_lancamento(
        con, l.data, l.nome, l.categoria_id, l.valor_cents, l.iof_cents
    )
    con.commit()

    c = db.ciclo_para_data(con, l.data)
    tot = db.totais_ciclo(con, c["id"])

    marca_json = " (categoria inferida)" if l.inferida else ""
    texto = (f"{l.nome} · {fmt(l.valor_cents)} · "
             f"{nomes[l.categoria_id]}{marca_json}")
    detalhe = (f"{c['rotulo']}: {fmt(tot['total_cents'])} de "
               f"{fmt(tot['recebimento_cents'])} ({tot['pct']:.0f}%)")

    if args.json:
        print(json.dumps({
            "ok": True, "id": lanc_id, "nome": l.nome,
            "valor_cents": l.valor_cents, "categoria": l.categoria_id,
            "data": l.data.isoformat(), "inferida": l.inferida,
            "ciclo": c["rotulo"], "total_ciclo_cents": tot["total_cents"],
            # Texto já formatado, para o script do rofi não ter que
            # reimplementar a formatação de moeda em pt-BR no shell.
            "texto": texto, "detalhe": detalhe,
        }, ensure_ascii=False))
        return 0

    marca = f" {cores.D}(categoria inferida){cores.R}" if l.inferida else ""
    print(f"{cores.G}✓{cores.R} {l.nome} · {fmt(l.valor_cents)} · "
          f"{nomes[l.categoria_id]}{marca} · {l.data.strftime('%d/%m')}")
    print(f"  {cores.D}{c['rotulo']}: {fmt(tot['total_cents'])} de "
          f"{fmt(tot['recebimento_cents'])} ({tot['pct']:.0f}%){cores.R}")
    return 0


def _erro(msg: str, args) -> int:
    if getattr(args, "json", False):
        print(json.dumps({"ok": False, "erro": msg}, ensure_ascii=False))
    else:
        print(f"erro: {msg}", file=sys.stderr)
    return 1


# --------------------------------------------------------------- resumo

def cmd_resumo(args, con) -> int:
    cores = C(sys.stdout.isatty() and not args.json)
    c = _ciclo_alvo(con, args.ciclo)
    resumo = db.resumo_categorias(con, c["id"])
    tot = db.totais_ciclo(con, c["id"])

    if args.json:
        print(json.dumps({"ciclo": dict(c), "totais": tot, "categorias": resumo},
                         ensure_ascii=False, default=str))
        return 0

    ini = date.fromisoformat(c["inicio"]); fim = date.fromisoformat(c["fim"])
    print(f"{cores.B}{c['rotulo']}{cores.R}  {cores.D}fatura {ini.strftime('%d/%m')}"
          f" → {fim.strftime('%d/%m')}{cores.R}")
    print()
    for r in resumo:
        cor = cores.estado(r["estado"])
        print(f"  {r['nome']:<14}{cor}{_barra(r['pct_do_orcamento'])}{cores.R} "
              f"{fmt(r['gasto_cents']):>12} {cores.D}/{fmt(r['orcado_cents']):>11}{cores.R} "
              f"{cor}{r['pct_do_orcamento']:>6.0f}%{cores.R}")
    print()
    cor = cores.estado(tot["estado"])
    print(f"  {cores.B}{'TOTAL':<14}{cores.R}{' ' * 22} {cor}{fmt(tot['total_cents']):>12}{cores.R} "
          f"{cores.D}/{fmt(tot['recebimento_cents']):>11}{cores.R} {cor}{tot['pct']:>6.0f}%{cores.R}")
    if tot["saldo_cents"] < 0:
        print(f"  {cores.V}estourou {fmt(-tot['saldo_cents'])}{cores.R}")
    else:
        print(f"  {cores.D}sobram {fmt(tot['saldo_cents'])} · "
              f"{c['rotulo']} fecha {fim.strftime('%d/%m')}{cores.R}")
    return 0


# --------------------------------------------------------------- waybar

def cmd_waybar(args, con) -> int:
    """JSON no formato que o módulo custom da waybar espera."""
    c = db.ciclo_atual(con)
    if c is None:
        print(json.dumps({"text": "󰄨 —", "tooltip": "nenhum ciclo cadastrado",
                          "class": "vazio"}, ensure_ascii=False))
        return 0

    tot = db.totais_ciclo(con, c["id"])
    resumo = db.resumo_categorias(con, c["id"])
    fim = date.fromisoformat(c["fim"])
    restam = (fim - date.today()).days

    # Uma categoria estourada é notícia mesmo com o total dentro do orçamento —
    # foi justamente isso que a planilha escondia.
    estouradas = [r for r in resumo if r["estado"] == "crit" and r["orcado_cents"] > 0]
    classe = tot["estado"]
    if estouradas and classe == "good":
        classe = "warn"

    linhas = [
        f"<b>{c['rotulo']}</b>  {date.fromisoformat(c['inicio']).strftime('%d/%m')}"
        f" → {fim.strftime('%d/%m')}",
        f"{fmt(tot['total_cents'])} de {fmt(tot['recebimento_cents'])}  ({tot['pct']:.0f}%)",
        "",
    ]
    for r in resumo:
        marca = {"good": "·", "warn": "!", "crit": "✕"}[r["estado"]]
        linhas.append(f"{marca} {r['nome']:<13} {fmt(r['gasto_cents']):>11}"
                      f" / {fmt(r['orcado_cents']):>10}  {r['pct_do_orcamento']:>5.0f}%")
    linhas.append("")
    linhas.append(f"{tot['n']} lançamentos · "
                  + (f"fecha em {restam}d" if restam > 0 else
                     "fecha hoje" if restam == 0 else "ciclo encerrado"))
    if estouradas:
        linhas.append("estourou: " + ", ".join(r["nome"] for r in estouradas))
    linhas.append("")
    linhas.append("clique: painel · direito: lançar · meio: atualizar")

    print(json.dumps({
        "text": f"󰄨 {fmt(tot['total_cents'], simbolo=False)}",
        "tooltip": "\n".join(linhas),
        "class": classe,
        "percentage": min(100, round(tot["pct"])),
    }, ensure_ascii=False))
    return 0


# --------------------------------------------------------- lançamentos

def cmd_lancamentos(args, con) -> int:
    cores = C(sys.stdout.isatty() and not args.json)
    c = _ciclo_alvo(con, args.ciclo)
    linhas = db.listar_lancamentos(con, c["id"], args.categoria)

    if args.json:
        print(json.dumps([dict(r) for r in linhas], ensure_ascii=False, default=str))
        return 0

    if not linhas:
        print("nenhum lançamento neste ciclo.")
        return 0
    for r in linhas:
        d = date.fromisoformat(r["data"]).strftime("%d/%m")
        iof = f" {cores.D}+{fmt(r['iof_cents'], simbolo=False)} IOF{cores.R}" if r["iof_cents"] else ""
        print(f"  {cores.D}{r['id']:>4}{cores.R}  {d}  {r['nome'][:30]:<30} "
              f"{cores.D}{r['categoria_nome']:<13}{cores.R}{fmt(r['valor_cents']):>12}{iof}")
    print(f"\n  {cores.D}{len(linhas)} lançamentos · use `gastos rm <id>` para remover{cores.R}")
    return 0


def cmd_rm(args, con) -> int:
    alvo = con.execute("SELECT * FROM lancamento WHERE id = ?", (args.id,)).fetchone()
    if alvo is None:
        return _erro(f"lançamento {args.id} não existe", args)
    db.remover_lancamento(con, args.id)
    con.commit()
    print(f"removido: {alvo['nome']} · {fmt(alvo['valor_cents'])} · {alvo['data']}")
    return 0


# ---------------------------------------------------------------- ciclo

def cmd_ciclo(args, con) -> int:
    cores = C(sys.stdout.isatty())
    if args.acao == "listar":
        for c in db.listar_ciclos(con):
            t = db.totais_ciclo(con, c["id"])
            cor = cores.estado(t["estado"])
            print(f"  {c['rotulo']:<8} {c['inicio']} → {c['fim']}  "
                  f"{cor}{fmt(t['total_cents']):>12}{cores.R} / {fmt(c['recebimento_cents']):>11}"
                  f"  {t['n']:>3} lanç.")
        return 0

    if args.acao == "novo":
        if not args.rotulo:
            return _erro("informe o rótulo. Ex: `gastos ciclo novo Set-26`", args)
        if db.obter_ciclo(con, args.rotulo):
            return _erro(f"ciclo {args.rotulo} já existe", args)
        rec = parse_money(args.recebimento) if args.recebimento else None
        if rec is None:
            ult = con.execute("SELECT recebimento_cents FROM ciclo ORDER BY fim DESC LIMIT 1").fetchone()
            rec = ult["recebimento_cents"] if ult else 0
        cid = db.criar_ciclo(con, args.rotulo, rec)
        c = db.obter_ciclo(con, args.rotulo)
        inicio = date.fromisoformat(c["inicio"])
        criados = db.lancar_assinaturas(con, cid, inicio)
        criados_parc = db.lancar_parcelamentos(con, cid, inicio)
        con.commit()
        print(f"ciclo {args.rotulo} criado: {c['inicio']} → {c['fim']}, "
              f"recebimento {fmt(rec)}")
        if criados:
            print(f"  {len(criados)} assinaturas lançadas automaticamente")
        if criados_parc:
            print(f"  {len(criados_parc)} parcelas lançadas automaticamente")
        return 0

    if args.acao == "recebimento":
        c = _ciclo_alvo(con, args.rotulo)
        if not args.recebimento:
            return _erro("informe o valor. Ex: `gastos ciclo recebimento 1500`", args)
        rec = parse_money(args.recebimento)
        con.execute("UPDATE ciclo SET recebimento_cents=? WHERE id=?", (rec, c["id"]))
        con.commit()
        print(f"{c['rotulo']}: recebimento agora é {fmt(rec)}")
        return 0
    return 1


# ---------------------------------------------------------- assinaturas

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

    if args.acao == "lancar":
        c = _ciclo_alvo(con, args.ciclo)
        criados = db.lancar_assinaturas(con, c["id"], date.fromisoformat(c["inicio"]))
        con.commit()
        if criados:
            print(f"{len(criados)} assinaturas lançadas em {c['rotulo']}")
        else:
            print(f"{c['rotulo']} já tem todas as assinaturas lançadas")
        return 0
    return 1


# --------------------------------------------------------- parcelamento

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
            print(f"  {p['nome']:<20}{fmt(p['valor_cents']):>11}  "
                  f"{cores.D}{cats.get(p['categoria_id'], p['categoria_id']):<13}"
                  f"parcela {p['parcelas_lancadas']} de {p['n_parcelas']} meses{cores.R}{estado}")
        print(f"\n  {cores.B}{'total/mês':<20}{fmt(tv):>11}{cores.R}")
        return 0

    if args.acao == "registrar":
        if not args.nome or not args.valor or not args.n:
            return _erro(
                "uso: `gastos parcelamento registrar <nome> <valor_parcela> <n_parcelas> "
                "[--categoria cat] [--iof valor] [--data dd/mm/aaaa]`", args)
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
            iof_cents=iof, data_compra=data_compra,
        )
        con.commit()
        nomes = {cc["id"]: cc["nome"] for cc in cats}
        n_lancadas, ciclos = resultado["parcelas_lancadas"], resultado["ciclos"]
        print(f"{cores.G}✓{cores.R} {args.nome} · {n_parcelas}x {fmt(parse_money(args.valor))} · "
              f"{nomes.get(cat_id, cat_id)}")
        if n_lancadas <= 1:
            print(f"  {cores.D}parcela 1 de {n_parcelas} meses lançada em {ciclos[0]}; "
                  f"as demais saem sozinhas a cada `gastos ciclo novo`{cores.R}")
        else:
            faixa = ciclos[0] if ciclos[0] == ciclos[-1] else f"{ciclos[0]} → {ciclos[-1]}"
            print(f"  {cores.Y}retroativo: parcelas 1 a {n_lancadas} de {n_parcelas} meses "
                  f"lançadas de uma vez ({faixa}){cores.R}")
            restantes = n_parcelas - n_lancadas
            if restantes == 1:
                print(f"  {cores.D}falta 1 parcela — sai sozinha a cada `gastos ciclo novo`{cores.R}")
            elif restantes > 1:
                print(f"  {cores.D}faltam {restantes} parcelas — saem sozinhas a cada `gastos ciclo novo`{cores.R}")
            else:
                print(f"  {cores.D}parcelamento concluído{cores.R}")
        return 0
    return 1


# -------------------------------------------------------------- parcela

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
            return _erro(f"opção inválida: {spec!r}. Use o formato 12x529,87", args)

    if not opcoes:
        return _erro("informe ao menos uma opção. Ex: `gastos parcela 5828,57 11x529,87`", args)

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


# ---------------------------------------------------- indicadores / IO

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


def cmd_importar(args, con) -> int:
    caminho = Path(args.arquivo)
    if not caminho.exists():
        return _erro(f"arquivo não encontrado: {caminho}", args)
    rel = ods_import.importar(con, caminho, substituir=args.substituir)
    con.commit()
    for c in rel["ciclos"]:
        if c["status"] == "importado":
            print(f"  {c['rotulo']}: {c['n']} lançamentos, {fmt(c['total_cents'])}"
                  f"  ({c['inicio']} → {c['fim']})")
        else:
            print(f"  {c['rotulo']}: {c['status']} (use --substituir para refazer)")
    if rel["assinaturas"]:
        print(f"  {rel['assinaturas']} assinaturas cadastradas")
    return 0


def cmd_exportar(args, con) -> int:
    destino = ods_export.exportar(con, Path(args.arquivo))
    print(f"exportado: {destino}  ({destino.stat().st_size:,} bytes)".replace(",", "."))
    return 0


def cmd_painel(args, con) -> int:
    from .server import servir
    servir(porta=args.porta, abrir=not args.sem_navegador)
    return 0


# ----------------------------------------------------------------- main

def construir_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="gastos", description="Gerenciador de gastos por ciclo de fatura")
    p.add_argument("--db", help="caminho alternativo do banco")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("add", help="lança um gasto a partir de uma linha livre")
    a.add_argument("linha", nargs="+", help='ex: ifood 40,69 lazer')
    a.add_argument("--json", action="store_true")
    a.set_defaults(func=cmd_add)

    r = sub.add_parser("resumo", help="orçamento do ciclo por categoria")
    r.add_argument("--ciclo"); r.add_argument("--json", action="store_true")
    r.set_defaults(func=cmd_resumo)

    w = sub.add_parser("waybar", help="JSON para o módulo da waybar")
    w.set_defaults(func=cmd_waybar)

    l = sub.add_parser("lancamentos", help="lista os lançamentos do ciclo")
    l.add_argument("--ciclo"); l.add_argument("--categoria")
    l.add_argument("--json", action="store_true")
    l.set_defaults(func=cmd_lancamentos)

    rm = sub.add_parser("rm", help="remove um lançamento pelo id")
    rm.add_argument("id", type=int); rm.set_defaults(func=cmd_rm)

    c = sub.add_parser("ciclo", help="cria e inspeciona ciclos")
    c.add_argument("acao", choices=["listar", "novo", "recebimento"])
    c.add_argument("rotulo", nargs="?"); c.add_argument("--recebimento")
    c.set_defaults(func=cmd_ciclo)

    s = sub.add_parser("assinaturas", help="assinaturas recorrentes")
    s.add_argument("acao", choices=["listar", "add", "lancar"])
    s.add_argument("nome", nargs="?"); s.add_argument("valor", nargs="?")
    s.add_argument("--iof"); s.add_argument("--ciclo")
    s.set_defaults(func=cmd_assinaturas)

    pm = sub.add_parser("parcelamento", help="registra uma compra parcelada e materializa as parcelas")
    pm.add_argument("acao", choices=["listar", "registrar"])
    pm.add_argument("nome", nargs="?"); pm.add_argument("valor", nargs="?")
    pm.add_argument("n", nargs="?", help="número de parcelas")
    pm.add_argument("--categoria"); pm.add_argument("--iof"); pm.add_argument("--data")
    pm.add_argument("--todos", action="store_true", help="ao listar, inclui os já concluídos")
    pm.set_defaults(func=cmd_parcelamento)

    pc = sub.add_parser("parcela", help="compara parcelar vs pagar à vista")
    pc.add_argument("valor", help="valor à vista")
    pc.add_argument("opcao", nargs="*", help="ex: 11x529,87 12x545,00")
    pc.add_argument("--cdi", help="CDI anual em %% (padrão: busca no BCB)")
    pc.set_defaults(func=cmd_parcela)

    i = sub.add_parser("indicadores", help="CDI, Selic e IPCA (BCB)")
    i.add_argument("--atualizar", action="store_true")
    i.add_argument("--json", action="store_true")
    i.set_defaults(func=cmd_indicadores)

    im = sub.add_parser("importar", help="importa uma planilha .ods")
    im.add_argument("arquivo"); im.add_argument("--substituir", action="store_true")
    im.set_defaults(func=cmd_importar)

    ex = sub.add_parser("exportar", help="exporta o banco para .ods")
    ex.add_argument("arquivo"); ex.set_defaults(func=cmd_exportar)

    pa = sub.add_parser("painel", help="abre o painel web")
    pa.add_argument("--porta", type=int, default=PORTA_PAINEL)
    pa.add_argument("--sem-navegador", action="store_true")
    pa.set_defaults(func=cmd_painel)

    return p


def main(argv: list[str] | None = None) -> int:
    args = construir_parser().parse_args(argv)
    caminho = Path(args.db) if args.db else None
    try:
        with db.sessao(caminho) as con:
            return args.func(args, con)
    except SystemExit as e:
        print(f"erro: {e}", file=sys.stderr)
        return 1
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
