"""Lê prints do extrato do app do banco (tema escuro, lista de transações) e
devolve os lançamentos que aparecem neles.

O fluxo é: cada print passa por ImageMagick (cinza, inverte, amplia) e pelo
tesseract, e o texto resultante é interpretado por `parse_texto`. Vários
prints em sequência são juntados por `mesclar`, que reconhece a sobreposição
entre um print e o seguinte (o fim de um repete o começo do outro).

Nada aqui grava no banco: o painel mostra o resultado, a pessoa preenche a
categoria de cada gasto e só então confirma. `marcar_duplicados` apenas avisa
quando já existe um lançamento com a mesma data e valor.

Dependências externas, só para esta função: `tesseract` e `magick` (ou
`convert`). O resto do pacote continua sendo Python puro.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unicodedata
from dataclasses import asdict
from difflib import SequenceMatcher
from pathlib import Path

from .reincidencia import Historico

_DINHEIRO = re.compile(r"(-)?\s*R[$S5]\s*([\d.]+,\d{2})")
_DATA = re.compile(r"\b(\d{2})/(\d{2})/(\d{4})\b")
_CABECALHO_DATA = re.compile(r"^\W*[A-Za-zÀ-ÿ]{2,5}\W{1,3}(\d{2}/\d{2}/\d{4})\W*$")
_MESES = {"janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho",
          "agosto", "setembro", "outubro", "novembro", "dezembro"}


_TIPOS_CONHECIDOS = {"Pix devolvido", "Pix recebido", "Pix enviado",
                    "Compra no débito", "Resgate", "Aplicação"}


class OcrIndisponivel(RuntimeError):
    """Falta o tesseract ou o ImageMagick."""


def _sem_acento(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s)
                   if unicodedata.category(c) != "Mn").lower()


def _cents(txt: str) -> int:
    return int(txt.replace(".", "").replace(",", ""))


def _iso(m: re.Match) -> str:
    d, mes, a = m.groups()
    return f"{a}-{mes}-{d}"


# ------------------------------------------------------------------ OCR

def _comando_imagem() -> list[str]:
    for nome in ("magick", "convert"):
        if shutil.which(nome):
            return [nome]
    raise OcrIndisponivel("ImageMagick não encontrado (pacote imagemagick)")


def ler_imagem(dados: bytes, sufixo: str = ".png") -> str:
    """Texto de um print. Levanta OcrIndisponivel se faltar alguma ferramenta."""
    if not shutil.which("tesseract"):
        raise OcrIndisponivel("tesseract não encontrado (pacote tesseract)")
    im = _comando_imagem()
    with tempfile.TemporaryDirectory(prefix="pitagoras-print-") as tmp:
        origem = Path(tmp) / f"origem{sufixo}"
        preparada = Path(tmp) / "preparada.png"
        origem.write_bytes(dados)
        # Tema escuro: sem canal alfa, em cinza, invertido e ampliado, o
        # tesseract lê bem; com o fundo escuro original ele devolve vazio.
        subprocess.run(
            [*im, str(origem), "-alpha", "off", "-colorspace", "Gray",
             "-negate", "-resize", "200%", str(preparada)],
            check=True, capture_output=True, timeout=60)
        r = subprocess.run(
            ["tesseract", str(preparada), "stdout", "--psm", "6"],
            check=True, capture_output=True, timeout=120)
    return r.stdout.decode("utf-8", errors="replace")


# --------------------------------------------------------------- parser

def _tipo(titulo: str) -> tuple[str, bool]:
    """(rótulo, é_entrada) a partir do título da linha."""
    t = _sem_acento(titulo)
    if "devolvido" in t:
        return "Pix devolvido", True
    if "pix recebido" in t:
        return "Pix recebido", True
    if "pix enviado" in t:
        return "Pix enviado", False
    if "compra no debito" in t:
        return "Compra no débito", False
    if "resgate" in t:
        return "Resgate", True
    if "aplicacao" in t:
        return "Aplicação", False
    return titulo.strip(" -|\\/«>&")[:40] or "Transação", False


def _tirar_icone(linha: str, so_simbolo: bool = True) -> str:
    """O ícone da categoria do app vira lixo ("6", "&", "s«", "\\l,") antes do nome.

    Com `so_simbolo`, só some o prefixo curto que tem símbolo ou dígito; uma
    letra solta pode ser parte do nome ("M Exemplo Turismo"). Nas compras o
    ícone sempre existe, então lá vale também a letra solta ("B Padaria").
    """
    partes = linha.split(None, 1)
    if len(partes) == 2:
        p = partes[0]
        sujo = not p.isalpha() and (len(p) == 1 or (len(p) <= 3 and not p.isalnum()))
        if sujo or (not so_simbolo and len(p) == 1):
            return partes[1]
    return linha


def _nome_compra(linhas: list[str]) -> str:
    if not linhas:
        return ""
    primeira = _tirar_icone(linhas[0], so_simbolo=False)
    toks = primeira.split()
    # "Loja Exemplo Cidade Bra": cidade e país vêm colados no nome.
    if len(toks) >= 3 and toks[-1].lower() == "bra":
        toks = toks[:-2]
    elif len(toks) >= 2 and toks[-1].lower() == "bra":
        toks = toks[:-1]
    return " ".join(toks)


def parse_texto(texto: str) -> list[dict]:
    """Interpreta o texto OCR de UM print.

    Devolve dicts com: data (ISO ou None se o cabeçalho do dia ficou fora do
    print), tipo, nome, valor_cents (sempre positivo) e entrada (True para
    dinheiro que entra).
    """
    itens: list[dict] = []
    atual: dict | None = None
    desc: list[str] = []
    data_grupo: str | None = None

    def fechar() -> None:
        nonlocal atual, desc
        if atual is not None:
            if atual["tipo"] == "Compra no débito":
                atual["nome"] = _nome_compra(desc)
            else:
                if desc:
                    desc[0] = _tirar_icone(desc[0])
                atual["nome"] = " ".join(desc).strip()
            itens.append(atual)
        atual, desc = None, []

    for bruta in texto.splitlines():
        linha = bruta.strip()
        if not linha:
            continue

        cab = _CABECALHO_DATA.match(linha)
        if cab:
            fechar()
            m = _DATA.search(cab.group(1))
            data_grupo = _iso(m)
            continue

        din = _DINHEIRO.search(linha)
        if din:
            fechar()
            titulo = linha[:din.start()]
            tipo, entrada = _tipo(titulo)
            if tipo not in _TIPOS_CONHECIDOS:
                entrada = not din.group(1)   # título ilegível: vale o sinal de menos
            atual = {"data": data_grupo, "tipo": tipo, "nome": "",
                     "valor_cents": _cents(din.group(2)), "entrada": entrada}
            continue

        if atual is None:
            continue   # barra de status, "Transações", "Extrato Agendamentos"
        if _sem_acento(linha).strip(". ") in _MESES:
            continue

        d = _DATA.search(linha)
        if d:
            atual["data"] = _iso(d)
            linha = (linha[:d.start()] + linha[d.end():]).strip()
        if linha:
            desc.append(linha)

    fechar()
    return itens


# ---------------------------------------------------------------- mescla

def _norm_nome(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _sem_acento(s))


def _iguais(a: dict, b: dict) -> bool:
    if a["valor_cents"] != b["valor_cents"] or a["entrada"] != b["entrada"]:
        return False
    if a["data"] and b["data"] and a["data"] != b["data"]:
        return False
    na, nb = _norm_nome(a["nome"]), _norm_nome(b["nome"])
    if not na or not nb:
        return True
    return na.startswith(nb) or nb.startswith(na) or SequenceMatcher(None, na, nb).ratio() >= 0.75


def mesclar(listas: list[list[dict]]) -> list[dict]:
    """Junta os itens de vários prints, na ordem dada.

    Se o fim do que já foi lido repete o começo do print seguinte, a parte
    repetida é descartada. Itens sem data (o cabeçalho do dia ficou acima do
    print) herdam a do item anterior e saem com `data_inferida`.
    """
    acc: list[dict] = []
    for lista in listas:
        novo = [dict(i) for i in lista]
        k = min(len(acc), len(novo))
        while k > 0:
            if all(_iguais(a, b) for a, b in zip(acc[-k:], novo[:k])):
                break
            k -= 1
        resto = novo[k:]
        # a data de um item sem cabeçalho vem do último item conhecido
        ultima = next((i["data"] for i in reversed(acc) if i["data"]), None)
        for item in resto:
            if item["data"] is None:
                item["data"] = ultima
                item["data_inferida"] = ultima is not None
            else:
                item["data_inferida"] = False
                ultima = item["data"]
            acc.append(item)
    return acc


def achar_conflitos(con, itens: list[dict]) -> dict[int, dict]:
    """Para cada item (por índice) que já tem um lançamento com a mesma data e
    valor, o `id` e o `nome` desse lançamento. Dois itens iguais no mesmo lote
    pedem dois lançamentos existentes: cada um só é usado uma vez."""
    usados: set[int] = set()
    achados: dict[int, dict] = {}
    for n, i in enumerate(itens):
        for r in con.execute(
                "SELECT id, nome FROM lancamento WHERE data = ? AND valor_cents = ? ORDER BY id",
                (i["data"], i["valor_cents"])):
            if r["id"] not in usados:
                usados.add(r["id"])
                achados[n] = {"id": r["id"], "nome": r["nome"]}
                break
    return achados


def marcar_duplicados(con, itens: list[dict]) -> list[dict]:
    """Preenche `ja_lancado` (mesma data e valor no banco) e `marcado`, a
    sugestão de quais linhas entram: só saídas, fora aplicações e o que já
    parece lançado. A pessoa muda isso na revisão. Saída com nome que já
    apareceu ganha `reincidencia`, para o painel perguntar se repete a
    categoria."""
    historico = Historico(con)
    for i in itens:
        achado = None if i["entrada"] else historico.procurar(i["nome"])
        i["reincidencia"] = asdict(achado) if achado else None
        achou = False
        if i["data"]:
            achou = con.execute(
                "SELECT 1 FROM lancamento WHERE data = ? AND valor_cents = ? LIMIT 1",
                (i["data"], i["valor_cents"])).fetchone() is not None
        i["ja_lancado"] = achou
        i["marcado"] = (not i["entrada"]) and i["tipo"] != "Aplicação" and not achou
    return itens
