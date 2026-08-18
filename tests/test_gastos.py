"""Testes do núcleo.

unittest da stdlib, para o projeto continuar sem dependências. O teste que mais
importa é o de reconciliação: a importação da planilha tem que bater com o
total dela até o centavo, senão a migração perdeu dinheiro pelo caminho.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))

from gastos import ciclo, db, juros, money, ods_export, ods_import  # noqa: E402
from gastos.parser import mapa_categorias, parse_linha  # noqa: E402
import gerar_fixture  # noqa: E402

# Planilha sintética, não a pessoal: os testes não versionam dados financeiros
# reais. O fixture reproduz de propósito o desalinhamento de colunas entre
# linhas que quebrou a primeira versão do importador.
PLANILHA = gerar_fixture.DESTINO
ROTULO = gerar_fixture.ROTULO
ESPERADO, TOTAL = gerar_fixture.totais()
RECEBIMENTO = 200000


def setUpModule():
    if not PLANILHA.exists():
        gerar_fixture.gerar()


class TestMoney(unittest.TestCase):
    def test_parse_formatos_do_dia_a_dia(self):
        casos = {
            "40,69": 4069, "R$ 1.200,50": 120050, "1200.50": 120050,
            "40": 4000, "1.200": 120000, "0,59": 59, "R$0,01": 1,
        }
        for texto, cents in casos.items():
            with self.subTest(texto=texto):
                self.assertEqual(money.parse(texto), cents)

    def test_parse_rejeita_lixo(self):
        for ruim in ("", "abc", "R$"):
            with self.subTest(v=ruim), self.assertRaises(ValueError):
                money.parse(ruim)

    def test_fmt_padrao_brasileiro(self):
        self.assertEqual(money.fmt(1234567), "R$ 12.345,67")
        self.assertEqual(money.fmt(59), "R$ 0,59")
        self.assertEqual(money.fmt(0), "R$ 0,00")
        self.assertEqual(money.fmt(-2500), "R$ -25,00")

    def test_sem_erro_de_ponto_flutuante(self):
        """Somar centavos não pode derivar, que é o motivo de não usar float."""
        total = sum(money.parse(v) for v in ["0,10"] * 10)
        self.assertEqual(total, 100)


class TestCiclo(unittest.TestCase):
    def test_compra_ate_o_fechamento_cai_na_fatura_do_mes(self):
        self.assertEqual(ciclo.rotulo_para_data(date(2026, 8, 18)), "Ago-26")
        self.assertEqual(ciclo.rotulo_para_data(date(2026, 8, 14)), "Ago-26")

    def test_compra_depois_do_fechamento_cai_na_proxima(self):
        self.assertEqual(ciclo.rotulo_para_data(date(2026, 8, 19)), "Set-26")

    def test_virada_de_ano(self):
        self.assertEqual(ciclo.rotulo_para_data(date(2026, 12, 31)), "Jan-27")
        self.assertEqual(ciclo.proximo_rotulo("Dez-26"), "Jan-27")

    def test_intervalo_canonico_nao_sobrepoe(self):
        _, fim_ago = ciclo.intervalo_canonico("Ago-26")
        ini_set, _ = ciclo.intervalo_canonico("Set-26")
        self.assertLess(fim_ago, ini_set)

    def test_fevereiro_curto_nao_estoura(self):
        ini, fim = ciclo.intervalo_canonico("Mar-26")
        self.assertEqual(fim, date(2026, 3, 18))
        self.assertEqual(ini, date(2026, 2, 19))

    def test_carencia_maior_logo_apos_o_vencimento(self):
        apos = ciclo.dias_ate_primeira_parcela(26, 18, 25)
        dia1 = ciclo.dias_ate_primeira_parcela(1, 18, 25)
        self.assertGreater(apos, dia1)


class TestParser(unittest.TestCase):
    def setUp(self):
        cats = [{"id": i, "nome": n} for i, n in [
            ("lazer", "Lazer"), ("jogos", "Jogos"), ("educacao", "Educação"),
            ("assinaturas", "Assinaturas"), ("investimento", "Investimento")]]
        self.mapa = mapa_categorias(cats)
        self.hoje = date(2026, 8, 18)

    def p(self, linha, sugerir=None):
        return parse_linha(linha, self.mapa, sugerir, hoje=self.hoje)

    def test_linha_completa(self):
        l = self.p("ifood 40,69 lazer")
        self.assertEqual((l.nome, l.valor_cents, l.categoria_id), ("ifood", 4069, "lazer"))

    def test_ordem_dos_tokens_e_livre(self):
        a = self.p("lazer 40,69 ifood")
        b = self.p("ifood 40,69 lazer")
        self.assertEqual((a.nome, a.valor_cents, a.categoria_id),
                         (b.nome, b.valor_cents, b.categoria_id))

    def test_simbolo_de_moeda_nao_vira_nome(self):
        self.assertEqual(self.p("R$ 1.200,50 aluguel lazer").nome, "aluguel")

    def test_categoria_com_acento_e_apelido(self):
        self.assertEqual(self.p("cantina 26 educação").categoria_id, "educacao")
        self.assertEqual(self.p("cantina 26 educacao").categoria_id, "educacao")
        self.assertEqual(self.p("aporte 100 inv").categoria_id, "investimento")

    def test_iof_explicito(self):
        l = self.p("jogo gog 67,22 jogos +2,35")
        self.assertEqual((l.valor_cents, l.iof_cents), (6722, 235))

    def test_datas(self):
        self.assertEqual(self.p("x 10 lazer 12/08").data, date(2026, 8, 12))
        self.assertEqual(self.p("x 10 lazer ontem").data, date(2026, 8, 17))
        self.assertEqual(self.p("x 10 lazer").data, self.hoje)

    def test_categoria_inferida_do_historico(self):
        l = self.p("padaria avila 18,75", sugerir=lambda n: "lazer" if "padaria" in n else None)
        self.assertEqual(l.categoria_id, "lazer")
        self.assertTrue(l.inferida)

    def test_incompleto_e_sinalizado(self):
        self.assertFalse(self.p("so um nome").completo)


class TestJuros(unittest.TestCase):
    def test_parcelamento_sem_juros_da_taxa_zero(self):
        self.assertEqual(juros.taxa_implicita(5828.57, 529.87, 11), 0.0)

    def test_taxa_implicita_com_juros(self):
        self.assertAlmostEqual(juros.taxa_implicita(10000, 900, 12), 0.012043, places=5)

    def test_sem_juros_compensa_parcelar(self):
        _, melhor = juros.comparar(5828.57, [{"nome": "x", "pmt": 529.87, "n_meses": 11}], 0.139)
        self.assertNotEqual(melhor.nome, "À vista")
        self.assertGreater(melhor.saldo_final, 0)

    def test_juros_acima_do_cdi_nao_e_recomendado(self):
        """Mesmo com o float do cartão deixando o número positivo."""
        res, melhor = juros.comparar(10000, [{"nome": "x", "pmt": 900, "n_meses": 12}], 0.139)
        parceladas = [r for r in res if r.nome != "À vista"]
        self.assertTrue(all(not r.recomendado for r in parceladas))
        self.assertEqual(melhor.nome, "À vista")

    def test_saldo_negativo_e_preservado(self):
        hist, esgotou, _ = juros.simula_investimento(1000, 0.139, 12, 500)
        self.assertTrue(esgotou)
        self.assertLess(hist[-1][1], 0)


class TestImportacao(unittest.TestCase):
    """A migração não pode perder nem um centavo."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.caminho = Path(self.tmp.name) / "t.db"

    def tearDown(self):
        self.tmp.cleanup()

    def test_totais_batem_com_a_planilha(self):
        with db.sessao(self.caminho) as con:
            ods_import.importar(con, PLANILHA)
            c = db.obter_ciclo(con, ROTULO)
            self.assertIsNotNone(c)
            por_cat = {r["id"]: r["gasto_cents"] for r in db.resumo_categorias(con, c["id"])}
            self.assertEqual(por_cat, ESPERADO)
            self.assertEqual(db.totais_ciclo(con, c["id"])["total_cents"], TOTAL)

    def test_periodo_e_recebimento(self):
        with db.sessao(self.caminho) as con:
            ods_import.importar(con, PLANILHA)
            c = db.obter_ciclo(con, ROTULO)
            self.assertEqual((c["inicio"], c["fim"]), ("2024-04-18", "2024-05-18"))
            self.assertEqual(c["recebimento_cents"], RECEBIMENTO)

    def test_assinaturas_viram_cadastro(self):
        with db.sessao(self.caminho) as con:
            ods_import.importar(con, PLANILHA)
            subs = db.listar_assinaturas(con)
            self.assertEqual(len(subs), len(gerar_fixture.ASSINATURAS))
            esperado_v = sum(round(v * 100) for _n, v, _i in gerar_fixture.ASSINATURAS)
            esperado_i = sum(round(i * 100) for _n, _v, i in gerar_fixture.ASSINATURAS)
            self.assertEqual(sum(s["valor_cents"] for s in subs), esperado_v)
            self.assertEqual(sum(s["iof_cents"] for s in subs), esperado_i)

    def test_reimportar_sem_substituir_nao_duplica(self):
        with db.sessao(self.caminho) as con:
            ods_import.importar(con, PLANILHA)
            ods_import.importar(con, PLANILHA)
            c = db.obter_ciclo(con, ROTULO)
            self.assertEqual(db.totais_ciclo(con, c["id"])["total_cents"], TOTAL)

    def test_round_trip_ods(self):
        """Exportar e reimportar preserva tudo."""
        with db.sessao(self.caminho) as con:
            ods_import.importar(con, PLANILHA)
            saida = ods_export.exportar(con, Path(self.tmp.name) / "saida.ods")

        outro = Path(self.tmp.name) / "b.db"
        with db.sessao(outro) as con:
            ods_import.importar(con, saida)
            c = db.obter_ciclo(con, ROTULO)
            self.assertEqual(db.totais_ciclo(con, c["id"])["total_cents"], TOTAL)
            por_cat = {r["id"]: r["gasto_cents"] for r in db.resumo_categorias(con, c["id"])}
            self.assertEqual(por_cat, ESPERADO)


