"""Exporta o banco de volta para .ods.

O SQLite é a fonte de verdade; este módulo regenera a planilha para abrir no
LibreOffice, conferir ou mandar para alguém. O layout imita o da planilha
original — mesmas colunas, mesmo bloco de assinaturas, mesma aba Resumo — para
o arquivo continuar familiar.

As fórmulas são preservadas (SUMIF por categoria, SUM dos totais) em vez de só
gravar números: assim a planilha continua viva se você editar uma célula lá
dentro. O valor calculado vai junto, então ela abre certa antes de recalcular.

Escrito com zipfile e ElementTree em vez de uma biblioteca de ODS — o pacote
inteiro fica sem dependências externas, e o módulo da waybar roda com o Python
do sistema.
"""

from __future__ import annotations

import zipfile
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

from . import db
from .config import MESES_ABREV

NS = {
    "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
    "table":  "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
    "text":   "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
    "style":  "urn:oasis:names:tc:opendocument:xmlns:style:1.0",
    "number": "urn:oasis:names:tc:opendocument:xmlns:data-style:1.0",
    "fo":     "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0",
    "of":     "urn:oasis:names:tc:opendocument:xmlns:of:1.2",
    "manifest": "urn:oasis:names:tc:opendocument:xmlns:manifest:1.0",
}
for _p, _u in NS.items():
    ET.register_namespace(_p, _u)

def _q(prefixo: str, tag: str) -> str:
    return f"{{{NS[prefixo]}}}{tag}"


class Cel:
    """Uma célula, com valor tipado e fórmula opcional."""

    def __init__(self, valor=None, tipo="string", formula=None, estilo=None):
        self.valor, self.tipo, self.formula, self.estilo = valor, tipo, formula, estilo


def txt(v) -> Cel:      return Cel(v, "string")
def moeda(cents: int, formula=None) -> Cel:
    return Cel(cents / 100.0, "currency", formula, "ceMoeda")
def pct(f: float, formula=None) -> Cel:
    return Cel(f, "percentage", formula, "cePct")
def data(d: date) -> Cel: return Cel(d, "date", None, "ceData")
def cabec(v) -> Cel:      return Cel(v, "string", None, "ceCabec")
def vazio() -> Cel:       return Cel(None, "void")


