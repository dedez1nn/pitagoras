"""O que as integrações ambiente consomem (status, waybar, oculto) e o painel."""

from __future__ import annotations

import json
import sys
from datetime import date

from .. import db, projecao, sincronizar
from ..config import OCULTO_FLAG, PORTA_PAINEL
from ..money import fmt
from .comum import C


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
    # gastos sem categoria esperando decisão: não diz nada de valor, então
    # aparece mesmo com o saldo oculto
    pendentes = sincronizar.pendentes(con)
    if OCULTO_FLAG.exists():
        return {"oculto": True, "estado": "oculto", "pendentes": pendentes}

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

    # Projeção: em campos à parte, porque é estimativa. O `estado` continua
    # sendo o que já aconteceu.
    proj = projecao.projetar(con, c)
    pc = proj["categorias"]
    vao_estourar = [r["nome"] for r in resumo if r["orcado_cents"] > 0
                    and r["estado"] != "crit" and pc[r["id"]]["estado"] == "crit"]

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
                "projecao_cents": pc[r["id"]]["projecao_cents"],
                "projecao_pct": pc[r["id"]]["pct_do_orcamento"],
                "projecao_estado": pc[r["id"]]["estado"],
            }
            for r in resumo
        ],
        "estouradas": [r["nome"] for r in estouradas],
        "projecao": {
            "total_cents": proj["total_cents"], "pct": proj["pct"],
            "estado": proj["estado"], "base": proj["base"],
        },
        "vao_estourar": vao_estourar,
        "pendentes": pendentes,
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

    pend = st.get("pendentes", 0)
    aviso_pend = (f"{pend} gasto{'s' if pend > 1 else ''} sem categoria: "
                  "`pitagoras sincronizar` ou o botão bancos do painel")
    if st.get("oculto"):
        print("saldo oculto")
        if pend:
            print(aviso_pend)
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
    pj = st["projecao"]
    if pj["base"] != "encerrado":
        de_onde = "no ritmo de costume" if pj["base"] == "historico" else "no ritmo deste mês"
        print(f"{de_onde}, fecha em {cores.estado(pj['estado'])}{fmt(pj['total_cents'])}{cores.R} "
              f"({pj['pct']:.0f}%)")
        if st["vao_estourar"]:
            print(f"{cores.Y}vai estourar: {', '.join(st['vao_estourar'])}{cores.R}")
    if pend:
        print(f"{cores.Y}{aviso_pend}{cores.R}")
    restam = st["restam_dias"]
    print(cores.D + (f"fecha em {restam}d" if restam > 0 else
                      "fecha hoje" if restam == 0 else "mês encerrado") + cores.R)
    return 0


def cmd_painel(args, con) -> int:
    from ..server import servir
    servir(porta=args.porta, abrir=not args.sem_navegador, banco=args.db)
    return 0


def registrar(sub) -> None:
    st = sub.add_parser("status", help="estado do mês atual, neutro (para qualquer integração ambiente)")
    st.add_argument("--json", action="store_true")
    st.set_defaults(func=cmd_status)

    w = sub.add_parser("waybar", help="JSON para o módulo da waybar")
    w.set_defaults(func=cmd_waybar)

    o = sub.add_parser("oculto", help="alterna/consulta o saldo oculto na waybar")
    o.add_argument("--toggle", action="store_true")
    o.set_defaults(func=cmd_oculto)

    pa = sub.add_parser("painel", help="sobe o servidor local e abre o painel (cliente nativo; sem ele, o navegador)")
    pa.add_argument("--porta", type=int, default=PORTA_PAINEL)
    pa.add_argument("--sem-navegador", action="store_true")
    pa.set_defaults(func=cmd_painel)
