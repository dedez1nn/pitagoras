"""Relatório de evolução: como os gastos andaram de um mês para o outro.

Compara os últimos JANELA meses fechados com os JANELA anteriores, em média
por mês (assim meses de tamanhos diferentes não pesam). Um mês só entra na
comparação se estiver fechado e coberto inteiro pelos dados: o mês corrente
e o primeiro mês da importação (que começa no meio) ficam só na série, como
parciais.

    indicadores   consumo, investimento, quanto sobra do recebimento,
                  assinaturas, juros e IOF: cada um com o sentido que é bom
    grupos        o tipo de gasto que o banco informa (lancamento.grupo), ou
                  a categoria para o que não veio do banco
    lugares       onde o gasto começou, parou, subiu ou caiu
    ritmo         o mês corrente projetado pelo ritmo até hoje

Só leitura.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date

JANELA = 3
ESTAVEL_PCT = 5.0          # variação abaixo disso é "estável"
DESTAQUE_CENTS = 2000      # grupo precisa mudar ao menos R$ 20/mês para virar destaque
DESTAQUE_PCT = 15.0
LUGAR_MINIMO = 5000
# gastar menos aqui não é melhora por si: o relatório mostra a mudança sem
# julgar (direção "mais"/"menos", destaque neutro)
ESSENCIAIS = {"Mercado", "Saúde", "Educação", "Transporte", "Pet"}        # R$ 50 no período para contar como lugar novo ou que sumiu

_PARCELA = re.compile(r"\s*(-\s*parcela\s*)?\d+\s*/\s*\d+\s*$", re.IGNORECASE)


def _lugar(nome: str) -> str:
    return _PARCELA.sub("", nome).strip()


def _media(valores: list[int]) -> int:
    return round(sum(valores) / len(valores)) if valores else 0


def _variacao(recente: float, anterior: float) -> float | None:
    if not anterior:
        return None
    return (recente - anterior) / abs(anterior) * 100


def _direcao(recente: float, anterior: float, bom: str) -> str:
    v = _variacao(recente, anterior)
    if v is None:
        return "novo" if recente else "estavel"
    if abs(v) < ESTAVEL_PCT:
        return "estavel"
    subiu = v > 0
    return "melhorou" if subiu == (bom == "maior") else "piorou"


def _neutra(recente: float, anterior: float) -> str:
    d = _direcao(recente, anterior, "menor")
    return d if d in ("estavel", "novo") else ("menos" if recente < anterior else "mais")


def _meses(con, hoje: date) -> list[dict]:
    primeira = con.execute("SELECT MIN(data) FROM lancamento WHERE origem != 'assinatura'").fetchone()[0]
    out = []
    for c in con.execute("SELECT * FROM ciclo ORDER BY inicio").fetchall():
        linhas = con.execute(
            """SELECT l.nome, l.categoria_id, COALESCE(l.grupo, cat.nome) AS grupo,
                      l.valor_cents + l.iof_cents AS total, l.iof_cents
               FROM lancamento l JOIN categoria cat ON cat.id = l.categoria_id
               WHERE l.ciclo_id = ?""", (c["id"],)).fetchall()
        if not linhas:
            continue
        m = {
            "rotulo": c["rotulo"], "inicio": c["inicio"], "fim": c["fim"],
            "recebimento_cents": c["recebimento_cents"],
            "consumo_cents": 0, "investido_cents": 0, "assinaturas_cents": 0, "juros_iof_cents": 0,
            "grupos": defaultdict(int), "categorias": defaultdict(int), "lugares": defaultdict(int),
        }
        for r in linhas:
            m["categorias"][r["categoria_id"]] += r["total"]
            if r["categoria_id"] == "investimento":
                m["investido_cents"] += r["total"]
                continue
            m["consumo_cents"] += r["total"]
            m["grupos"][r["grupo"]] += r["total"]
            m["lugares"][_lugar(r["nome"])] += r["total"]
            if r["categoria_id"] == "assinaturas":
                m["assinaturas_cents"] += r["total"]
            m["juros_iof_cents"] += r["total"] if r["grupo"] == "Juros e tarifas" else r["iof_cents"]
        inicio, fim = date.fromisoformat(c["inicio"]), date.fromisoformat(c["fim"])
        m["dias"] = (fim - inicio).days + 1
        m["aberto"] = fim >= hoje
        # o primeiro mês da importação costuma começar no meio: mais de uma
        # semana sem dados no início é mês incompleto
        m["parcial"] = m["aberto"] or bool(primeira and (date.fromisoformat(primeira) - inicio).days > 7)
        m["dias_corridos"] = max(1, min(m["dias"], (hoje - inicio).days + 1))
        receb = m["recebimento_cents"]
        m["sobra_pct"] = round((receb - m["consumo_cents"]) / receb * 100, 1) if receb > 0 else None
        out.append(m)
    return out


def gerar(con, hoje: date | None = None, janela: int = JANELA) -> dict:
    hoje = hoje or date.today()
    meses = _meses(con, hoje)
    completos = [m for m in meses if not m["parcial"]]
    recente = completos[-janela:]
    anterior = completos[-2 * janela:-janela] if len(completos) > janela else []
    if not anterior and len(completos) >= 2:   # pouco histórico: metade e metade
        metade = len(completos) // 2
        recente, anterior = completos[metade:], completos[:metade]

    rel = {
        "gerado_em": hoje.isoformat(),
        "janela": len(recente),
        "recente": [m["rotulo"] for m in recente],
        "anterior": [m["rotulo"] for m in anterior],
        "serie": [{k: m[k] for k in ("rotulo", "recebimento_cents", "consumo_cents", "investido_cents",
                                     "assinaturas_cents", "juros_iof_cents", "sobra_pct", "parcial", "aberto")}
                  for m in meses],
        "indicadores": [], "grupos": [], "lugares": {}, "destaques": [], "ritmo": None,
        "melhor_mes": None, "pior_mes": None,
    }
    if completos:
        rel["melhor_mes"] = min(completos, key=lambda m: m["consumo_cents"])["rotulo"]
        rel["pior_mes"] = max(completos, key=lambda m: m["consumo_cents"])["rotulo"]

    aberto = next((m for m in reversed(meses) if m["aberto"]), None)
    if aberto and recente:
        proj = round(aberto["consumo_cents"] / aberto["dias_corridos"] * aberto["dias"])
        rel["ritmo"] = {"rotulo": aberto["rotulo"], "ate_agora_cents": aberto["consumo_cents"],
                        "dias_corridos": aberto["dias_corridos"], "dias": aberto["dias"],
                        "projecao_cents": proj, "media_recente_cents": _media([m["consumo_cents"] for m in recente]),
                        "direcao": _direcao(proj, _media([m["consumo_cents"] for m in recente]), "menor")}

    if not (recente and anterior):
        return rel

    def indicador(id_, nome, chave, bom, formato="dinheiro"):
        vr = [m[chave] for m in recente if m[chave] is not None]
        va = [m[chave] for m in anterior if m[chave] is not None]
        if not vr or not va:
            return
        r_, a_ = (sum(vr) / len(vr), sum(va) / len(va))
        rel["indicadores"].append({
            "id": id_, "nome": nome, "formato": formato, "bom": bom,
            "recente": round(r_, 1) if formato == "pct" else round(r_),
            "anterior": round(a_, 1) if formato == "pct" else round(a_),
            "variacao_pct": None if formato == "pct" else _variacao(r_, a_),
            "direcao": _direcao(r_, a_, bom) if formato != "pct" else
            ("estavel" if abs(r_ - a_) < 2 else "melhorou" if (r_ > a_) == (bom == "maior") else "piorou"),
            "serie": [m[chave] for m in meses],
        })

    indicador("consumo", "Gasto por mês", "consumo_cents", "menor")
    indicador("sobra", "Sobra do recebimento", "sobra_pct", "maior", "pct")
    indicador("investido", "Investido por mês", "investido_cents", "maior")
    indicador("assinaturas", "Assinaturas por mês", "assinaturas_cents", "menor")
    indicador("juros", "Juros e IOF por mês", "juros_iof_cents", "menor")

    nomes = sorted({g for m in meses for g in m["grupos"]})
    for g in nomes:
        r_ = _media([m["grupos"].get(g, 0) for m in recente])
        a_ = _media([m["grupos"].get(g, 0) for m in anterior])
        if not r_ and not a_:
            continue
        rel["grupos"].append({"grupo": g, "recente_cents": r_, "anterior_cents": a_,
                              "delta_cents": r_ - a_, "variacao_pct": _variacao(r_, a_),
                              "direcao": _neutra(r_, a_) if g in ESSENCIAIS else _direcao(r_, a_, "menor"),
                              "essencial": g in ESSENCIAIS,
                              "serie": [m["grupos"].get(g, 0) for m in meses]})
    rel["grupos"].sort(key=lambda x: -abs(x["delta_cents"]))

    lr, la = defaultdict(int), defaultdict(int)
    for m in recente:
        for k, v in m["lugares"].items():
            lr[k] += v
    for m in anterior:
        for k, v in m["lugares"].items():
            la[k] += v
    item = lambda k: {"nome": k, "recente_cents": round(lr.get(k, 0) / len(recente)),  # noqa: E731
                      "anterior_cents": round(la.get(k, 0) / len(anterior))}
    rel["lugares"] = {
        "novos": sorted((item(k) for k in lr if lr[k] >= LUGAR_MINIMO and not la.get(k)),
                        key=lambda x: -x["recente_cents"])[:6],
        "sumiram": sorted((item(k) for k in la if la[k] >= LUGAR_MINIMO and not lr.get(k)),
                          key=lambda x: -x["anterior_cents"])[:6],
        "subiram": sorted((item(k) for k in lr if la.get(k) and lr[k] / len(recente) - la[k] / len(anterior) >= DESTAQUE_CENTS),
                          key=lambda x: x["anterior_cents"] - x["recente_cents"])[:6],
        "cairam": sorted((item(k) for k in la if lr.get(k) and la[k] / len(anterior) - lr[k] / len(recente) >= DESTAQUE_CENTS),
                         key=lambda x: x["recente_cents"] - x["anterior_cents"])[:6],
    }

    rel["destaques"] = _destaques(rel, completos)
    return rel


def _brl(c: int) -> str:
    return f"R$ {abs(c) / 100:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _destaques(rel: dict, completos: list[dict]) -> list[dict]:
    """Frases curtas, a melhora primeiro. tipo: bom | ruim | neutro."""
    out = []
    ind = {i["id"]: i for i in rel["indicadores"]}
    c = ind.get("consumo")
    if c and c["direcao"] != "estavel":
        out.append({"tipo": "bom" if c["direcao"] == "melhorou" else "ruim",
                    "texto": f"Gasto médio {'caiu' if c['recente'] < c['anterior'] else 'subiu'} "
                             f"{abs(c['variacao_pct']):.0f}%: {_brl(c['anterior'])} → {_brl(c['recente'])} por mês"})
    s = ind.get("sobra")
    if s and s["direcao"] != "estavel":
        out.append({"tipo": "bom" if s["direcao"] == "melhorou" else "ruim",
                    "texto": f"Sobra do recebimento foi de {s['anterior']:.0f}% para {s['recente']:.0f}%"})
    i = ind.get("investido")
    if i and i["direcao"] != "estavel":
        out.append({"tipo": "bom" if i["direcao"] in ("melhorou", "novo") else "ruim",
                    "texto": f"Investimento {'subiu' if i['recente'] > i['anterior'] else 'caiu'}: "
                             f"{_brl(i['anterior'])} → {_brl(i['recente'])} por mês"})
    for g in rel["grupos"]:
        if abs(g["delta_cents"]) < DESTAQUE_CENTS or (g["variacao_pct"] is not None and abs(g["variacao_pct"]) < DESTAQUE_PCT):
            continue
        caiu = g["delta_cents"] < 0
        out.append({"tipo": "neutro" if g["essencial"] else "bom" if caiu else "ruim",
                    "texto": f"{g['grupo']} {'caiu' if caiu else 'subiu'} {_brl(g['delta_cents'])} por mês "
                             f"({_brl(g['anterior_cents'])} → {_brl(g['recente_cents'])})"})
    # sequência de quedas no fim da série
    seq = 0
    for a, b in zip(reversed(completos[:-1]), reversed(completos)):
        if b["consumo_cents"] < a["consumo_cents"]:
            seq += 1
        else:
            break
    if seq >= 2:
        out.append({"tipo": "bom", "texto": f"{seq} meses seguidos gastando menos que no mês anterior"})
    r = rel.get("ritmo")
    if r:
        out.append({"tipo": {"melhorou": "bom", "piorou": "ruim"}.get(r["direcao"], "neutro"),
                    "texto": f"No ritmo atual, {r['rotulo']} fecha em {_brl(r['projecao_cents'])} "
                             f"(média recente {_brl(r['media_recente_cents'])})"})
    ordem = {"bom": 0, "ruim": 1, "neutro": 2}
    return sorted(out, key=lambda d: ordem[d["tipo"]])
