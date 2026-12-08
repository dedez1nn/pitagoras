"""Leitura do Meu Pluggy, sem rede: um cliente falso devolve transações no
formato da API (/v2/transactions). Nomes e valores inventados."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from gastos import pluggy  # noqa: E402

HOJE = date.today()
ONTEM = HOJE - timedelta(days=1)


def _iso(d: date, hora: str = "00:00:00") -> str:
    return f"{d.isoformat()}T{hora}.000Z"


class ClienteFalso:
    def __init__(self, contas: dict, transacoes: dict, status: str = "UPDATED"):
        self._contas, self._trans, self._status = contas, transacoes, status
        self.janelas = []

    def item(self, item_id):
        return {"id": item_id, "status": self._status, "connector": {"name": "Banco Teste"}}

    def contas(self, item_id):
        return self._contas[item_id]

    def faturas(self, account_id):
        return {}

    def transacoes(self, account_id, desde, ate):
        self.janelas.append((desde, ate))
        return self._trans[account_id]


def _cliente(status="UPDATED"):
    contas = {"item-1": [
        {"id": "cc", "type": "BANK", "subtype": "CHECKING_ACCOUNT", "name": "Conta Corrente"},
        {"id": "cartao", "type": "CREDIT", "subtype": "CREDIT_CARD", "name": "Cartão"},
    ]}
    trans = {
        "cc": [
            {"id": "t1", "description": "Padaria Modelo", "amount": -12.5, "date": _iso(ONTEM),
             "type": "DEBIT", "status": "POSTED", "operationType": "PIX"},
            {"id": "t2", "description": "Pix recebido Maria", "amount": 50.0, "date": _iso(ONTEM),
             "type": "CREDIT", "status": "POSTED"},
            # agendamento futuro: a Pluggy manda como PENDING com data adiante
            {"id": "t3", "description": "Boleto Agendado", "amount": -99.0,
             "date": _iso(HOJE + timedelta(days=5)), "type": "DEBIT", "status": "PENDING"},
        ],
        "cartao": [
            {"id": "c1", "description": "Livraria Exemplo", "amount": 40.0, "date": _iso(ONTEM, "15:00:00"),
             "type": "DEBIT", "status": "PENDING"},
            {"id": "c2", "description": "Loja Jogos", "amount": 33.0, "date": _iso(ONTEM, "15:00:00"),
             "type": "DEBIT", "status": "POSTED",
             "creditCardMetadata": {"installmentNumber": 2, "totalInstallments": 3}},
            {"id": "c3", "description": "Pagamento de fatura", "amount": -300.0, "date": _iso(ONTEM),
             "type": "CREDIT", "status": "POSTED", "operationType": "PAGAMENTO_FATURA"},
        ],
    }
    return ClienteFalso(contas, trans, status)


class Conversao(unittest.TestCase):
    def test_data_utc_vira_dia_de_brasilia(self):
        # 01h UTC do dia 16 = 22h de Brasília do dia 15
        self.assertEqual(pluggy.data_local("2026-11-16T01:00:00.000Z"), date(2026, 11, 15))
        # meia-noite UTC em ponto é data sem hora: fica no mesmo dia
        self.assertEqual(pluggy.data_local("2026-11-16T00:00:00.000Z"), date(2026, 11, 16))

    def test_cartao_inverte_sinal_e_marca_parcela(self):
        t = pluggy.transacao({"description": "Loja  Jogos", "amount": 33.0, "date": _iso(ONTEM),
                              "creditCardMetadata": {"installmentNumber": 2, "totalInstallments": 3}},
                             "CREDIT")
        self.assertEqual((t.valor_cents, t.descricao, t.parcela), (-3300, "Loja Jogos", "2/3"))

    def test_conta_mantem_sinal(self):
        t = pluggy.transacao({"description": "Padaria", "amount": -12.5, "date": _iso(ONTEM)}, "BANK")
        self.assertEqual((t.valor_cents, t.parcela), (-1250, ""))


class Configuracao(unittest.TestCase):
    def test_sem_credenciais_explica_o_que_falta(self):
        with mock.patch.dict(os.environ, {"PLUGGY_CLIENT_ID": "", "PLUGGY_CLIENT_SECRET": ""}):
            with self.assertRaisesRegex(pluggy.PluggyErro, "PLUGGY_CLIENT_ID"):
                pluggy.credenciais([])

    def test_le_credenciais_do_env_e_ambiente_vence(self):
        with tempfile.TemporaryDirectory() as tmp:
            projeto, usuario = Path(tmp) / "projeto.env", Path(tmp) / "usuario.env"
            projeto.write_text('# comentário\nexport PLUGGY_CLIENT_ID="id-projeto"\n'
                               "PLUGGY_CLIENT_SECRET='pluggy_sk_x#y'\n")
            usuario.write_text("PLUGGY_CLIENT_ID=id-usuario  # o do projeto vence\nPLUGGY_CLIENT_SECRET=s2\n")
            vazio = {"PLUGGY_CLIENT_ID": "", "PLUGGY_CLIENT_SECRET": ""}
            with mock.patch.dict(os.environ, vazio):
                self.assertEqual(pluggy.credenciais([projeto, usuario]), ("id-projeto", "pluggy_sk_x#y"))
                self.assertEqual(pluggy.credenciais([Path(tmp) / "nao-existe", usuario]), ("id-usuario", "s2"))
            with mock.patch.dict(os.environ, {"PLUGGY_CLIENT_ID": "id-shell", "PLUGGY_CLIENT_SECRET": "s3"}):
                self.assertEqual(pluggy.credenciais([projeto]), ("id-shell", "s3"))

    def test_le_itens_do_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            arq = Path(tmp) / "pluggy.json"
            with self.assertRaisesRegex(pluggy.PluggyErro, "crie"):
                pluggy.itens_configurados(arq)
            arq.write_text(json.dumps({"itens": [" item-1 ", "item-2"]}))
            self.assertEqual(pluggy.itens_configurados(arq), ["item-1", "item-2"])
            arq.write_text(json.dumps({"itens": []}))
            with self.assertRaises(pluggy.PluggyErro):
                pluggy.itens_configurados(arq)


class Ler(unittest.TestCase):
    def test_le_contas_com_sinal_unico_e_totais(self):
        cliente = _cliente()
        leitura = pluggy.ler(cliente, ["item-1"], ONTEM - timedelta(days=30), HOJE)
        conta, cartao = leitura.contas
        self.assertEqual((conta.tipo, cartao.tipo), ("conta", "cartao"))
        self.assertEqual(conta.saidas_cents, 1250 + 9900)
        self.assertEqual(conta.entradas_cents, 5000)
        # compra no cartão é saída, pagamento da fatura é entrada
        self.assertEqual(cartao.saidas_cents, 4000 + 3300)
        self.assertEqual(cartao.entradas_cents, 30000)
        self.assertEqual(conta.transacoes[0].data, (HOJE + timedelta(days=5)).isoformat())  # mais recente primeiro
        self.assertEqual(cliente.janelas[0], (ONTEM - timedelta(days=30), HOJE))
        self.assertEqual(leitura.avisos, [])
        json.dumps(leitura.como_dict())  # serializável para --json

    def test_nome_do_banco_vem_da_conta_no_meu_pluggy(self):
        self.assertEqual(pluggy._nome_banco("Nu Pagamentos S.A. - Instituição de Pagamento"), "Nu Pagamentos")
        self.assertEqual(pluggy._nome_banco("BANCO INTER"), "Banco Inter")
        cliente = _cliente()
        cliente.item = lambda i: {"id": i, "status": "UPDATED", "connector": {"name": "MeuPluggy"}}
        cliente._contas["item-1"][0]["name"] = "BANCO INTER"
        leitura = pluggy.ler(cliente, ["item-1"], ONTEM, HOJE)
        self.assertEqual({c.banco for c in leitura.contas}, {"Banco Inter"})

    def test_avisa_item_com_problema(self):
        leitura = pluggy.ler(_cliente(status="LOGIN_ERROR"), ["item-1"], ONTEM, HOJE)
        self.assertTrue(any("LOGIN_ERROR" in a for a in leitura.avisos))


class ApiFalsa(BaseHTTPRequestHandler):
    """Imita os três endpoints usados, com a paginação por cursor do v2."""
    pedidos: list = []

    def log_message(self, *a):
        pass

    def _responder(self, status, corpo):
        dados = json.dumps(corpo).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(dados)))
        self.end_headers()
        self.wfile.write(dados)

    def do_POST(self):
        corpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if corpo.get("clientSecret") != "segredo":
            return self._responder(401, {"codeDescription": "CLIENT_SECRET_EXPIRED", "message": "x"})
        self._responder(200, {"apiKey": "chave-teste"})

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        ApiFalsa.pedidos.append((u.path, q, self.headers.get("X-API-KEY")))
        if u.path == "/accounts":
            return self._responder(200, {"page": 1, "totalPages": 1, "results": [{"id": "cc", "type": "BANK"}]})
        if u.path == "/v2/transactions":
            if q.get("after") == "pag2":
                return self._responder(200, {"results": [{"id": "t2"}], "next": None})
            return self._responder(200, {"results": [{"id": "t1"}], "next": "?accountId=cc&after=pag2"})
        self._responder(404, {"message": "não existe"})


class Cliente(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), ApiFalsa)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        ApiFalsa.pedidos.clear()

    def test_autentica_e_segue_o_cursor(self):
        c = pluggy.Cliente("id", "segredo", base=self.base)
        self.assertEqual([c["id"] for c in c.contas("item-1")], ["cc"])
        ts = c.transacoes("cc", date(2026, 11, 1), date(2026, 11, 30))
        self.assertEqual([t["id"] for t in ts], ["t1", "t2"])
        caminho, q, chave = ApiFalsa.pedidos[1]
        self.assertEqual((caminho, q["dateFrom"], q["dateTo"], chave),
                         ("/v2/transactions", "2026-11-01", "2026-11-30", "chave-teste"))

    def test_secret_expirado_vira_mensagem_clara(self):
        c = pluggy.Cliente("id", "velho", base=self.base)
        with self.assertRaisesRegex(pluggy.PluggyErro, "expirou"):
            c.contas("item-1")


if __name__ == "__main__":
    unittest.main()
