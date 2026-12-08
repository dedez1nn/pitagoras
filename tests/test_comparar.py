"""Comparação Pluggy x Pitágoras. Dados inventados."""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from gastos import comparar, db  # noqa: E402
from gastos.pluggy import Conta, Leitura, Transacao  # noqa: E402


def _t(data, desc, reais, operacao=""):
    return Transacao(data=data, descricao=desc, valor_cents=round(reais * 100), status="POSTED",
                     operacao=operacao)


class Comparar(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.con = db.conectar(Path(self.tmp.name) / "t.db")
        db.migrar(self.con)
        lanc = lambda d, nome, cents, **kw: db.inserir_lancamento(self.con, date.fromisoformat(d), nome,
                                                                  "lazer", cents, **kw)
        lanc("2026-11-10", "Padaria", 1250, origem="extrato")                 # mesma data
        lanc("2026-11-14", "pizza", 4000, origem="extrato")                   # 2 dias depois
        lanc("2026-11-19", "Claude", 11447, iof_cents=400, origem="assinatura", meio="cartao")
        lanc("2026-11-19", "jogo", 1313, origem="parcelamento", meio="cartao")
        lanc("2026-11-30", "presente", 15690, origem="manual")                # registrado depois
        lanc("2026-11-21", "Pix pra mim", 1350, origem="extrato")             # contou o Pix como gasto
        lanc("2026-11-22", "só aqui", 999, origem="manual")
        self.con.commit()

    def tearDown(self):
        self.con.close()
        self.tmp.cleanup()

    def test_casa_por_regra_e_separa_o_que_nao_e_gasto(self):
        conta = Conta("Banco", "Conta corrente", "conta", 0, titular="Fulano De Tal Exemplo", transacoes=[
            _t("2026-11-10", "Padaria Modelo", -12.50),
            _t("2026-11-12", "Pizzaria", -40.00),
            _t("2026-11-05", "Pix enviado - Pix Marketplace", -156.90),
            _t("2026-11-20", "Pix enviado - Fulano De Tal Exemplo", -13.50),
            _t("2026-11-25", "Pix enviado - Fulano De Tal Exemplo", -500.00),
            _t("2026-11-26", "Aplicação - CDB", -100.00),
            _t("2026-11-27", "Mercado Novo", -30.00),
            _t("2026-11-27", "Pix recebido", 50.00),
        ])
        cartao = Conta("Banco", "Cartão Gold", "cartao", 0, transacoes=[
            _t("2026-12-03", "Anthropic* Claude Sub", -114.40),
            _t("2026-12-04", "IOF de compra internacional", -4.00),
            _t("2026-11-18", "Pag*Steam 2/3", -13.12),
        ])
        comp = comparar.comparar(Leitura("", "", [conta, cartao]), self.con,
                                 date(2026, 11, 1), date(2026, 12, 8))
        self.assertEqual(comp.casados, 6)
        self.assertEqual([i.descricao for i in comp.so_pluggy], ["Mercado Novo"])
        self.assertEqual([i.descricao for i in comp.so_pitagoras], ["só aqui"])
        self.assertEqual(sorted(i.tipo for i in comp.fora_da_conta), ["iof", "nao_gasto", "transferencia"])


if __name__ == "__main__":
    unittest.main()
