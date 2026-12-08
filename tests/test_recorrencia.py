"""Assinaturas ainda não cadastradas, achadas pela repetição."""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from gastos import db, projecao, recorrencia  # noqa: E402

MESES = ("Jun-26", "Jul-26", "Ago-26", "Set-26", "Out-26", "Nov-26")
HOJE = date(2026, 11, 10)


class Recorrencia(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.con = db.conectar(Path(self._tmp.name) / "t.db")
        self.addCleanup(self.con.close)
        db.migrar(self.con)
        for r in MESES:
            db.criar_mes(self.con, r, 100000)

    def _em(self, rotulos, nome, valores, meio="cartao", cat="lazer", vezes=1):
        if isinstance(valores, int):
            valores = [valores] * len(rotulos)
        for r, v in zip(rotulos, valores):
            dia = date.fromisoformat(db.obter_mes(self.con, r)["inicio"])
            for _ in range(vezes):
                db.inserir_lancamento(self.con, dia.replace(day=25) if dia.day > 25 else dia,
                                      nome, cat, v, meio=meio)

    def _nomes(self):
        return [c.nome for c in recorrencia.detectar(self.con, HOJE)]

    def test_acha_a_cobranca_mensal_estavel(self):
        self._em(MESES[3:], "Musicfy Premium", [2190, 2190, 2290])   # câmbio: +4,6%
        cands = recorrencia.detectar(self.con, HOJE)
        self.assertEqual([c.nome for c in cands], ["Musicfy Premium"])
        self.assertEqual(cands[0].valor_cents, 2290)
        self.assertEqual(cands[0].meses, ["Set-26", "Out-26", "Nov-26"])

    def test_o_que_nao_e_candidata(self):
        self._em(MESES[4:], "Duas Vezes", 1000)                       # só 2 meses
        self._em(MESES, "Padaria Central", 1500, vezes=2)             # várias por mês
        self._em(MESES, "Loja Variavel", [1000, 3000, 1500, 2000, 1000, 1200])    # valor muda
        self._em(MESES, "Pix Mensal", 5000, meio="conta")             # conta
        self._em(MESES[:4], "Cancelada", 1990)                        # parou em Set-26
        self._em(("Ago-26", "Set-26", "Out-26"), "Sem Novembro", 1490)  # ainda não caiu: fica
        self._em(MESES, "Monitor 2/6", 9000)                          # parcela
        self._em(MESES, "Aporte", 10000, cat="investimento")
        db.upsert_assinatura(self.con, "Streamflix", 3990)
        self._em(MESES, "Streamflix Brasil", 3990)                    # casa com cadastrada
        self.assertEqual(self._nomes(), ["Sem Novembro"])

    def test_aceitar_cadastra_e_liga_os_lancamentos(self):
        self._em(MESES[3:], "Musicfy Premium", 2190, cat="assinaturas")
        c = recorrencia.detectar(self.con, HOJE)[0]
        aid = recorrencia.aceitar(self.con, c)
        a = self.con.execute("SELECT * FROM assinatura WHERE id = ?", (aid,)).fetchone()
        self.assertEqual((a["nome"], a["valor_cents"], a["categoria_id"]),
                         ("Musicfy Premium", 2190, "assinaturas"))
        ligados = self.con.execute("SELECT COUNT(*) FROM lancamento WHERE assinatura_id = ?",
                                   (aid,)).fetchone()[0]
        self.assertEqual(ligados, 3)
        self.assertEqual(self._nomes(), [])
        # o mês corrente já tem a cobrança: lançar as assinaturas não duplica
        nov = db.obter_mes(self.con, "Nov-26")
        self.assertEqual(db.lancar_assinaturas(self.con, nov["id"], date(2026, 10, 19)), [])
        # e a projeção passa a tratá-la como fixa
        p = projecao.projetar(self.con, nov, HOJE)
        self.assertEqual(p["categorias"]["assinaturas"]["projecao_cents"], 2190)


if __name__ == "__main__":
    unittest.main()