def _col_letra(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _estilos(pai: ET.Element) -> None:
    auto = ET.SubElement(pai, _q("office", "automatic-styles"))

    moeda_st = ET.SubElement(auto, _q("number", "currency-style"), {_q("style", "name"): "nBRL"})
    simb = ET.SubElement(moeda_st, _q("number", "currency-symbol"), {
        _q("number", "language"): "pt", _q("number", "country"): "BR"})
    simb.text = "R$"
    ET.SubElement(moeda_st, _q("number", "text")).text = " "
    ET.SubElement(moeda_st, _q("number", "number"), {
        _q("number", "decimal-places"): "2",
        _q("number", "min-decimal-places"): "2",
        _q("number", "min-integer-digits"): "1",
        _q("number", "grouping"): "true"})

    pct_st = ET.SubElement(auto, _q("number", "percentage-style"), {_q("style", "name"): "nPct"})
    ET.SubElement(pct_st, _q("number", "number"), {
        _q("number", "decimal-places"): "2",
        _q("number", "min-decimal-places"): "2",
        _q("number", "min-integer-digits"): "1"})
    ET.SubElement(pct_st, _q("number", "text")).text = "%"

    data_st = ET.SubElement(auto, _q("number", "date-style"), {_q("style", "name"): "nData"})
    ET.SubElement(data_st, _q("number", "day"), {_q("number", "style"): "long"})
    ET.SubElement(data_st, _q("number", "text")).text = "/"
    ET.SubElement(data_st, _q("number", "month"), {_q("number", "style"): "long"})
    ET.SubElement(data_st, _q("number", "text")).text = "/"
    ET.SubElement(data_st, _q("number", "year"))

    for nome, dstyle in [("ceMoeda", "nBRL"), ("cePct", "nPct"), ("ceData", "nData")]:
        ET.SubElement(auto, _q("style", "style"), {
            _q("style", "name"): nome,
            _q("style", "family"): "table-cell",
            _q("style", "data-style-name"): dstyle})

    neg = ET.SubElement(auto, _q("style", "style"), {
        _q("style", "name"): "ceCabec", _q("style", "family"): "table-cell"})
    ET.SubElement(neg, _q("style", "text-properties"), {_q("fo", "font-weight"): "bold"})


def _celula(linha: ET.Element, cel: Cel) -> None:
    if cel.tipo == "void" or cel.valor is None and cel.formula is None:
        ET.SubElement(linha, _q("table", "table-cell"))
        return

    attrs: dict[str, str] = {}
    if cel.estilo:
        attrs[_q("table", "style-name")] = cel.estilo
    if cel.formula:
        attrs[_q("table", "formula")] = cel.formula

    if cel.tipo == "string":
        attrs[_q("office", "value-type")] = "string"
        el = ET.SubElement(linha, _q("table", "table-cell"), attrs)
        ET.SubElement(el, _q("text", "p")).text = str(cel.valor)
        return

    if cel.tipo == "currency":
        attrs[_q("office", "value-type")] = "currency"
        attrs[_q("office", "currency")] = "BRL"
        attrs[_q("office", "value")] = f"{cel.valor:.2f}"
        mostrado = f"R$ {cel.valor:,.2f}".replace(",", "\x00").replace(".", ",").replace("\x00", ".")
    elif cel.tipo == "percentage":
        attrs[_q("office", "value-type")] = "percentage"
        attrs[_q("office", "value")] = f"{cel.valor:.6f}"
        mostrado = f"{cel.valor * 100:.2f}%".replace(".", ",")
    elif cel.tipo == "date":
        attrs[_q("office", "value-type")] = "date"
        attrs[_q("office", "date-value")] = cel.valor.isoformat()
        mostrado = cel.valor.strftime("%d/%m/%y")
    else:
        attrs[_q("office", "value-type")] = "float"
        attrs[_q("office", "value")] = str(cel.valor)
        mostrado = str(cel.valor)

    el = ET.SubElement(linha, _q("table", "table-cell"), attrs)
    ET.SubElement(el, _q("text", "p")).text = mostrado


def _aba(pai: ET.Element, nome: str, grade: dict[tuple[int, int], Cel]) -> None:
    tabela = ET.SubElement(pai, _q("table", "table"), {_q("table", "name"): nome})
    if not grade:
        ET.SubElement(tabela, _q("table", "table-column"))
        ET.SubElement(tabela, _q("table", "table-row"))
        return

    max_r = max(r for r, _ in grade)
    max_c = max(c for _, c in grade)
    ET.SubElement(tabela, _q("table", "table-column"),
                  {_q("table", "number-columns-repeated"): str(max_c + 1)})
    for r in range(max_r + 1):
        linha = ET.SubElement(tabela, _q("table", "table-row"))
        for c in range(max_c + 1):
            _celula(linha, grade.get((r, c), vazio()))


def _grade_ciclo(con, ciclo) -> dict[tuple[int, int], Cel]:
    """Reproduz o layout da planilha original para um ciclo."""
    g: dict[tuple[int, int], Cel] = {}
    cid = ciclo["id"]
    ini = date.fromisoformat(ciclo["inicio"])
    fim = date.fromisoformat(ciclo["fim"])

    g[(0, 0)] = cabec("RECEBIMENTO")
    g[(0, 4)] = cabec(
        f"GASTOS ({ini.day} {MESES_ABREV[ini.month - 1].lower()}"
        f" – {fim.day} {MESES_ABREV[fim.month - 1].lower()})"
    )
    g[(1, 0)] = txt("TOTAL")
    g[(2, 0)] = moeda(ciclo["recebimento_cents"])

    for c, t in enumerate(["CATEGORIA", "PCT ESTIP.", "VALOR"]):
        g[(3, c)] = cabec(t)
    for c, t in enumerate(["NOME", "CATEGORIA", "IMPOSTO", "VALOR", "DATA"], start=6):
        g[(3, c)] = cabec(t)
    for c, t in enumerate(["CATEGORIA", "SUBTOTAL", "%"], start=12):
        g[(3, c)] = cabec(t)

    resumo = db.resumo_categorias(con, cid)
    for i, cat in enumerate(resumo):
        r = 4 + i
        g[(r, 0)] = txt(cat["nome"])
        g[(r, 1)] = pct(cat["pct_orcado"])
        # O orçamento é derivado do recebimento, como na planilha original.
        g[(r, 2)] = moeda(cat["orcado_cents"], f"of:=[.$A$3]*[.B{r + 1}]")
        g[(r, 12)] = txt(cat["nome"])
        g[(r, 13)] = moeda(
            cat["gasto_cents"],
            f'of:=SUMIF([.$H$5:.$H$999];[.M{r + 1}];[.$J$5:.$J$999])'
            f'+SUMIF([.$H$5:.$H$999];[.M{r + 1}];[.$I$5:.$I$999])',
        )
        g[(r, 14)] = pct(cat["pct_do_recebimento"] / 100, f"of:=[.N{r + 1}]/[.$A$3]")

    n_cats = len(resumo)
    g[(3, 3)] = moeda(ciclo["recebimento_cents"], f"of:=SUM([.C5:.C{4 + n_cats}])")
    lin_total = 4 + n_cats + 1
    g[(lin_total, 12)] = cabec("TOTAL")
    tot = db.totais_ciclo(con, cid)
    g[(lin_total, 13)] = moeda(tot["total_cents"], f"of:=SUM([.N5:.N{4 + n_cats}])")

    lancamentos = sorted(db.listar_lancamentos(con, cid), key=lambda x: (x["data"], x["id"]))
    for i, l in enumerate(lancamentos):
        r = 4 + i
        g[(r, 6)] = txt(l["nome"])
        g[(r, 7)] = txt(l["categoria_nome"])
        g[(r, 8)] = moeda(l["iof_cents"])
        g[(r, 9)] = moeda(l["valor_cents"])
        g[(r, 10)] = data(date.fromisoformat(l["data"]))

    assinaturas = db.listar_assinaturas(con)
    if assinaturas:
        base = max(lin_total + 2, 13)
        for c, t in enumerate(["NOME", "VALOR", "TAXAS (IOF)", "SUBTOTAL"]):
            g[(base, c)] = cabec(t)
        for i, a in enumerate(assinaturas):
            r = base + 1 + i
            g[(r, 0)] = txt(a["nome"])
            g[(r, 1)] = moeda(a["valor_cents"])
            g[(r, 2)] = moeda(a["iof_cents"])
        fim_subs = base + len(assinaturas)
        g[(base + 1, 3)] = moeda(
            sum(a["valor_cents"] + a["iof_cents"] for a in assinaturas),
            f"of:=SUM([.B{base + 2}:.C{fim_subs + 1}])",
        )
    return g


def _grade_resumo(con) -> dict[tuple[int, int], Cel]:
    g: dict[tuple[int, int], Cel] = {}
    g[(0, 0)] = cabec("RESUMO MENSAL")
    cats = db.listar_categorias(con)

    g[(1, 0)] = cabec("Mês")
    for i, c in enumerate(cats):
        g[(1, 1 + i)] = cabec(c["nome"])
    g[(1, 1 + len(cats))] = cabec("TOTAL")
    g[(1, 2 + len(cats))] = cabec("RECEBIMENTO")

    for i, linha in enumerate(db.historico_mensal(con)):
        r = 2 + i
        g[(r, 0)] = txt(linha["rotulo"])
        for j, c in enumerate(cats):
            valor = linha["categorias"].get(c["id"], 0)
            # Aponta para a aba do ciclo, como as referências cruzadas originais.
            g[(r, 1 + j)] = moeda(valor, f"of:=['{linha['rotulo']}'.N{5 + j}]")
        g[(r, 1 + len(cats))] = moeda(
            linha["total_cents"],
            f"of:=SUM([.B{r + 1}:.{_col_letra(len(cats))}{r + 1}])",
        )
        g[(r, 2 + len(cats))] = moeda(linha["recebimento_cents"])
    return g


def _content(con) -> bytes:
    raiz = ET.Element(_q("office", "document-content"), {_q("office", "version"): "1.3"})
    _estilos(raiz)
    corpo = ET.SubElement(raiz, _q("office", "body"))
    planilha = ET.SubElement(corpo, _q("office", "spreadsheet"))

    for ciclo in db.listar_ciclos(con):
        _aba(planilha, ciclo["rotulo"], _grade_ciclo(con, ciclo))
    _aba(planilha, "Resumo", _grade_resumo(con))

    xml = ET.tostring(raiz, encoding="unicode")

    # As fórmulas são strings prefixadas com "of:", mas nenhum elemento usa esse
    # namespace — e o ElementTree só declara os namespaces que aparecem em tags
    # ou atributos. Sem a declaração, o LibreOffice não resolve a linguagem de
    # fórmula e toda célula calculada vira Erro:510. Injeta na raiz.
    marca = "<office:document-content"
    xml = xml.replace(
        marca,
        f'{marca} xmlns:of="{NS["of"]}"',
        1,
    )
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + xml.encode("utf-8")


_MANIFEST = b"""<?xml version="1.0" encoding="UTF-8"?>
<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.3">
 <manifest:file-entry manifest:full-path="/" manifest:version="1.3" manifest:media-type="application/vnd.oasis.opendocument.spreadsheet"/>
 <manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>
 <manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>
 <manifest:file-entry manifest:full-path="meta.xml" manifest:media-type="text/xml"/>
</manifest:manifest>
"""

_STYLES = b"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-styles xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" office:version="1.3">
 <office:styles/><office:automatic-styles/><office:master-styles/>
</office:document-styles>
"""


def exportar(con, destino: Path) -> Path:
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)

    meta = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<office:document-meta xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"'
        ' xmlns:meta="urn:oasis:names:tc:opendocument:xmlns:meta:1.0" office:version="1.3">'
        f'<office:meta><meta:generator>gastos/0.1</meta:generator>'
        f'<meta:creation-date>{date.today().isoformat()}T00:00:00</meta:creation-date>'
        '</office:meta></office:document-meta>'
    ).encode()

    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as z:
        # O mimetype tem que ser a primeira entrada e não pode ser comprimido.
        z.writestr(
            zipfile.ZipInfo("mimetype"),
            b"application/vnd.oasis.opendocument.spreadsheet",
            compress_type=zipfile.ZIP_STORED,
        )
        z.writestr("META-INF/manifest.xml", _MANIFEST)
        z.writestr("content.xml", _content(con))
        z.writestr("styles.xml", _STYLES)
        z.writestr("meta.xml", meta)
    return destino
