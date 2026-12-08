"""Interface de linha de comando — a espinha do sistema.

Todas as outras superfícies (waybar, rofi, painel) são clientes destes mesmos
comandos, então o comportamento é o mesmo em qualquer lugar.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

from . import ciclo as ciclo_mod
from . import csv_import, db, indicadores, juros, ods_export, ods_import, pluggy, reincidencia, relatorio, sincronizar
from .config import DIA_FECHAMENTO, DIA_VENCIMENTO, OCULTO_FLAG, PORTA_PAINEL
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


def _mes_alvo(con, rotulo: str | None):
    alvo = ciclo_mod.normalizar_rotulo(rotulo) or rotulo if rotulo else None
    c = db.obter_mes(con, alvo) if alvo else db.mes_atual(con)
    if c is None:
        raise SystemExit(
            f"nenhum mês {'chamado ' + rotulo if rotulo else 'cadastrado'}. "
            "Rode `gastos importar planilha.ods` ou `gastos mes novo`."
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
        return _erro("faltou o valor. Ex: `gastos add lanchonete 23,45 lazer`", args)
    if not l.nome:
        return _erro("faltou o nome. Ex: `gastos add lanchonete 23,45 lazer`", args)
    if not l.categoria_id:
        return _erro(
            "não deu pra descobrir a categoria — informe uma de: "
            + ", ".join(nomes.values()), args)

    lanc_id = db.inserir_lancamento(
        con, l.data, l.nome, l.categoria_id, l.valor_cents, l.iof_cents, meio=l.meio
    )
    con.commit()

    c = db.mes_do_lancamento(con, lanc_id)
    tot = db.totais_mes(con, c["id"])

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
            "mes": c["rotulo"], "total_mes_cents": tot["total_cents"],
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
    c = _mes_alvo(con, args.mes)
    resumo = db.resumo_categorias(con, c["id"])
    tot = db.totais_mes(con, c["id"])

    if args.json:
        print(json.dumps({"mes": dict(c), "totais": tot, "categorias": resumo},
                         ensure_ascii=False, default=str))
        return 0

    ini = date.fromisoformat(c["inicio"]); fim = date.fromisoformat(c["fim"])
    cini, cfim = db.intervalo_conta(con, c)
    print(f"{cores.B}{c['rotulo']}{cores.R}  {cores.D}conta {cini.strftime('%d/%m')}"
          f" → {cfim.strftime('%d/%m')}  ·  cartão (fatura) {ini.strftime('%d/%m')}"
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

def _formatar_waybar(st: dict) -> dict:
    """Traduz o `_status()` genérico pro contrato JSON do módulo custom da waybar.

    DEPRECADO — existe só para `cmd_waybar` continuar respondendo enquanto a
    cópia instalada em ~/.config/waybar/gastos-waybar.sh não é atualizada
    para chamar `gastos status --json` e fazer esta mesma tradução ela
    mesma (ver scripts/gastos-waybar.sh). Remover junto com `cmd_waybar`
    depois que a integração for reinstalada.
    """
    if st.get("oculto"):
        # Some tudo que possa vazar um valor: o próprio texto e o tooltip
        # inteiro. A classe "oculto" é quem aplica o borrão cinza no CSS —
        # sobrepõe o estado (good/warn/crit) de propósito, senão a cor do
        # estado ainda entregaria "deu ruim" mesmo com o número escondido.
        return {"text": "󰄨 ••••", "tooltip": "saldo oculto · clique no olho para mostrar",
                "class": "oculto"}

    if st["estado"] == "vazio":
        return {"text": "󰄨 —", "tooltip": "nenhum mês cadastrado", "class": "vazio"}

    ini = date.fromisoformat(st["inicio"]); fim = date.fromisoformat(st["fim"])
    linhas = [
        f"<b>{st['rotulo']}</b>  {ini.strftime('%d/%m')} → {fim.strftime('%d/%m')}",
        f"{fmt(st['total_cents'])} de {fmt(st['recebimento_cents'])}  ({st['pct']:.0f}%)",
        "",
    ]
    for r in st["categorias"]:
        marca = {"good": "·", "warn": "!", "crit": "✕"}[r["estado"]]
        linhas.append(f"{marca} {r['nome']:<13} {fmt(r['gasto_cents']):>11}"
                      f" / {fmt(r['orcado_cents']):>10}  {r['pct_do_orcamento']:>5.0f}%")
    linhas.append("")
    restam = st["restam_dias"]
    linhas.append(f"{st['n']} lançamentos · "
                  + (f"fecha em {restam}d" if restam > 0 else
                     "fecha hoje" if restam == 0 else "mês encerrado"))
    if st["estouradas"]:
        linhas.append("estourou: " + ", ".join(st["estouradas"]))
    linhas.append("")
    linhas.append("clique: painel · direito: lançar · meio: atualizar")

    return {
        "text": f"󰄨 {fmt(st['total_cents'], simbolo=False)}",
        "tooltip": "\n".join(linhas),
        "class": st["estado"],
        "percentage": min(100, round(st["pct"])),
    }


def cmd_waybar(args, con) -> int:
    """DEPRECADO — use `gastos status --json`.

    Fica só até a cópia instalada em ~/.config/waybar/gastos-waybar.sh ser
    atualizada para consumir `status` ela mesma; depois disso, remove junto
    com `_formatar_waybar`.
    """
    print(json.dumps(_formatar_waybar(_status(con)), ensure_ascii=False))
    return 0


def cmd_oculto(args, con) -> int:
    """Alterna ou consulta o flag de saldo oculto — botão da waybar.

    Não mexe com o banco: é estado de UI da barra, guardado num arquivo em
    DATA_DIR (respeita XDG_DATA_HOME, ao contrário de um caminho fixo em
    ~/.local/share/gastos hardcoded no script bash). Saída em texto puro,
    não JSON — quem consome isso é o módulo `image` da waybar, que só quer
    a linha de tooltip (o ícone em si é um arquivo fixo).
    """
    if args.toggle:
        if OCULTO_FLAG.exists():
            OCULTO_FLAG.unlink()
        else:
            OCULTO_FLAG.parent.mkdir(parents=True, exist_ok=True)
            OCULTO_FLAG.touch()
        return 0

    print("mostrar saldo" if OCULTO_FLAG.exists() else "ocultar saldo")
    return 0


def _status(con) -> dict:
    """Estado do mês atual num formato neutro — nem waybar, nem terminal.

    Base comum para qualquer integração ambiente (barra de status, bandeja,
    applet): números e um `estado` semântico (good/warn/crit/vazio/oculto),
    sem glifo de fonte, sem markup e sem nenhuma classe CSS embutida — isso é
    trabalho do adaptador de cada ambiente, não do núcleo. Ver `cmd_waybar`,
    que hoje ainda mistura as duas coisas (a mover para fora do núcleo).
    """
    if OCULTO_FLAG.exists():
        return {"oculto": True, "estado": "oculto"}

    c = db.mes_atual(con)
    if c is None:
        return {"oculto": False, "estado": "vazio"}

    tot = db.totais_mes(con, c["id"])
    resumo = db.resumo_categorias(con, c["id"])
    fim = date.fromisoformat(c["fim"])
    restam = (fim - date.today()).days

    # Uma categoria estourada é notícia mesmo com o total dentro do
    # orçamento — foi justamente isso que a planilha escondia.
    estouradas = [r for r in resumo if r["estado"] == "crit" and r["orcado_cents"] > 0]
    estado = tot["estado"]
    if estouradas and estado == "good":
        estado = "warn"

    return {
        "oculto": False,
        "rotulo": c["rotulo"],
        "inicio": c["inicio"],
        "fim": c["fim"],
        "restam_dias": restam,
        "total_cents": tot["total_cents"],
        "recebimento_cents": tot["recebimento_cents"],
        "pct": tot["pct"],
        "n": tot["n"],
        "estado": estado,
        "categorias": [
            {
                "id": r["id"], "nome": r["nome"], "estado": r["estado"],
                "gasto_cents": r["gasto_cents"], "orcado_cents": r["orcado_cents"],
                "pct_do_orcamento": r["pct_do_orcamento"],
            }
            for r in resumo
        ],
        "estouradas": [r["nome"] for r in estouradas],
    }


def cmd_status(args, con) -> int:
    """Estado do mês atual, pronto para qualquer integração ambiente consumir.

    É o `gastos waybar` sem a parte específica de waybar: mesmo dado, sem
    glifo de fonte, sem markup Pango e sem `class` de CSS. Uma integração
    (script de barra, applet, bandeja) roda isto com `--json` e decide por
    conta própria como desenhar — o núcleo não precisa saber que ela existe.
    """
    st = _status(con)

    if args.json:
        print(json.dumps(st, ensure_ascii=False))
        return 0

    if st.get("oculto"):
        print("saldo oculto")
        return 0
    if st["estado"] == "vazio":
        print("nenhum mês cadastrado")
        return 0

    cores = C(sys.stdout.isatty())
    cor = cores.estado(st["estado"])
    print(f"{cores.B}{st['rotulo']}{cores.R}  {cor}{fmt(st['total_cents'])}{cores.R} "
          f"de {fmt(st['recebimento_cents'])}  ({st['pct']:.0f}%)")
    if st["estouradas"]:
        print(f"{cores.V}estourou: {', '.join(st['estouradas'])}{cores.R}")
    restam = st["restam_dias"]
    print(cores.D + (f"fecha em {restam}d" if restam > 0 else
                      "fecha hoje" if restam == 0 else "mês encerrado") + cores.R)
    return 0


# --------------------------------------------------------- lançamentos

def cmd_lancamentos(args, con) -> int:
    cores = C(sys.stdout.isatty() and not args.json)
    c = _mes_alvo(con, args.mes)
    linhas = db.listar_lancamentos(con, c["id"], args.categoria)

    if args.json:
        print(json.dumps([dict(r) for r in linhas], ensure_ascii=False, default=str))
        return 0

    if not linhas:
        print("nenhum lançamento neste mês.")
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


# ----------------------------------------------------------------- mês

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
        if not args.rotulo:
            return _erro("informe o rótulo. Ex: `gastos mes novo Set-26` (ou `setembro`)", args)
        rotulo = ciclo_mod.normalizar_rotulo(args.rotulo)
        if rotulo is None:
            return _erro(
                f"não reconheci o mês {args.rotulo!r} — use o nome do mês "
                "(abreviado ou por extenso), com ano opcional. Ex: `Set-26`, "
                "`setembro`, `setembro-2026`", args)
        if db.obter_mes(con, rotulo):
            return _erro(f"mês {rotulo} já existe", args)
        rec = parse_money(args.recebimento) if args.recebimento else None
        if rec is None:
            ult = con.execute("SELECT recebimento_cents FROM ciclo ORDER BY fim DESC LIMIT 1").fetchone()
            rec = ult["recebimento_cents"] if ult else 0
        mid = db.criar_mes(con, rotulo, rec)
        if args.recebimento:   # digitado: a sincronização não recalcula
            con.execute("UPDATE ciclo SET recebimento_manual = 1 WHERE id = ?", (mid,))
        c = db.obter_mes(con, rotulo)
        inicio = date.fromisoformat(c["inicio"])
        criados = db.lancar_assinaturas(con, mid, inicio)
        criados_parc = db.lancar_parcelamentos(con, mid, inicio)
        con.commit()
        print(f"mês {rotulo} criado: {c['inicio']} → {c['fim']}, "
              f"recebimento {fmt(rec)}")
        if criados:
            print(f"  {len(criados)} assinaturas lançadas automaticamente")
        if criados_parc:
            print(f"  {len(criados_parc)} parcelas lançadas automaticamente")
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
        c = _mes_alvo(con, args.mes)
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


# ------------------------------------------------------------- investir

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

    if caminho.suffix.lower() in (".csv", ".pdf"):
        return _importar_csv(args, con, caminho)

    rel = ods_import.importar(con, caminho, substituir=args.substituir)
    con.commit()
    for c in rel["meses"]:
        if c["status"] == "importado":
            print(f"  {c['rotulo']}: {c['n']} lançamentos, {fmt(c['total_cents'])}"
                  f"  ({c['inicio']} → {c['fim']})")
        else:
            print(f"  {c['rotulo']}: {c['status']} (use --substituir para refazer)")
    if rel["assinaturas"]:
        print(f"  {rel['assinaturas']} assinaturas cadastradas")
    return 0


def _confirmar_reincidencias(con, novos: list[dict]) -> tuple[dict, set]:
    """Pergunta, uma vez por nome, se o que já apareceu antes entra na mesma
    categoria. Devolve ({chave: categoria}, {chaves a não lançar})."""
    nomes = {c["id"]: c["nome"] for c in db.listar_categorias(con)}
    aceitas = {reincidencia.chave(t): i for i, n in nomes.items() for t in (i, n)}
    grupos: dict[str, list[dict]] = {}
    for item in novos:
        if item.get("reincidencia"):
            grupos.setdefault(reincidencia.chave(item["nome"]), []).append(item)

    categorias: dict[str, str] = {}
    ignorar: set[str] = set()
    for itens in grupos.values():
        r = itens[0]["reincidencia"]
        outras = f", de {r['total']} lançamentos" if r["total"] > r["vezes"] else ""
        print(f"\n  \"{r['nome']}\" encontrado ({r['vezes']}x em {nomes[r['categoria']]}{outras}).")
        for i in itens:
            print(f"    {date.fromisoformat(i['data']):%d/%m}  {fmt(i['valor_cents']):>12}  {i['nome']}")
        resposta = None
        while resposta not in ("", "s", "sim", "n", "nao", "não"):
            resposta = input("  Deseja adicionar na mesma categoria? [S/n] ").strip().lower()
        cat = r["categoria"]
        if resposta.startswith("n"):
            cat = None
            while cat is None:
                texto = input(f"  Qual categoria? ({', '.join(nomes)}; vazio = não lançar) ").strip()
                if not texto:
                    break
                cat = aceitas.get(reincidencia.chave(texto))
        for i in itens:
            if cat:
                categorias[i["chave"]] = cat
            else:
                ignorar.add(i["chave"])
    return categorias, ignorar


def _importar_csv(args, con, caminho: Path) -> int:
    try:
        categorias, ignorar = None, None
        if sys.stdin.isatty() and not (args.simular or args.json or args.sem_perguntar):
            # primeiro lê sem gravar, para não segurar o banco durante as perguntas
            previa = csv_import.importar(con, caminho)
            con.rollback()
            categorias, ignorar = _confirmar_reincidencias(con, previa.novos)
        rel = csv_import.importar(con, caminho, categorias=categorias, ignorar=ignorar)
    except csv_import.FormatoDesconhecido as e:
        return _erro(str(e), args)
    except (KeyboardInterrupt, EOFError):
        con.rollback()
        return _erro("importação cancelada, nada foi gravado", args)
    if args.simular:
        con.rollback()
    else:
        con.commit()

    if args.json:
        print(json.dumps(vars(rel), ensure_ascii=False))
        return 0

    if args.simular:
        cores = C(sys.stdout.isatty())
        print(f"  {cores.B}simulação: nada foi gravado{cores.R}")
    _imprimir_relatorio(rel)
    return 0


def _imprimir_relatorio(rel: csv_import.RelatorioImportacao) -> None:
    cores = C(sys.stdout.isatty())
    quando = lambda iso: date.fromisoformat(iso).strftime("%d/%m")
    print(f"  extrato {rel.formato}: {rel.lidos} movimentos lidos")

    if rel.formato.endswith("cartao"):
        subs = rel.assinaturas
        print(f"\n  {cores.B}assinaturas{cores.R} ({len(subs)} cobranças batem com as cadastradas)")
        rotulo = {"conferida": "já lançada", "difere": "difere do banco, não alterada", "criada": "criada"}
        for i in subs:
            iof = f" + IOF {fmt(i['iof_cents'], simbolo=False)}" if i["iof_cents"] else ""
            linha = f"    {i['nome']:<16}{quando(i['data'])}  {fmt(i['valor_cents']):>11}{iof}  {cores.D}{rotulo[i['acao']]}{cores.R}"
            print(linha)
            if i["acao"] == "difere":
                a = i["no_banco"]
                print(f"    {cores.D}{'':<16}no banco: {quando(a['data'])}  {fmt(a['valor_cents'])} + IOF {fmt(a['iof_cents'], simbolo=False)}{cores.R}")
        for f in rel.assinaturas_sem_cobranca:
            print(f"    {cores.Y}{f['nome']:<16}sem cobrança em {f['mes']} (continua com o valor cadastrado){cores.R}")
        if rel.parcelas:
            print(f"\n  {cores.B}parcelas{cores.R} ({len(rel.parcelas)}, não importadas: não são gasto novo)")
            for p in rel.parcelas:
                print(f"    {quando(p['data'])}  {fmt(p['valor_cents']):>11}  {p['nome']} {p['parcela']}")
        print(f"\n  {cores.B}gastos{cores.R}")
    print(f"  {rel.inseridos} gastos lançados")
    for i in rel.novos:
        r = i.get("reincidencia")
        if r:   # categoria veio do histórico sem pergunta: mostra para conferir
            print(f"    {quando(i['data'])}  {fmt(i['valor_cents']):>11}  {i['nome']}  "
                  f"{cores.D}{i['categoria']} (como \"{r['nome']}\"){cores.R}")
    if rel.ignorados_usuario:
        print(f"  {rel.ignorados_usuario} não lançados a seu pedido")
    if rel.duplicados:
        print(f"  {rel.duplicados} já lançados antes, pulados")
    if rel.iofs_anexados:
        print(f"  {rel.iofs_anexados} IOF anexados às compras do mesmo dia")
    if rel.ignorados_entrada:
        print(f"  {rel.ignorados_entrada} entradas ignoradas (não são gasto)")
    if rel.ignorados_fatura:
        print(f"  {rel.ignorados_fatura} pagamentos de fatura ignorados")
    for p in rel.pagamentos_fatura:
        print(f"  {quando(p['data'])}  {fmt(p['valor_cents'])} para {p['nome']}: tratado como pagamento da "
              f"fatura de {quando(p['vencimento'])} ({fmt(p['total_cents'])}), não lançado")
    if rel.fatura:
        print(f"  fatura com vencimento em {quando(rel.fatura['vencimento'])}: {fmt(rel.fatura['total_cents'])}")
    if rel.sem_categoria:
        print(f"  {len(rel.sem_categoria)} sem categoria conhecida — lance à mão:")
        for m in rel.sem_categoria:
            d = date.fromisoformat(m["data"]).strftime("%d/%m")
            print(f"    {d}  {fmt(m['valor_cents']):>12}  {m['nome']}")


def _perguntar_sem_categoria(con, itens: list[dict]) -> tuple[dict, set]:
    """Para gasto que nem o histórico conhece: pergunta a categoria uma vez por
    nome. Vazio = decidir depois: fica pendente e volta na próxima
    sincronização (ver sincronizar.registrar)."""
    nomes = {c["id"]: c["nome"] for c in db.listar_categorias(con)}
    aceitas = {reincidencia.chave(t): i for i, n in nomes.items() for t in (i, n)}
    grupos: dict[str, list[dict]] = {}
    for item in itens:
        grupos.setdefault(reincidencia.chave(item["nome"]) or item["nome"], []).append(item)
    categorias: dict[str, str] = {}
    ignorar: set[str] = set()
    if grupos:
        print(f"\n  {len(itens)} gastos sem categoria conhecida ({', '.join(nomes)}; vazio = deixar para depois)")
    for itens_nome in grupos.values():
        print()
        for i in itens_nome:
            print(f"    {date.fromisoformat(i['data']):%d/%m}  {fmt(i['valor_cents']):>12}  {i['nome']}")
        cat = None
        while cat is None:
            texto = input("  Categoria? ").strip()
            if not texto:
                break
            cat = aceitas.get(reincidencia.chave(texto))
        for i in itens_nome:
            if cat:
                categorias[i["chave"]] = cat
    return categorias, ignorar


def cmd_sincronizar(args, con) -> int:
    """Traz os gastos do Meu Pluggy para o Pitágoras (ver sincronizar.py)."""
    if args.substituir:
        return _substituir_pela_pluggy(args, con)
    if args.automatico:
        # para o timer: sem perguntas, e só depois da primeira sincronização
        # feita à mão, que é onde as categorias dos nomes novos são decididas
        if not con.execute("SELECT 1 FROM config WHERE chave = 'pluggy_ultima'").fetchone():
            print("primeira sincronização ainda não feita: rode `pitagoras sincronizar` no terminal")
            return 0
        args.sem_perguntar = True
    ate = date.today()
    try:
        if args.desde:
            desde = date.fromisoformat(args.desde)
        elif args.dias:
            desde = ate - timedelta(days=args.dias)
        else:
            desde = sincronizar.janela_padrao(con, ate)
    except ValueError:
        return _erro(f"data inválida: {args.desde} (use AAAA-MM-DD)", args)
    try:
        leitura = pluggy.ler(pluggy.Cliente(*pluggy.credenciais()), pluggy.itens_configurados(), desde, ate)
    except pluggy.PluggyErro as e:
        return _erro(str(e), args)

    try:
        categorias, ignorar = None, None
        if sys.stdin.isatty() and not (args.simular or args.json or args.sem_perguntar):
            # prévia sem gravar, perguntas, e só então grava de verdade
            previa = sincronizar.gravar(con, sincronizar.preparar(con, leitura, desde, ate))
            con.rollback()
            novos = [i for r in previa.relatorios() for i in r.novos]
            sem = [i for r in previa.relatorios() for i in r.sem_categoria]
            categorias, ignorar = _confirmar_reincidencias(con, novos)
            mais_cat, mais_ign = _perguntar_sem_categoria(con, sem)
            categorias.update(mais_cat)
            ignorar |= mais_ign
        res = sincronizar.gravar(con, sincronizar.preparar(con, leitura, desde, ate), categorias, ignorar)
        if not args.simular:
            sincronizar.registrar(con, ate, res)
    except (KeyboardInterrupt, EOFError):
        con.rollback()
        return _erro("sincronização cancelada, nada foi gravado", args)
    if args.simular:
        con.rollback()
    else:
        con.commit()

    plano = res.plano
    if args.automatico and not args.simular:
        _avisar_sincronizacao(res, leitura.avisos)
    if args.json:
        print(json.dumps({"desde": plano.desde, "ate": plano.ate, "avisos": leitura.avisos,
                          "reconhecidos": plano.reconhecidos, "descartados": plano.descartados,
                          "conta": vars(res.conta) if res.conta else None,
                          "cartao": vars(res.cartao) if res.cartao else None}, ensure_ascii=False))
        return 0

    cores = C(sys.stdout.isatty())
    if args.simular:
        print(f"  {cores.B}simulação: nada foi gravado{cores.R}")
    print(f"  {cores.B}Meu Pluggy{cores.R}  {desde:%d/%m/%Y} a {ate:%d/%m/%Y}")
    for a in leitura.avisos:
        print(f"  {cores.Y}{a}{cores.R}")
    print(f"  {plano.reconhecidos} saídas já estavam lançadas (marcadas com o banco)")
    for motivo, itens in plano.descartados.items():
        total = sum(i["valor_cents"] for i in itens)
        print(f"  {cores.D}{len(itens)} fora: {motivo} ({fmt(total)}){cores.R}")
        if args.detalhes:
            for i in itens:
                print(f"    {cores.D}{date.fromisoformat(i['data']):%d/%m/%y}  {fmt(i['valor_cents']):>12}"
                      f"  {i['banco']}  {i['descricao']}{cores.R}")
    for rel in res.relatorios():
        print()
        _imprimir_relatorio(rel)
    return 0


def _backup(con, rotulo: str) -> Path:
    """Cópia consistente do banco (API de backup do SQLite) em DATA_DIR/backups."""
    import sqlite3
    from datetime import datetime

    from .config import DATA_DIR
    pasta = DATA_DIR / "backups"
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / f"gastos-{rotulo}-{datetime.now():%Y%m%d-%H%M%S}.db"
    con.commit()
    copia = sqlite3.connect(destino)
    try:
        con.backup(copia)
    finally:
        copia.close()
    return destino


def _substituir_pela_pluggy(args, con) -> int:
    """Troca todos os lançamentos pelos da Pluggy (ver sincronizar.substituir)."""
    ate = date.today()
    try:
        desde = (date.fromisoformat(args.desde) if args.desde
                 else ate - timedelta(days=args.dias) if args.dias else date(ate.year - 1, ate.month, 1))
    except ValueError:
        return _erro(f"data inválida: {args.desde} (use AAAA-MM-DD)", args)
    try:
        leitura = pluggy.ler(pluggy.Cliente(*pluggy.credenciais()), pluggy.itens_configurados(), desde, ate)
    except pluggy.PluggyErro as e:
        return _erro(str(e), args)

    antes = con.execute("SELECT COUNT(*) FROM lancamento").fetchone()[0]
    if not args.simular and not args.confirmar:
        if not sys.stdin.isatty():
            return _erro("substituir apaga os lançamentos: confirme com --confirmar", args)
        print(f"  Isto apaga os {antes} lançamentos e recria a partir da Pluggy ({desde:%d/%m/%Y} a hoje).")
        print("  Um backup do banco é feito antes.")
        if input("  Digite SUBSTITUIR para continuar: ").strip() != "SUBSTITUIR":
            return _erro("cancelado, nada foi alterado", args)
    backup = None if args.simular else _backup(con, "antes-substituir")

    sub = sincronizar.substituir(con, leitura, desde, ate)
    if args.simular:
        con.rollback()
    else:
        con.commit()

    cores = C(sys.stdout.isatty())
    res = sub.resultado
    if args.simular:
        print(f"  {cores.B}simulação: nada foi gravado{cores.R}")
    else:
        print(f"  backup: {backup}")
    print(f"  {cores.B}Pitágoras recriado pela Pluggy{cores.R}  {desde:%d/%m/%Y} a {ate:%d/%m/%Y}")
    for a in leitura.avisos:
        print(f"  {cores.Y}{a}{cores.R}")
    novos = sum(r.inseridos for r in res.relatorios()) + sum(
        1 for r in res.relatorios() for a in r.assinaturas if a["acao"] == "criada")
    print(f"  {sub.removidos} lançamentos antigos removidos · {novos} lançados a partir da Pluggy")
    if sub.parcelamentos_desativados:
        print(f"  {sub.parcelamentos_desativados} parcelamentos cadastrados desativados "
              "(as parcelas agora vêm da fatura)")
    if sub.previsoes_removidas:
        print(f"  {sub.previsoes_removidas} previsões de assinatura sem cobrança em meses passados removidas")
    print("  categorias: " + " · ".join(f"{n} por {regra}" for regra, n in sub.categorias.items()))
    for motivo, itens in res.plano.descartados.items():
        print(f"  {cores.D}{len(itens)} fora: {motivo} ({fmt(sum(i['valor_cents'] for i in itens))}){cores.R}")
    linhas = con.execute(
        """SELECT c.rotulo, COALESCE(l.banco, '(sem banco)') AS banco, COUNT(*) AS n,
                  SUM(l.valor_cents + l.iof_cents) AS total
           FROM lancamento l JOIN ciclo c ON c.id = l.ciclo_id
           GROUP BY c.id, 2 ORDER BY c.inicio, 2""").fetchall() if not args.simular else []
    if linhas:
        print(f"\n  {'mês':<8}{'banco':<16}{'n':>4}{'total':>14}")
        for r in linhas:
            print(f"  {r['rotulo']:<8}{r['banco']:<16}{r['n']:>4}{fmt(r['total']):>14}")
    return 0


def _avisar_sincronizacao(res, avisos: list[str]) -> None:
    """Notificação do desktop quando a sincronização automática trouxe algo
    ou deixou algo para decidir. Sem notify-send, só a saída (vai para o log)."""
    import shutil
    import subprocess
    novos = sum(r.inseridos for r in res.relatorios())
    pendentes = sum(len(r.sem_categoria) for r in res.relatorios())
    partes = []
    if novos:
        partes.append(f"{novos} gasto{'s' if novos > 1 else ''} lançado{'s' if novos > 1 else ''}")
    if pendentes:
        partes.append(f"{pendentes} sem categoria: abra o painel e clique em 🏦 bancos")
    partes += avisos
    if not partes or not shutil.which("notify-send"):
        return
    subprocess.run(["notify-send", "-a", "Pitágoras", "Pitágoras · bancos", "\n".join(partes)],
                   check=False, timeout=10)


def cmd_relatorio(args, con) -> int:
    """Evolução dos gastos: últimos meses fechados contra os anteriores."""
    rel = relatorio.gerar(con, janela=args.meses)
    if args.json:
        print(json.dumps(rel, ensure_ascii=False))
        return 0
    k = C(sys.stdout.isatty())
    cor = {"bom": k.G, "ruim": k.V, "neutro": k.D}
    if not rel["anterior"]:
        print("  pouco histórico: são precisos ao menos 2 meses fechados para comparar")
        return 0
    print(f"  {k.B}Evolução{k.R}  {', '.join(rel['recente'])}  contra  {', '.join(rel['anterior'])}")
    print(f"  {k.D}média por mês · melhor mês {rel['melhor_mes']} · pior {rel['pior_mes']}{k.R}\n")
    seta = {"melhorou": k.G + "▲ melhorou", "piorou": k.V + "▼ piorou", "estavel": k.D + "= estável",
            "novo": k.Y + "+ novo", "mais": k.D + "↑ mais", "menos": k.D + "↓ menos"}
    for i in rel["indicadores"]:
        v = (lambda x: f"{x:.0f}%") if i["formato"] == "pct" else fmt
        print(f"  {i['nome']:<24}{v(i['anterior']):>13} → {v(i['recente']):>13}   {seta[i['direcao']]}{k.R}")
    print(f"\n  {k.B}Destaques{k.R}")
    for d in rel["destaques"]:
        print(f"  {cor[d['tipo']]}{'+' if d['tipo'] == 'bom' else '-' if d['tipo'] == 'ruim' else '·'} {d['texto']}{k.R}")
    print(f"\n  {k.B}Por tipo de gasto{k.R}")
    for g in rel["grupos"]:
        print(f"  {g['grupo']:<22}{fmt(g['anterior_cents']):>13} → {fmt(g['recente_cents']):>13}   "
              f"{seta[g['direcao']]}{k.R}")
    lug = rel["lugares"]
    for titulo, chave, campo in (("Gasto novo", "novos", "recente_cents"), ("Parou de gastar", "sumiram", "anterior_cents")):
        if lug.get(chave):
            print(f"\n  {k.B}{titulo}{k.R} (por mês)")
            for x in lug[chave]:
                print(f"  {x['nome'][:34]:<36}{fmt(x[campo]):>12}")
    return 0


def cmd_bancos(args, con) -> int:
    """Gastos do mês separados por banco e meio."""
    c = _mes_alvo(con, args.mes)
    linhas = con.execute(
        """SELECT COALESCE(banco, '(sem banco)') AS banco, meio, COUNT(*) AS n,
                  SUM(valor_cents + iof_cents) AS total
           FROM lancamento WHERE ciclo_id = ? GROUP BY 1, 2 ORDER BY banco IS NULL, 1, 2""",
        (c["id"],)).fetchall()
    if args.json:
        print(json.dumps({"mes": c["rotulo"], "bancos": [dict(r) for r in linhas]}, ensure_ascii=False))
        return 0
    cores = C(sys.stdout.isatty())
    print(f"{cores.B}{c['rotulo']}{cores.R}  {cores.D}gastos por banco{cores.R}\n")
    for r in linhas:
        print(f"  {r['banco']:<16} {r['meio']:<7} {r['n']:>4}  {fmt(r['total']):>13}")
    print(f"\n  {'TOTAL':<16} {'':<7} {sum(r['n'] for r in linhas):>4}  {fmt(sum(r['total'] for r in linhas)):>13}")
    if any(r["banco"] == "(sem banco)" for r in linhas):
        print(f"  {cores.D}sem banco: lançado à mão, assinatura do ciclo ou ainda não reconhecido "
              f"pela sincronização{cores.R}")
    return 0


def cmd_pluggy(args, con) -> int:
    """Mostra conta e cartão do Meu Pluggy. Só leitura: o `con` só é lido, e
    só com --comparar."""
    ate = date.today()
    try:
        if args.desde:
            desde = date.fromisoformat(args.desde)
        elif args.dias is None and args.comparar:
            # sem janela pedida, compara desde o primeiro lançamento do Pitágoras
            primeiro = con.execute("SELECT MIN(data) FROM lancamento").fetchone()[0]
            desde = date.fromisoformat(primeiro) if primeiro else ate - timedelta(days=30)
        else:
            desde = ate - timedelta(days=args.dias or 30)
    except ValueError:
        return _erro(f"data inválida: {args.desde} (use AAAA-MM-DD)", args)
    try:
        cliente = pluggy.Cliente(*pluggy.credenciais())
        leitura = pluggy.ler(cliente, pluggy.itens_configurados(), desde, ate)
    except pluggy.PluggyErro as e:
        return _erro(str(e), args)

    if args.comparar:
        return _pluggy_comparar(args, con, leitura, desde, ate)
    if args.json:
        print(json.dumps(leitura.como_dict(), ensure_ascii=False))
        return 0

    cores = C(sys.stdout.isatty())
    print(f"  {cores.B}Open Finance (Meu Pluggy){cores.R}  {desde:%d/%m/%Y} a {ate:%d/%m/%Y}"
          f"  {cores.D}só leitura, nada é gravado no Pitágoras{cores.R}")
    for a in leitura.avisos:
        print(f"  {cores.Y}{a}{cores.R}")
    for c in leitura.contas:
        saldo = "fatura em aberto" if c.tipo == "cartao" else "saldo"
        print(f"\n  {cores.B}{c.banco} · {c.nome}{cores.R}  {saldo} {fmt(c.saldo_cents)}")
        print(f"    {cores.D}saídas {fmt(c.saidas_cents)} · entradas {fmt(c.entradas_cents)}"
              f" · {len(c.transacoes)} movimentos{cores.R}")
        if args.resumo:
            continue
        for t in c.transacoes:
            cor = cores.G if t.valor_cents > 0 else ""
            extra = []
            if t.parcela:
                extra.append(f"parcela {t.parcela}")
            if t.status == "PENDING":
                extra.append("pendente")
            obs = f"  {cores.D}{', '.join(extra)}{cores.R}" if extra else ""
            print(f"    {date.fromisoformat(t.data):%d/%m}  {cor}{fmt(t.valor_cents):>13}{cores.R}"
                  f"  {t.descricao}{obs}")
    if not leitura.contas:
        print("  nenhuma conta encontrada nos itens configurados")
    return 0


def _pluggy_comparar(args, con, leitura, desde: date, ate: date) -> int:
    from dataclasses import asdict

    from . import comparar
    comp = comparar.comparar(leitura, con, desde, ate)
    if args.json:
        print(json.dumps(asdict(comp), ensure_ascii=False))
        return 0

    cores = C(sys.stdout.isatty())
    print(f"  {cores.B}Pluggy x Pitágoras{cores.R}  {desde:%d/%m/%Y} a {ate:%d/%m/%Y}"
          f"  {cores.D}só leitura dos dois lados{cores.R}")
    for a in leitura.avisos:
        print(f"  {cores.Y}{a}{cores.R}")
    print(f"\n  {'mês':<8}{'Pluggy (saídas)':>24}{'Pitágoras':>24}{'casados':>10}")
    for m in comp.meses:
        print(f"  {m.mes:<8}{m.pluggy_n:>5} {fmt(m.pluggy_cents):>18}"
              f"{m.pitagoras_n:>5} {fmt(m.pitagoras_cents):>18}{m.casados:>10}")

    soma = lambda itens: fmt(sum(i.valor_cents for i in itens))
    rotulo = {"iof": "IOF", "nao_gasto": "fatura/aplicação", "transferencia": "Pix para você mesmo"}
    print(f"\n  {comp.casados} saídas da Pluggy batem com lançamentos do Pitágoras")
    print(f"  {len(comp.so_pluggy)} só na Pluggy ({soma(comp.so_pluggy)})")
    print(f"  {len(comp.so_pitagoras)} só no Pitágoras ({soma(comp.so_pitagoras)})")
    for tipo, nome in rotulo.items():
        itens = [i for i in comp.fora_da_conta if i.tipo == tipo]
        if itens:
            print(f"  {cores.D}fora da conta: {len(itens)} {nome} ({soma(itens)}){cores.R}")
    if not args.detalhes:
        print(f"  {cores.D}use --detalhes para ver cada um{cores.R}")
        return 0

    quando = lambda iso: date.fromisoformat(iso).strftime("%d/%m/%y")
    print(f"\n  {cores.B}só na Pluggy{cores.R}")
    for i in comp.so_pluggy:
        print(f"    {quando(i.data)}  {fmt(i.valor_cents):>12}  {i.banco} {i.meio:<7} {i.descricao}")
    if comp.fora_da_conta:
        print(f"\n  {cores.B}fora da conta{cores.R}")
        for i in comp.fora_da_conta:
            print(f"    {cores.D}{quando(i.data)}  {fmt(i.valor_cents):>12}  {i.banco} {i.meio:<7}"
                  f" {rotulo[i.tipo]:<20} {i.descricao}{cores.R}")
    print(f"\n  {cores.B}só no Pitágoras{cores.R}")
    for i in comp.so_pitagoras:
        print(f"    {quando(i.data)}  {fmt(i.valor_cents):>12}  {i.meio:<7} {i.origem:<12} {i.descricao}")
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
        prog="gastos", description="Gerenciador de gastos por mês de fatura")
    p.add_argument("--db", help="caminho alternativo do banco")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("add", help="lança um gasto a partir de uma linha livre")
    a.add_argument("linha", nargs="+", help='ex: lanchonete 23,45 lazer')
    a.add_argument("--json", action="store_true")
    a.set_defaults(func=cmd_add)

    r = sub.add_parser("resumo", help="orçamento do mês por categoria")
    r.add_argument("--mes"); r.add_argument("--json", action="store_true")
    r.set_defaults(func=cmd_resumo)

    st = sub.add_parser("status", help="estado do mês atual, neutro (para qualquer integração ambiente)")
    st.add_argument("--json", action="store_true")
    st.set_defaults(func=cmd_status)

    w = sub.add_parser("waybar", help="JSON para o módulo da waybar")
    w.set_defaults(func=cmd_waybar)

    o = sub.add_parser("oculto", help="alterna/consulta o saldo oculto na waybar")
    o.add_argument("--toggle", action="store_true")
    o.set_defaults(func=cmd_oculto)

    l = sub.add_parser("lancamentos", help="lista os lançamentos do mês")
    l.add_argument("--mes"); l.add_argument("--categoria")
    l.add_argument("--json", action="store_true")
    l.set_defaults(func=cmd_lancamentos)

    rm = sub.add_parser("rm", help="remove um lançamento pelo id")
    rm.add_argument("id", type=int); rm.set_defaults(func=cmd_rm)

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
    s.add_argument("acao", choices=["listar", "add", "lancar"])
    s.add_argument("nome", nargs="?"); s.add_argument("valor", nargs="?")
    s.add_argument("--iof"); s.add_argument("--mes")
    s.set_defaults(func=cmd_assinaturas)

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

    im = sub.add_parser("importar", help="importa uma planilha .ods ou um extrato .csv/.pdf (Inter, Nubank)")
    im.add_argument("arquivo")
    im.add_argument("--substituir", action="store_true", help="só vale para .ods")
    im.add_argument("--json", action="store_true", help="só vale para .csv")
    im.add_argument("--simular", action="store_true",
                    help="só vale para .csv: mostra o que faria e não grava nada")
    im.add_argument("--sem-perguntar", action="store_true",
                    help="só vale para .csv/.pdf: aceita a categoria do histórico sem confirmar")
    im.set_defaults(func=cmd_importar)

    sy = sub.add_parser("sincronizar", help="traz os gastos do Meu Pluggy (Open Finance)")
    sy.add_argument("--dias", type=int, help="janela a partir de hoje (padrão: desde a última sincronização)")
    sy.add_argument("--desde", help="data inicial AAAA-MM-DD")
    sy.add_argument("--simular", action="store_true", help="mostra o que faria e não grava nada")
    sy.add_argument("--sem-perguntar", action="store_true",
                    help="aceita a categoria do histórico e deixa os sem categoria para depois")
    sy.add_argument("--detalhes", action="store_true", help="lista o que ficou de fora e por quê")
    sy.add_argument("--substituir", action="store_true",
                    help="apaga os lançamentos e recria tudo pela Pluggy (faz backup antes; padrão: 12 meses)")
    sy.add_argument("--confirmar", action="store_true", help="com --substituir: não pergunta")
    sy.add_argument("--automatico", action="store_true",
                    help="para o timer: sem perguntas, avisa por notificação; não roda antes da 1ª sincronização")
    sy.add_argument("--json", action="store_true")
    sy.set_defaults(func=cmd_sincronizar)

    rl = sub.add_parser("relatorio", help="evolução: últimos meses fechados contra os anteriores")
    rl.add_argument("--meses", type=int, default=relatorio.JANELA, help="tamanho de cada período (padrão 3)")
    rl.add_argument("--json", action="store_true")
    rl.set_defaults(func=cmd_relatorio)

    bc = sub.add_parser("bancos", help="gastos do mês separados por banco")
    bc.add_argument("mes", nargs="?")
    bc.add_argument("--json", action="store_true")
    bc.set_defaults(func=cmd_bancos)

    pl = sub.add_parser("pluggy", help="mostra conta e cartão do Meu Pluggy (só leitura)")
    pl.add_argument("--dias", type=int, help="janela a partir de hoje (padrão 30)")
    pl.add_argument("--desde", help="data inicial AAAA-MM-DD, no lugar de --dias")
    pl.add_argument("--resumo", action="store_true", help="só saldos e totais, sem a lista")
    pl.add_argument("--comparar", action="store_true",
                    help="compara com os lançamentos do Pitágoras (padrão: desde o primeiro)")
    pl.add_argument("--detalhes", action="store_true", help="com --comparar: lista cada diferença")
    pl.add_argument("--json", action="store_true")
    pl.set_defaults(func=cmd_pluggy)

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
