"""Contrato da API do painel: o servidor de verdade, numa porta efêmera, contra
um banco temporário. Só stdlib, como o resto do projeto."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from gastos import db, server  # noqa: E402


class Painel(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        caminho = Path(self._tmp.name) / "t.db"
        patcher = mock.patch.object(db, "DB_PATH", caminho)
        patcher.start()
        self.addCleanup(patcher.stop)
        # Cada resposta traz os indicadores; com o banco vazio o cache não
        # existe e iria ao Banco Central. Teste não depende de rede.
        sem_rede = mock.patch("gastos.indicadores._buscar", side_effect=OSError("sem rede"))
        sem_rede.start()
        self.addCleanup(sem_rede.stop)

        with db.sessao() as con:
            for r in ("Set-26", "Out-26", "Nov-26"):
                db.criar_mes(con, r, 100000)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05},
                         daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self._tmp.cleanup()

    def _post(self, caminho: str, dados: dict) -> tuple[int, dict]:
        req = urllib.request.Request(
            self.url + caminho, data=json.dumps(dados).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def _lancamento(self, lid: int):
        with db.sessao() as con:
            l = con.execute("SELECT * FROM lancamento WHERE id = ?", (lid,)).fetchone()
            return l, db.mes_do_lancamento(con, lid)

    # ------------------------------------------------ lançamento rápido

    def test_linha_com_cartao_grava_no_cartao(self):
        # 25/10: na conta é Out-26 (calendário), no cartão é Nov-26 (fecha dia 18)
        st, r = self._post("/api/lancamento", {"linha": "mercado 50 lazer cartao 25/10/26"})
        self.assertEqual(st, 200, r)
        l, mes = self._lancamento(r["id"])
        self.assertEqual(l["meio"], "cartao")
        self.assertEqual(l["nome"], "mercado")
        self.assertEqual(mes["rotulo"], "Nov-26")

    def test_linha_sem_cartao_grava_na_conta(self):
        st, r = self._post("/api/lancamento", {"linha": "padaria 12 lazer 25/10/26"})
        self.assertEqual(st, 200, r)
        l, mes = self._lancamento(r["id"])
        self.assertEqual(l["meio"], "conta")
        self.assertEqual(mes["rotulo"], "Out-26")

    def test_linha_sem_data_cai_no_mes_selecionado_conforme_o_meio(self):
        # O painel encaixa a data de hoje no mês que está aberto. O encaixe tem
        # que usar o período do meio certo, senão o gasto escapa do mês: com
        # hoje antes de Out-26, o período do cartão começa em 19/09, que na
        # conta ainda é Set-26.
        for hoje in (date(2026, 9, 5), date(2026, 12, 8)):
            with mock.patch("gastos.parser.date") as d:
                d.today.return_value = hoje
                d.side_effect = lambda *a, **k: date(*a, **k)
                for meio, linha in (("cartao", "loja 30 lazer cartao"), ("conta", "pix 30 lazer")):
                    st, r = self._post("/api/lancamento", {"linha": linha, "mes": "Out-26"})
                    self.assertEqual(st, 200, r)
                    l, mes = self._lancamento(r["id"])
                    self.assertEqual((l["meio"], mes["rotulo"]), (meio, "Out-26"), f"hoje={hoje}")

    def test_linha_incompleta_responde_400(self):
        st, r = self._post("/api/lancamento", {"linha": "padaria lazer"})
        self.assertEqual(st, 400)
        self.assertFalse(r["ok"])
        self.assertIn("valor", r["erro"])

    # -------------------------------------------------------- mês novo

    def test_cria_mes_com_recebimento_fixo(self):
        st, r = self._post("/api/mes", {"rotulo": "dezembro-2026", "recebimento": "2000"})
        self.assertEqual(st, 200, r)
        self.assertEqual(r["estado"]["mes"]["rotulo"], "Dez-26")
        with db.sessao() as con:
            mes = db.obter_mes(con, "Dez-26")
        self.assertEqual((mes["recebimento_cents"], mes["recebimento_manual"]), (200000, 1))

    def test_mes_sem_recebimento_herda(self):
        st, r = self._post("/api/mes", {"rotulo": "Dez-26", "recebimento": ""})
        self.assertEqual(st, 200, r)
        with db.sessao() as con:
            mes = db.obter_mes(con, "Dez-26")
        self.assertEqual((mes["recebimento_cents"], mes["recebimento_manual"]), (100000, 0))

    def test_mes_existente_responde_400(self):
        st, r = self._post("/api/mes", {"rotulo": "Out-26"})
        self.assertEqual(st, 400)
        self.assertIn("já existe", r["erro"])


if __name__ == "__main__":
    unittest.main()