class TestBanco(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.caminho = Path(self.tmp.name) / "t.db"

    def tearDown(self):
        self.tmp.cleanup()

    def test_categoria_sem_lancamento_aparece_zerada(self):
        with db.sessao(self.caminho) as con:
            db.criar_ciclo(con, "Ago-26", 120000, date(2026, 7, 18), date(2026, 8, 18))
            c = db.obter_ciclo(con, "Ago-26")
            resumo = db.resumo_categorias(con, c["id"])
            self.assertEqual(len(resumo), 5)
            self.assertTrue(all(r["gasto_cents"] == 0 for r in resumo))

    def test_estado_por_faixa_de_orcamento(self):
        with db.sessao(self.caminho) as con:
            db.criar_ciclo(con, "Ago-26", 100000, date(2026, 7, 18), date(2026, 8, 18))
            c = db.obter_ciclo(con, "Ago-26")
            # lazer é 35% de 1000,00 = 350,00; educação é 15% = 150,00
            db.inserir_lancamento(con, date(2026, 8, 1), "a", "lazer", 60000)  # 171%
            db.inserir_lancamento(con, date(2026, 8, 1), "b", "educacao", 3000)  # 20%
            estados = {r["id"]: r["estado"] for r in db.resumo_categorias(con, c["id"])}
            self.assertEqual(estados["lazer"], "crit")
            self.assertEqual(estados["educacao"], "good")

    def test_lancamento_cria_o_ciclo_que_falta(self):
        with db.sessao(self.caminho) as con:
            db.inserir_lancamento(con, date(2026, 9, 5), "x", "lazer", 1000)
            self.assertIsNotNone(db.obter_ciclo(con, "Set-26"))

    def test_assinaturas_nao_duplicam(self):
        with db.sessao(self.caminho) as con:
            db.upsert_assinatura(con, "Serviço A", 5000, 150)
            cid = db.criar_ciclo(con, "Set-26", 120000)
            self.assertEqual(len(db.lancar_assinaturas(con, cid, date(2026, 8, 19))), 1)
            self.assertEqual(len(db.lancar_assinaturas(con, cid, date(2026, 8, 19))), 0)

    def test_sugestao_por_palavra_parcial(self):
        with db.sessao(self.caminho) as con:
            db.inserir_lancamento(con, date(2026, 8, 1), "padaria", "lazer", 600)
            self.assertEqual(db.sugerir_categoria(con, "padaria avila"), "lazer")
            self.assertIsNone(db.sugerir_categoria(con, "coisa inedita"))

    def test_parcelamento_lanca_primeira_parcela_na_hora(self):
        with db.sessao(self.caminho) as con:
            db.criar_ciclo(con, "Jul-26", 300000, date(2026, 6, 19), date(2026, 7, 18))
            db.registrar_parcelamento(
                con, "Notebook", 45000, 12, "lazer", data_compra=date(2026, 6, 20))
            c = db.obter_ciclo(con, "Jul-26")
            lancs = db.listar_lancamentos(con, c["id"])
            self.assertEqual(len(lancs), 1)
            self.assertEqual(lancs[0]["parcela_num"], 1)

    def test_parcelamento_nao_duplica_e_para_sozinho(self):
        with db.sessao(self.caminho) as con:
            db.criar_ciclo(con, "Jul-26", 300000, date(2026, 6, 19), date(2026, 7, 18))
            db.registrar_parcelamento(
                con, "Fone", 10000, 2, "lazer", data_compra=date(2026, 6, 20))
            cid = db.criar_ciclo(con, "Ago-26", 300000, date(2026, 7, 19), date(2026, 8, 18))

            # primeira chamada materializa a parcela 2 (última); a segunda não duplica
            self.assertEqual(len(db.lancar_parcelamentos(con, cid, date(2026, 7, 19))), 1)
            self.assertEqual(len(db.lancar_parcelamentos(con, cid, date(2026, 7, 19))), 0)

            parc = db.listar_parcelamentos(con, so_ativos=False)[0]
            self.assertEqual(parc["ativo"], 0)
            self.assertEqual(parc["parcelas_lancadas"], 2)

            # ciclo seguinte não lança mais nada — o parcelamento já terminou
            cid3 = db.criar_ciclo(con, "Set-26", 300000, date(2026, 8, 19), date(2026, 9, 18))
            self.assertEqual(db.lancar_parcelamentos(con, cid3, date(2026, 8, 19)), [])

    def test_parcelamento_retroativo_preenche_ciclos_ja_existentes(self):
        with db.sessao(self.caminho) as con:
            db.criar_ciclo(con, "Jun-26", 300000, date(2026, 5, 19), date(2026, 6, 18))
            db.criar_ciclo(con, "Jul-26", 300000, date(2026, 6, 19), date(2026, 7, 18))
            db.criar_ciclo(con, "Ago-26", 300000, date(2026, 7, 19), date(2026, 8, 18))

            # comprado em Jun-26 (retroativo), 4x — já estamos em Ago-26
            resultado = db.registrar_parcelamento(
                con, "Fone", 10000, 4, "lazer", data_compra=date(2026, 5, 25))
            self.assertEqual(resultado["parcelas_lancadas"], 3)
            self.assertEqual(resultado["ciclos"], ["Jun-26", "Jul-26", "Ago-26"])

            for rotulo in resultado["ciclos"]:
                c = db.obter_ciclo(con, rotulo)
                lancs = [l for l in db.listar_lancamentos(con, c["id"]) if l["nome"] == "Fone"]
                self.assertEqual(len(lancs), 1)

            parc = db.listar_parcelamentos(con, so_ativos=True)[0]
            self.assertEqual(parc["parcelas_lancadas"], 3)
            self.assertEqual(parc["ativo"], 1)  # falta a 4ª parcela

            # ciclo seguinte: a 4ª parcela sai sozinha e o parcelamento termina
            cid = db.criar_ciclo(con, "Set-26", 300000, date(2026, 8, 19), date(2026, 9, 18))
            self.assertEqual(len(db.lancar_parcelamentos(con, cid, date(2026, 8, 19))), 1)
            parc = db.listar_parcelamentos(con, so_ativos=False)[0]
            self.assertEqual(parc["ativo"], 0)

    def test_serie_diaria_cobre_o_ciclo_inteiro(self):
        with db.sessao(self.caminho) as con:
            db.criar_ciclo(con, "Ago-26", 120000, date(2026, 7, 18), date(2026, 8, 18))
            c = db.obter_ciclo(con, "Ago-26")
            db.inserir_lancamento(con, date(2026, 8, 1), "x", "lazer", 5000)
            serie = db.serie_diaria(con, c["id"])
            self.assertEqual(len(serie), 32)
            self.assertEqual(serie[-1]["acumulado_cents"], 5000)
            self.assertEqual(serie[0]["acumulado_cents"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
