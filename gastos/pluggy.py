"""Consulta as contas conectadas no Meu Pluggy (Open Finance), à parte.

Por enquanto isto é só leitura: nada daqui é gravado no banco do Pitágoras. É
uma segunda visão, para comparar com o que já está lançado antes de decidir se
e como juntar as duas.

O Meu Pluggy é gratuito para ler os próprios dados (até 5 conexões, sem uso
comercial). A conexão com cada banco é feita uma vez, fora daqui: no
meu.pluggy.ai e depois no dashboard da Pluggy (Demo > Conectar Conta >
MeuPluggy). De lá sai um `itemId` por banco, que vai para o arquivo de
configuração (`config.PLUGGY_CONFIG`):

    {"itens": ["<item id do Nubank>", "<item id do Inter>"]}

As credenciais (PLUGGY_CLIENT_ID e PLUGGY_CLIENT_SECRET) vêm do ambiente ou de
um .env: o da raiz do projeto, ignorado pelo git, ou ~/.config/gastos/.env.

A Pluggy atualiza os dados uma vez por dia.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .config import ENV_ARQUIVOS, PLUGGY_CONFIG

API = "https://api.pluggy.ai"
_FUSO = ZoneInfo("America/Sao_Paulo")
_TIMEOUT = 30

# Status de item que pedem ação da pessoa (reconectar ou renovar a autorização).
_ITEM_COM_PROBLEMA = {"LOGIN_ERROR", "OUTDATED", "WAITING_USER_INPUT"}


class PluggyErro(RuntimeError):
    pass


def ler_env(caminho: Path) -> dict[str, str]:
    """Lê um .env simples: CHAVE=valor por linha, com `export ` opcional,
    aspas opcionais e # para comentário. Nada é executado."""
    valores = {}
    if not caminho.is_file():
        return valores
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, valor = linha.removeprefix("export ").split("=", 1)
        valor = valor.strip()
        if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in "\"'":
            valor = valor[1:-1]
        else:
            valor = valor.split(" #", 1)[0].strip()
        valores[chave.strip()] = valor
    return valores


def credenciais(arquivos: list[Path] = ENV_ARQUIVOS) -> tuple[str, str]:
    """Do ambiente primeiro; o que faltar, do primeiro .env que tiver."""
    achado = {}
    for arq in reversed(arquivos):  # o primeiro da lista tem prioridade
        achado.update(ler_env(arq))
    achado.update({k: v for k, v in os.environ.items() if v.strip()})
    cid = achado.get("PLUGGY_CLIENT_ID", "").strip()
    segredo = achado.get("PLUGGY_CLIENT_SECRET", "").strip()
    if not cid or not segredo:
        onde = " ou ".join(str(a) for a in arquivos)
        raise PluggyErro(
            f"defina PLUGGY_CLIENT_ID e PLUGGY_CLIENT_SECRET em {onde} "
            "(dashboard.pluggy.ai > Aplicações)"
        )
    return cid, segredo


def fontes_renda(caminho: Path = PLUGGY_CONFIG) -> list[str]:
    """Nomes (ou parte deles) de quem paga o seu recebimento, em "renda" no
    mesmo arquivo dos itens. Vazio = o recebimento não é calculado."""
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    fontes = dados.get("renda") if isinstance(dados, dict) else None
    return [f for f in fontes if isinstance(f, str) and f.strip()] if isinstance(fontes, list) else []


def itens_configurados(caminho: Path = PLUGGY_CONFIG) -> list[str]:
    if not caminho.exists():
        raise PluggyErro(
            f"crie {caminho} com os itemId do Meu Pluggy: "
            '{"itens": ["<item id>", ...]} (dashboard > Demo > Itens Conectados)'
        )
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise PluggyErro(f"{caminho} não é um JSON válido: {e}") from e
    itens = dados.get("itens") if isinstance(dados, dict) else dados
    if not isinstance(itens, list) or not all(isinstance(i, str) and i.strip() for i in itens):
        raise PluggyErro(f'{caminho} precisa ter {{"itens": ["<item id>", ...]}}')
    if not itens:
        raise PluggyErro(f"{caminho} não tem nenhum item")
    return [i.strip() for i in itens]


