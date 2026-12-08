"""Relatório de evolução: períodos comparados, sentido de cada indicador e
grupos essenciais sem julgamento. Dados inventados."""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from gastos import db, relatorio  # noqa: E402

HOJE = date(2026, 12, 8)
# rótulo -> (dia dentro do mês, nome, categoria, grupo, reais)
MESES = ["Jun-26", "Jul-26", "Ago-26", "Set-26", "Out-26", "Nov-26", "Dez-26"]


class Relatorio(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.con = db.conectar(Path(self.tmp.name) / "t.db")
        db.migrar(self.con)
        for i, rot in enumerate(MESES):
            m = db.garantir_mes_por_rotulo(self.con, rot)
            self.con.execute("UPDATE ciclo SET recebimento_cents = 200000 WHERE id = ?", (m["id"],))
            ini = date.fromisoformat(m["inicio"])
            antes = i < 3
            gastos = [("Restaurante", "lazer", "Comer fora", 400 if antes else 100),
                      ("Mercado Bom", "lazer", "Mercado", 300 if antes else 150),
                      ("CDB", "investimento", "Investimento", 100 if antes else 300)]
            if not antes:
                gastos.append(("Agência Nova", "lazer", "Viagem", 200))
            if antes:
                gastos.append(("Loja Velha", "lazer", "Compras", 80))
            for nome, cat, grupo, reais in gastos:
                lid = db.inserir_lancamento(self.con, ini + timedelta(days=2), nome, cat, reais * 100,
                                            meio="cartao")
                self.con.execute("UPDATE lancamento SET grupo = ? WHERE id = ?", (grupo, lid))
        self.con.commit()
        self.rel = relatorio.gerar(self.con, HOJE)

    def tearDown(self):
        self.con.close()
        self.tmp.cleanup()

    def test_compara_os_ultimos_fechados_e_deixa_o_aberto_de_fora(self):
        self.assertEqual(self.rel["recente"], ["Set-26", "Out-26", "Nov-26"])
        self.assertEqual(self.rel["anterior"], ["Jun-26", "Jul-26", "Ago-26"])
        self.assertTrue(self.rel["serie"][-1]["parcial"])
        self.assertEqual(self.rel["ritmo"]["rotulo"], "Dez-26")

    def test_sentido_dos_indicadores(self):
        ind = {i["id"]: i for i in self.rel["indicadores"]}
        self.assertEqual(ind["consumo"]["anterior"], 78000)   # 400 + 300 + 80
        self.assertEqual(ind["consumo"]["recente"], 45000)    # 100 + 150 + 200
        self.assertEqual(ind["consumo"]["direcao"], "melhorou")
        self.assertEqual(ind["investido"]["direcao"], "melhorou")
        self.assertEqual(ind["sobra"]["direcao"], "melhorou")

    def test_grupo_essencial_nao_vira_melhora(self):
        g = {x["grupo"]: x for x in self.rel["grupos"]}
        self.assertEqual(g["Comer fora"]["direcao"], "melhorou")
        self.assertEqual(g["Mercado"]["direcao"], "menos")
        self.assertEqual(g["Viagem"]["direcao"], "novo")
        tipos = {d["texto"].split(" ")[0]: d["tipo"] for d in self.rel["destaques"]}
        self.assertEqual(tipos["Mercado"], "neutro")
        self.assertEqual(tipos["Comer"], "bom")
        self.assertNotIn("Investimento", g)   # investimento não é consumo

    def test_lugares_novos_e_que_sumiram(self):
        self.assertEqual([x["nome"] for x in self.rel["lugares"]["novos"]], ["Agência Nova"])
        self.assertEqual([x["nome"] for x in self.rel["lugares"]["sumiram"]], ["Loja Velha"])

    def test_parcela_conta_como_o_mesmo_lugar(self):
        self.assertEqual(relatorio._lugar("Mlp *Kabum-Kabum 3/4"), "Mlp *Kabum-Kabum")
        self.assertEqual(relatorio._lugar("Monitor - Parcela 2/6"), "Monitor")


if __name__ == "__main__":
    unittest.main()