class Cliente:
    """Cliente mínimo da API REST. A API Key vale 2 horas, mais que uma
    sincronização inteira, então é pedida uma vez por instância."""

    def __init__(self, client_id: str, client_secret: str, base: str = API):
        self.base = base
        self._id, self._segredo = client_id, client_secret
        self._chave: str | None = None

    def _pedir(self, metodo: str, caminho: str, params: dict | None = None,
               corpo: dict | None = None) -> dict:
        url = self.base + caminho
        if params:
            url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        cabecalhos = {"Accept": "application/json"}
        dados = None
        if corpo is not None:
            dados = json.dumps(corpo).encode()
            cabecalhos["Content-Type"] = "application/json"
        if caminho != "/auth":
            cabecalhos["X-API-KEY"] = self._api_key()
        req = urllib.request.Request(url, data=dados, headers=cabecalhos, method=metodo)
        try:
            with urllib.request.urlopen(req, timeout=_TIMEOUT) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            raise PluggyErro(_mensagem_http(e)) from None
        except urllib.error.URLError as e:
            raise PluggyErro(f"sem conexão com a Pluggy: {e.reason}") from None

    def _api_key(self) -> str:
        if self._chave is None:
            r = self._pedir("POST", "/auth", corpo={"clientId": self._id, "clientSecret": self._segredo})
            self._chave = r["apiKey"]
        return self._chave

    def item(self, item_id: str) -> dict:
        return self._pedir("GET", f"/items/{item_id}")

    def faturas(self, account_id: str) -> dict[str, str]:
        """{id da fatura: vencimento AAAA-MM-DD}. Vazio se o banco não informa."""
        out, pagina = {}, 1
        try:
            while True:
                r = self._pedir("GET", "/bills", {"accountId": account_id, "page": pagina})
                for b in r.get("results") or []:
                    if b.get("id") and b.get("dueDate"):
                        out[b["id"]] = b["dueDate"][:10]   # meia-noite UTC: é só a data
                if pagina >= int(r.get("totalPages") or 1):
                    return out
                pagina += 1
        except PluggyErro:
            return out

    def contas(self, item_id: str) -> list[dict]:
        contas, pagina = [], 1
        while True:
            r = self._pedir("GET", "/accounts", {"itemId": item_id, "page": pagina})
            contas += r.get("results", [])
            if pagina >= int(r.get("totalPages") or 1):
                return contas
            pagina += 1

    def transacoes(self, account_id: str, desde: date, ate: date) -> list[dict]:
        """Paginação por cursor do /v2/transactions: `next` é a query string
        pronta da página seguinte, ou null na última."""
        out = []
        r = self._pedir("GET", "/v2/transactions", {
            "accountId": account_id, "dateFrom": desde.isoformat(), "dateTo": ate.isoformat()})
        while True:
            out += r.get("results", [])
            prox = r.get("next")
            if not prox:
                return out
            prox = prox if prox.startswith("?") else "?" + prox
            r = self._pedir("GET", "/v2/transactions" + prox)


def _mensagem_http(e: urllib.error.HTTPError) -> str:
    try:
        corpo = json.loads(e.read() or b"{}")
    except (json.JSONDecodeError, OSError):
        corpo = {}
    codigo = corpo.get("codeDescription") or ""
    texto = corpo.get("message") or e.reason
    if e.code == 401:
        dica = ("o client secret expirou: gere outro no dashboard" if codigo == "CLIENT_SECRET_EXPIRED"
                else "confira PLUGGY_CLIENT_ID e PLUGGY_CLIENT_SECRET")
        return f"Pluggy recusou as credenciais ({codigo or 401}): {dica}"
    return f"Pluggy respondeu {e.code}{f' ({codigo})' if codigo else ''}: {texto}"


# ------------------------------------------------------------ conversão

def data_local(iso: str) -> date:
    """A Pluggy manda a data em UTC. Uma compra às 22h de Brasília chega como
    01h do dia seguinte, então a conversão para o fuso local vem antes."""
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    # meia-noite UTC em ponto é data sem hora (comum em conta corrente): não converte
    if dt.utcoffset() == timedelta(0) and (dt.hour, dt.minute, dt.second) == (0, 0, 0):
        return dt.date()
    return dt.astimezone(_FUSO).date()


def _cents(valor: float) -> int:
    return int(round(valor * 100))


@dataclass
class Transacao:
    data: str              # AAAA-MM-DD no fuso de Brasília
    descricao: str
    valor_cents: int       # negativo = saída, na conta e no cartão
    status: str            # POSTED | PENDING
    operacao: str = ""     # PIX, TED, PAGAMENTO_FATURA, ESTORNO...
    parcela: str = ""      # "2/3" quando é compra parcelada
    id: str = ""           # id da transação na Pluggy
    bruta: str = ""        # descrição original do banco, para os filtros
    categoria: str = ""    # categoria da Pluggy (em inglês: "Eating out", "Shopping"...)
    fatura: str = ""       # cartão: vencimento (AAAA-MM-DD) da fatura em que a compra cai
    compra: str = ""       # cartão: data da compra original (parcelas)


def transacao(t: dict, tipo_conta: str, vencimentos: dict[str, str] | None = None) -> Transacao:
    """Uma transação da Pluggy num sinal só: negativo é dinheiro saindo. Na
    conta (BANK) o `amount` já vem assim; no cartão (CREDIT) a compra vem
    positiva e o pagamento negativo, então ali o sinal é invertido."""
    # compra em moeda estrangeira: `amount` vem na moeda original (ex.: US$) e o
    # valor em reais fica em `amountInAccountCurrency`
    # (o sinal vem sempre do `amount`, que é o que a documentação garante)
    bruto = t.get("amount") or 0
    reais = t.get("amountInAccountCurrency")
    cents = _cents(abs(reais) if bruto >= 0 else -abs(reais)) if reais is not None else _cents(bruto)
    parcela = fatura = compra = ""
    if tipo_conta == "CREDIT":
        cents = -cents
        meta = t.get("creditCardMetadata") or {}
        fatura = (vencimentos or {}).get(meta.get("billId") or "", "")
        if meta.get("purchaseDate"):
            compra = data_local(meta["purchaseDate"]).isoformat()
        n, total = meta.get("installmentNumber"), meta.get("totalInstallments")
        if total and int(total) > 1 and n:
            parcela = f"{int(n)}/{int(total)}"
    return Transacao(
        data=data_local(t["date"]).isoformat(),
        descricao=" ".join((t.get("description") or t.get("descriptionRaw") or "(sem nome)").split()),
        valor_cents=cents, status=t.get("status") or "", operacao=t.get("operationType") or "",
        parcela=parcela, id=t.get("id") or "", bruta=t.get("descriptionRaw") or "",
        categoria=t.get("category") or "", fatura=fatura, compra=compra)


def _mes_seguinte(iso: str) -> str:
    d = date.fromisoformat(iso)
    ano, mes = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    for dia in (d.day, 30, 29, 28):
        try:
            return date(ano, mes, dia).isoformat()
        except ValueError:
            continue
    return d.isoformat()


def _completar_faturas(ts: list[Transacao]) -> None:
    """A fatura aberta ainda não tem id: o que veio depois da última compra
    de fatura conhecida cai na próxima, que vence um mês depois da última."""
    com = [t for t in ts if t.fatura]
    if not com:
        return
    ultima_data = max(t.data for t in com)
    proxima = _mes_seguinte(max(t.fatura for t in com))
    for t in ts:
        if not t.fatura and t.data >= ultima_data:
            t.fatura = proxima


@dataclass
class Conta:
    banco: str
    nome: str
    tipo: str              # conta | cartao
    saldo_cents: int       # no cartão, a fatura em aberto
    titular: str = ""      # para reconhecer transferência para si mesmo
    transacoes: list[Transacao] = field(default_factory=list)

    @property
    def saidas_cents(self) -> int:
        return -sum(t.valor_cents for t in self.transacoes if t.valor_cents < 0)

    @property
    def entradas_cents(self) -> int:
        return sum(t.valor_cents for t in self.transacoes if t.valor_cents > 0)


@dataclass
class Leitura:
    desde: str
    ate: str
    contas: list[Conta] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)

    def como_dict(self) -> dict:
        return asdict(self)


def _nome_banco(nome: str) -> str:
    """"Nu Pagamentos S.A. - Instituição de Pagamento" -> "Nu Pagamentos";
    "BANCO INTER" -> "Banco Inter"."""
    nome = re.split(r"\s+-\s+|\s+S\.?A\.?\b|,", nome, maxsplit=1)[0].strip()
    return nome.title() if nome.isupper() else nome


def _nome_conta(c: dict) -> str:
    """O banco já aparece à parte: aqui só o que distingue a conta."""
    if c.get("type") == "CREDIT":
        return f"Cartão {(c.get('name') or '').strip().title()}".strip()
    return {"CHECKING_ACCOUNT": "Conta corrente", "SAVINGS_ACCOUNT": "Poupança"}.get(
        c.get("subtype") or "", c.get("name") or "Conta")


def ler(cliente: Cliente, itens: list[str], desde: date, ate: date) -> Leitura:
    """Lê saldos e transações da janela, de todas as contas de todos os itens."""
    leitura = Leitura(desde=desde.isoformat(), ate=ate.isoformat())
    for item_id in itens:
        item = cliente.item(item_id)
        banco = (item.get("connector") or {}).get("name") or item_id[:8]
        status = item.get("status")
        erro = (item.get("error") or {}).get("code") or ""
        if status in _ITEM_COM_PROBLEMA or erro:
            leitura.avisos.append(
                f"{banco}: {status}{f' ({erro})' if erro else ''}, "
                "reconecte no Meu Pluggy e no dashboard; os dados podem estar desatualizados")
        contas = cliente.contas(item_id)
        if banco.replace(" ", "").lower() == "meupluggy":
            # pelo Meu Pluggy o conector é sempre o mesmo: o banco vem da conta corrente
            banco = next((_nome_banco(c.get("name") or "") for c in contas
                          if c.get("type") == "BANK" and c.get("name")), banco)
        for c in contas:
            tipo = c.get("type")
            if tipo not in ("BANK", "CREDIT"):
                continue
            venc = cliente.faturas(c["id"]) if tipo == "CREDIT" else {}
            ts = sorted((transacao(t, tipo, venc) for t in cliente.transacoes(c["id"], desde, ate)),
                        key=lambda t: t.data, reverse=True)
            if tipo == "CREDIT":
                _completar_faturas(ts)
            leitura.contas.append(Conta(
                banco=banco, nome=_nome_conta(c),
                tipo="cartao" if tipo == "CREDIT" else "conta",
                saldo_cents=_cents(c.get("balance") or 0), titular=c.get("owner") or "",
                transacoes=ts))
    return leitura
