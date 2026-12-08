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

from gastos import csv_import, ciclo, db, juros, money, ods_export, ods_import  # noqa: E402
from gastos.parser import mapa_categorias, parse_linha  # noqa: E402
import gerar_fixture  # noqa: E402

# Planilha sintética, não a pessoal: os testes não versionam dados financeiros
# reais. O fixture reproduz de propósito o desalinhamento de colunas entre
# linhas que quebrou a primeira versão do importador.
PLANILHA = gerar_fixture.DESTINO
ROTULO = gerar_fixture.ROTULO
ESPERADO, TOTAL = gerar_fixture.totais()
RECEBIMENTO = 200000

FIXTURES = Path(__file__).resolve().parent / "fixtures"
EXTRATO_INTER = FIXTURES / "extrato_inter.csv"
EXTRATO_NUBANK = FIXTURES / "extrato_nubank.csv"


def setUpModule():
    if not PLANILHA.exists():
        gerar_fixture.gerar()


class TestMoney(unittest.TestCase):
    def test_parse_formatos_do_dia_a_dia(self):
        casos = {
            "23,45": 2345, "R$ 1.200,50": 120050, "1200.50": 120050,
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
        l = self.p("lanchonete 23,45 lazer")
        self.assertEqual((l.nome, l.valor_cents, l.categoria_id), ("lanchonete", 2345, "lazer"))

    def test_ordem_dos_tokens_e_livre(self):
        a = self.p("lazer 23,45 lanchonete")
        b = self.p("lanchonete 23,45 lazer")
        self.assertEqual((a.nome, a.valor_cents, a.categoria_id),
                         (b.nome, b.valor_cents, b.categoria_id))

    def test_simbolo_de_moeda_nao_vira_nome(self):
        self.assertEqual(self.p("R$ 1.200,50 aluguel lazer").nome, "aluguel")

    def test_categoria_com_acento_e_apelido(self):
        self.assertEqual(self.p("cantina 17 educação").categoria_id, "educacao")
        self.assertEqual(self.p("cantina 17 educacao").categoria_id, "educacao")
        self.assertEqual(self.p("aporte 100 inv").categoria_id, "investimento")

    def test_iof_explicito(self):
        l = self.p("jogo indie 54,32 jogos +1,90")
        self.assertEqual((l.valor_cents, l.iof_cents), (5432, 190))

    def test_datas(self):
        self.assertEqual(self.p("x 10 lazer 12/08").data, date(2026, 8, 12))
        self.assertEqual(self.p("x 10 lazer ontem").data, date(2026, 8, 17))
        self.assertEqual(self.p("x 10 lazer").data, self.hoje)

    def test_categoria_inferida_do_historico(self):
        l = self.p("padaria central 12,34", sugerir=lambda n: "lazer" if "padaria" in n else None)
        self.assertEqual(l.categoria_id, "lazer")
        self.assertTrue(l.inferida)

    def test_incompleto_e_sinalizado(self):
        self.assertFalse(self.p("so um nome").completo)


class TestJuros(unittest.TestCase):
    def test_parcelamento_sem_juros_da_taxa_zero(self):
        self.assertEqual(juros.taxa_implicita(1100.00, 110.00, 10), 0.0)

    def test_taxa_implicita_com_juros(self):
        self.assertAlmostEqual(juros.taxa_implicita(10000, 900, 12), 0.012043, places=5)

    def test_sem_juros_compensa_parcelar(self):
        _, melhor = juros.comparar(1100.00, [{"nome": "x", "pmt": 110.00, "n_meses": 10}], 0.139)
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

    def test_taxa_real_fica_abaixo_da_nominal_com_inflacao_positiva(self):
        real = juros.taxa_real_anual(0.139, 0.005)  # 13,9% a.a., IPCA 0,5% a.m.
        self.assertLess(real, 0.139)
        self.assertGreater(real, 0.0)

    def test_projecao_de_investimento_cresce_com_o_tempo_e_real_fica_abaixo_do_nominal(self):
        proj = juros.projetar_investimento(1000.0, 0.139, 0.005, horizontes=[6, 12])
        self.assertEqual([p["meses"] for p in proj], [6, 12])
        self.assertGreater(proj[1]["nominal"], proj[0]["nominal"])
        self.assertLess(proj[0]["real"], proj[0]["nominal"])

    def test_projecao_sem_ipca_nao_traz_a_chave_real(self):
        proj = juros.projetar_investimento(1000.0, 0.139, None, horizontes=[6])
        self.assertNotIn("real", proj[0])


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
            c = db.obter_mes(con, ROTULO)
            self.assertIsNotNone(c)
            por_cat = {r["id"]: r["gasto_cents"] for r in db.resumo_categorias(con, c["id"])}
            self.assertEqual(por_cat, ESPERADO)
            self.assertEqual(db.totais_mes(con, c["id"])["total_cents"], TOTAL)

    def test_periodo_e_recebimento(self):
        with db.sessao(self.caminho) as con:
            ods_import.importar(con, PLANILHA)
            c = db.obter_mes(con, ROTULO)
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
            c = db.obter_mes(con, ROTULO)
            self.assertEqual(db.totais_mes(con, c["id"])["total_cents"], TOTAL)

    def test_round_trip_ods(self):
        """Exportar e reimportar preserva tudo."""
        with db.sessao(self.caminho) as con:
            ods_import.importar(con, PLANILHA)
            saida = ods_export.exportar(con, Path(self.tmp.name) / "saida.ods")

        outro = Path(self.tmp.name) / "b.db"
        with db.sessao(outro) as con:
            ods_import.importar(con, saida)
            c = db.obter_mes(con, ROTULO)
            self.assertEqual(db.totais_mes(con, c["id"])["total_cents"], TOTAL)
            por_cat = {r["id"]: r["gasto_cents"] for r in db.resumo_categorias(con, c["id"])}
            self.assertEqual(por_cat, ESPERADO)


class TestImportacaoCsv(unittest.TestCase):
    """Extrato bancário (Inter, Nubank) importado direto pra dentro do mês."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.caminho = Path(self.tmp.name) / "t.db"

    def tearDown(self):
        self.tmp.cleanup()

    def test_detecta_formato_inter(self):
        formato, movimentos = csv_import.ler_csv(EXTRATO_INTER)
        self.assertEqual(formato, "inter")
        self.assertEqual(len(movimentos), 6)

    def test_detecta_formato_nubank(self):
        formato, movimentos = csv_import.ler_csv(EXTRATO_NUBANK)
        self.assertEqual(formato, "nubank")
        self.assertEqual(len(movimentos), 4)

    def test_pdf_inter_le_gasto_e_ignora_pix_para_nubank(self):
        texto = (
            ' 15 de Março de 2026 Saldo do dia: R$ 100,00   Valor   Saldo por transação\n'
            ' Compra no debito: "No estabelecimento loja teste"   -R$ 9,00   R$ 400,00\n'
            ' Pix enviado: "Cp :18236120-Titular Teste"   -R$ 300,00   R$ 100,00\n'
            ' Resgate: "CDB BANCO EXEMPLO S A"   R$ 50,00   R$ 150,00\n'
        )
        movs = csv_import._ler_inter_pdf(texto)
        self.assertEqual(len(movs), 3)
        self.assertEqual(movs[0].nome, "Loja Teste")
        self.assertEqual(movs[0].valor_cents, -900)
        gastos, ign = csv_import.extrair_gastos(movs)
        self.assertEqual([g.nome for g in gastos], ["Loja Teste"])
        self.assertEqual(ign, {"entradas": 1, "fatura": 1})

    def test_formato_desconhecido_e_rejeitado(self):
        ruim = Path(self.tmp.name) / "lixo.csv"
        ruim.write_text("coluna_a,coluna_b\n1,2\n", encoding="utf-8")
        with self.assertRaises(csv_import.FormatoDesconhecido):
            csv_import.ler_csv(ruim)

    def test_entradas_e_fatura_sao_ignoradas_aplicacao_vira_investimento(self):
        with db.sessao(self.caminho) as con:
            rel = csv_import.importar(con, EXTRATO_INTER)
            self.assertEqual(rel.lidos, 6)
            self.assertEqual(rel.ignorados_entrada, 1)   # Pix recebido
            self.assertEqual(rel.ignorados_fatura, 1)    # Pagamento de fatura
            self.assertEqual(rel.inseridos, 1)           # só a Aplicação tem categoria certa
            self.assertEqual(len(rel.sem_categoria), 3)  # padaria, pix enviado, mercado

            # Consulta direta: os movimentos caem em meses diferentes (Jul-26
            # e Ago-26), então não dá pra usar mes_atual() aqui.
            lancs = con.execute("SELECT * FROM lancamento").fetchall()
            self.assertEqual(len(lancs), 1)
            self.assertEqual(lancs[0]["categoria_id"], "investimento")
            self.assertEqual(lancs[0]["valor_cents"], 20000)  # sempre positivo, sinal do extrato descartado
            self.assertEqual(lancs[0]["origem"], "extrato")

    def test_reimportar_nao_duplica_o_que_ja_foi_lancado(self):
        with db.sessao(self.caminho) as con:
            csv_import.importar(con, EXTRATO_INTER)
            rel2 = csv_import.importar(con, EXTRATO_INTER)
            self.assertEqual(rel2.inseridos, 0)
            self.assertEqual(rel2.duplicados, 1)  # a Aplicação, já lançada da vez anterior

            total = con.execute("SELECT COUNT(*) n FROM lancamento").fetchone()["n"]
            self.assertEqual(total, 1)

    def _extrato(self, *linhas):
        arq = Path(self.tmp.name) / "e.csv"
        arq.write_text("Data Lançamento;Histórico;Descrição;Valor;Saldo\n" + "".join(
            f"{d};Compra no débito;{nome};-{valor};0,00\n" for d, nome, valor in linhas), encoding="utf-8")
        return arq

    def _todos(self, con):
        return [tuple(r) for r in con.execute("SELECT * FROM lancamento ORDER BY id")]

    def test_mesma_data_e_valor_com_outro_nome_e_repetido(self):
        arq = self._extrato(("05/11/2026", "Bar Do Zé        Cidade    Bra", "13,00"))
        with db.sessao(self.caminho) as con:
            db.inserir_lancamento(con, date(2026, 11, 5), "bar", "lazer", 1300)
            antes = self._todos(con)
            rel = csv_import.importar(con, arq)
            self.assertEqual((rel.inseridos, rel.duplicados), (0, 1))
            self.assertEqual(self._todos(con), antes)

    def test_casamento_e_um_para_um(self):
        arq = self._extrato(*[("05/11/2026", "Bar", "13,00")] * 3)
        with db.sessao(self.caminho) as con:
            db.inserir_lancamento(con, date(2026, 11, 5), "bar", "lazer", 1300)
            rel = csv_import.importar(con, arq)
            self.assertEqual((rel.inseridos, rel.duplicados), (2, 1))
            rel2 = csv_import.importar(con, arq)
            self.assertEqual((rel2.inseridos, rel2.duplicados), (0, 3))

    def test_nome_igual_tem_preferencia_no_casamento(self):
        arq = self._extrato(("05/11/2026", "Padaria", "20,00"), ("05/11/2026", "Cinema", "20,00"))
        with db.sessao(self.caminho) as con:
            db.inserir_lancamento(con, date(2026, 11, 5), "Cinema", "lazer", 2000)
            rel = csv_import.importar(con, arq)
            self.assertEqual([i["nome"] for i in rel.sem_categoria], ["Padaria"])

    def test_linhas_iguais_podem_ser_ignoradas_uma_a_uma(self):
        arq = self._extrato(*[("05/11/2026", "Bar", "13,00")] * 2)
        with db.sessao(self.caminho) as con:
            db.inserir_lancamento(con, date(2026, 11, 1), "Bar", "lazer", 500)
            rel = csv_import.importar(con, arq)
            con.rollback()
            chaves = [i["chave"] for i in rel.novos]
            self.assertEqual(len(set(chaves)), 2)

    def test_extrato_de_outro_meio_nao_conta_como_repetido(self):
        arq = self._extrato(("05/11/2026", "Bar", "13,00"))
        with db.sessao(self.caminho) as con:
            db.inserir_lancamento(con, date(2026, 11, 5), "Bar", "lazer", 1300,
                                  origem="extrato", meio="cartao")
            self.assertEqual(csv_import.importar(con, arq).inseridos, 1)

    def test_categoria_e_sugerida_pelo_historico(self):
        with db.sessao(self.caminho) as con:
            hoje = date.today()
            db.inserir_lancamento(con, hoje, "Mercado Teste", "lazer", 1000)
            rel = csv_import.importar(con, EXTRATO_INTER)
            # "Mercado Teste ... Bra" agora casa por palavra com o histórico.
            self.assertEqual(len(rel.sem_categoria), 2)

            importado = con.execute(
                "SELECT categoria_id FROM lancamento WHERE origem = 'extrato' AND nome LIKE 'Mercado Teste%'"
            ).fetchone()
            self.assertEqual(importado["categoria_id"], "lazer")

    def test_nubank_ignora_entrada_e_fatura(self):
        with db.sessao(self.caminho) as con:
            rel = csv_import.importar(con, EXTRATO_NUBANK)
            self.assertEqual(rel.lidos, 4)
            self.assertEqual(rel.ignorados_entrada, 1)
            self.assertEqual(rel.ignorados_fatura, 1)
            self.assertEqual(rel.inseridos, 0)
            self.assertEqual(len(rel.sem_categoria), 2)


class TestBanco(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.caminho = Path(self.tmp.name) / "t.db"

    def tearDown(self):
        self.tmp.cleanup()

    def test_categoria_sem_lancamento_aparece_zerada(self):
        with db.sessao(self.caminho) as con:
            db.criar_mes(con, "Ago-26", 120000, date(2026, 7, 18), date(2026, 8, 18))
            c = db.obter_mes(con, "Ago-26")
            resumo = db.resumo_categorias(con, c["id"])
            self.assertEqual(len(resumo), 5)
            self.assertTrue(all(r["gasto_cents"] == 0 for r in resumo))

    def test_estado_por_faixa_de_orcamento(self):
        with db.sessao(self.caminho) as con:
            db.criar_mes(con, "Ago-26", 100000, date(2026, 7, 18), date(2026, 8, 18))
            c = db.obter_mes(con, "Ago-26")
            # lazer é 35% de 1000,00 = 350,00; educação é 15% = 150,00
            db.inserir_lancamento(con, date(2026, 8, 1), "a", "lazer", 60000)  # 171%
            db.inserir_lancamento(con, date(2026, 8, 1), "b", "educacao", 3000)  # 20%
            estados = {r["id"]: r["estado"] for r in db.resumo_categorias(con, c["id"])}
            self.assertEqual(estados["lazer"], "crit")
            self.assertEqual(estados["educacao"], "good")

    def test_lancamento_cria_o_mes_que_falta(self):
        with db.sessao(self.caminho) as con:
            db.inserir_lancamento(con, date(2026, 9, 5), "x", "lazer", 1000)
            self.assertIsNotNone(db.obter_mes(con, "Set-26"))

    def test_mes_criado_implicitamente_ja_lanca_assinaturas(self):
        """gastos add batendo num mês inédito não pode criar o mês sem as
        recorrentes — foi o que aconteceu de verdade e escondeu assinaturas
        do total do mês."""
        with db.sessao(self.caminho) as con:
            db.upsert_assinatura(con, "Streaming", 2990, 105)
            db.inserir_lancamento(con, date(2026, 9, 5), "x", "lazer", 1000)
            c = db.obter_mes(con, "Set-26")
            assinaturas = [
                r for r in db.listar_lancamentos(con, c["id"]) if r["origem"] == "assinatura"
            ]
            self.assertEqual(len(assinaturas), 1)
            self.assertEqual(assinaturas[0]["valor_cents"], 2990)

    def test_remover_mes_apaga_lancamentos_e_orcamento_junto(self):
        with db.sessao(self.caminho) as con:
            mid = db.criar_mes(con, "Jul-26", 300000, date(2026, 6, 19), date(2026, 7, 18))
            db.inserir_lancamento(con, date(2026, 7, 5), "x", "lazer", 1000)
            self.assertTrue(db.remover_mes(con, mid))
            self.assertIsNone(db.obter_mes(con, "Jul-26"))
            self.assertEqual(con.execute("SELECT COUNT(*) n FROM lancamento").fetchone()["n"], 0)
            self.assertEqual(con.execute("SELECT COUNT(*) n FROM orcamento").fetchone()["n"], 0)

    def test_remover_mes_travado_por_parcelamento_nao_apaga_nada(self):
        with db.sessao(self.caminho) as con:
            db.criar_mes(con, "Jul-26", 300000, date(2026, 6, 19), date(2026, 7, 18))
            db.registrar_parcelamento(
                con, "Notebook", 10000, 3, "lazer", data_compra=date(2026, 7, 5))
            c = db.obter_mes(con, "Jul-26")
            with self.assertRaises(ValueError):
                db.remover_mes(con, c["id"])
            self.assertIsNotNone(db.obter_mes(con, "Jul-26"))
            self.assertEqual(con.execute("SELECT COUNT(*) n FROM lancamento").fetchone()["n"], 1)

    def test_saldo_investido_soma_aportes_e_desconta_resgates(self):
        with db.sessao(self.caminho) as con:
            hoje = date.today()
            db.inserir_lancamento(con, hoje, "poupança", "investimento", 50000)
            self.assertEqual(db.saldo_investido(con), 50000)

            jogo_id = db.inserir_lancamento(con, hoje, "jogo", "lazer", 6800)
            db.registrar_resgate(con, 6800, "jogo", jogo_id)
            self.assertEqual(db.saldo_investido(con), 43200)

    def test_resgate_nao_mexe_no_lancamento_nem_no_orcamento(self):
        """O resgate só documenta a origem do dinheiro — o gasto original
        continua contando no mês normalmente, por decisão explícita."""
        with db.sessao(self.caminho) as con:
            hoje = date.today()
            jogo_id = db.inserir_lancamento(con, hoje, "jogo", "lazer", 6800)
            db.registrar_resgate(con, 6800, "jogo", jogo_id)

            c = db.mes_atual(con)
            lanc = con.execute("SELECT * FROM lancamento WHERE id=?", (jogo_id,)).fetchone()
            self.assertEqual(lanc["categoria_id"], "lazer")
            self.assertEqual(lanc["valor_cents"], 6800)

            resumo = {r["id"]: r["gasto_cents"] for r in db.resumo_categorias(con, c["id"])}
            self.assertEqual(resumo["lazer"], 6800)

    def test_listar_resgates_traz_o_nome_do_lancamento_associado(self):
        with db.sessao(self.caminho) as con:
            jogo_id = db.inserir_lancamento(con, date.today(), "jogo", "lazer", 6800)
            db.registrar_resgate(con, 6800, "jogo", jogo_id)
            resgates = db.listar_resgates(con)
            self.assertEqual(len(resgates), 1)
            self.assertEqual(resgates[0]["lancamento_nome"], "jogo")

    def test_assinaturas_nao_duplicam(self):
        with db.sessao(self.caminho) as con:
            db.upsert_assinatura(con, "Serviço A", 5000, 150)
            cid = db.criar_mes(con, "Set-26", 120000)
            self.assertEqual(len(db.lancar_assinaturas(con, cid, date(2026, 8, 19))), 1)
            self.assertEqual(len(db.lancar_assinaturas(con, cid, date(2026, 8, 19))), 0)

    def test_sugestao_por_palavra_parcial(self):
        with db.sessao(self.caminho) as con:
            db.inserir_lancamento(con, date(2026, 8, 1), "padaria", "lazer", 600)
            self.assertEqual(db.sugerir_categoria(con, "padaria central"), "lazer")
            self.assertIsNone(db.sugerir_categoria(con, "coisa inedita"))

    def test_editar_data_move_o_lancamento_de_mes(self):
        with db.sessao(self.caminho) as con:
            lid = db.inserir_lancamento(con, date(2026, 8, 10), "padaria", "lazer", 600)
            antes = db.mes_do_lancamento(con, lid)["rotulo"]
            db.atualizar_lancamento(con, lid, "padaria", "lazer", 600, date(2026, 9, 10))
            data = con.execute("SELECT data FROM lancamento WHERE id = ?", (lid,)).fetchone()["data"]
            self.assertEqual(data, "2026-09-10")
            self.assertNotEqual(db.mes_do_lancamento(con, lid)["rotulo"], antes)

    def test_parcelamento_lanca_primeira_parcela_na_hora(self):
        with db.sessao(self.caminho) as con:
            db.criar_mes(con, "Jul-26", 300000, date(2026, 6, 19), date(2026, 7, 18))
            db.registrar_parcelamento(
                con, "Notebook", 45000, 12, "lazer", data_compra=date(2026, 6, 20))
            c = db.obter_mes(con, "Jul-26")
            lancs = db.listar_lancamentos(con, c["id"])
            self.assertEqual(len(lancs), 1)
            self.assertEqual(lancs[0]["parcela_num"], 1)

    def test_parcelamento_investida_deposita_o_total_e_resgata_a_primeira_parcela(self):
        with db.sessao(self.caminho) as con:
            db.criar_mes(con, "Jul-26", 300000, date(2026, 6, 19), date(2026, 7, 18))
            db.registrar_parcelamento(
                con, "jogo", 1313, 3, "jogos", data_compra=date(2026, 7, 5), investida=True)

            aportes = con.execute(
                "SELECT SUM(valor_cents) v FROM lancamento WHERE categoria_id='investimento'"
            ).fetchone()["v"]
            self.assertEqual(aportes, 1313 * 3)  # depositou o total das 3 parcelas de uma vez

            parcela = con.execute(
                "SELECT * FROM lancamento WHERE categoria_id='jogos'"
            ).fetchone()
            self.assertEqual(parcela["valor_cents"], 1313)  # a parcela continua no valor dela

            self.assertEqual(db.saldo_investido(con), 1313 * 2)  # só a 1ª parcela já foi resgatada
            resgates = db.listar_resgates(con)
            self.assertEqual(len(resgates), 1)
            self.assertEqual(resgates[0]["lancamento_id"], parcela["id"])

    def test_parcelamento_investida_resgata_sozinha_a_cada_mes_novo(self):
        with db.sessao(self.caminho) as con:
            db.criar_mes(con, "Jul-26", 300000, date(2026, 6, 19), date(2026, 7, 18))
            db.registrar_parcelamento(
                con, "jogo", 1313, 3, "jogos", data_compra=date(2026, 7, 5), investida=True)

            cid = db.criar_mes(con, "Ago-26", 300000, date(2026, 7, 19), date(2026, 8, 18))
            db.lancar_parcelamentos(con, cid, date(2026, 7, 19))
            self.assertEqual(db.saldo_investido(con), 1313)  # 2ª parcela também já saiu sozinha
            self.assertEqual(len(db.listar_resgates(con)), 2)

    def test_parcelamento_nao_duplica_e_para_sozinho(self):
        with db.sessao(self.caminho) as con:
            db.criar_mes(con, "Jul-26", 300000, date(2026, 6, 19), date(2026, 7, 18))
            db.registrar_parcelamento(
                con, "Fone", 10000, 2, "lazer", data_compra=date(2026, 6, 20))
            cid = db.criar_mes(con, "Ago-26", 300000, date(2026, 7, 19), date(2026, 8, 18))

            # primeira chamada materializa a parcela 2 (última); a segunda não duplica
            self.assertEqual(len(db.lancar_parcelamentos(con, cid, date(2026, 7, 19))), 1)
            self.assertEqual(len(db.lancar_parcelamentos(con, cid, date(2026, 7, 19))), 0)

            parc = db.listar_parcelamentos(con, so_ativos=False)[0]
            self.assertEqual(parc["ativo"], 0)
            self.assertEqual(parc["parcelas_lancadas"], 2)

            # mês seguinte não lança mais nada — o parcelamento já terminou
            cid3 = db.criar_mes(con, "Set-26", 300000, date(2026, 8, 19), date(2026, 9, 18))
            self.assertEqual(db.lancar_parcelamentos(con, cid3, date(2026, 8, 19)), [])

    def test_parcelamento_retroativo_preenche_meses_ja_existentes(self):
        with db.sessao(self.caminho) as con:
            db.criar_mes(con, "Jun-26", 300000, date(2026, 5, 19), date(2026, 6, 18))
            db.criar_mes(con, "Jul-26", 300000, date(2026, 6, 19), date(2026, 7, 18))
            db.criar_mes(con, "Ago-26", 300000, date(2026, 7, 19), date(2026, 8, 18))

            # comprado em Jun-26 (retroativo), 4x — já estamos em Ago-26
            resultado = db.registrar_parcelamento(
                con, "Fone", 10000, 4, "lazer", data_compra=date(2026, 5, 25))
            self.assertEqual(resultado["parcelas_lancadas"], 3)
            self.assertEqual(resultado["meses"], ["Jun-26", "Jul-26", "Ago-26"])

            for rotulo in resultado["meses"]:
                c = db.obter_mes(con, rotulo)
                lancs = [l for l in db.listar_lancamentos(con, c["id"]) if l["nome"] == "Fone"]
                self.assertEqual(len(lancs), 1)

            parc = db.listar_parcelamentos(con, so_ativos=True)[0]
            self.assertEqual(parc["parcelas_lancadas"], 3)
            self.assertEqual(parc["ativo"], 1)  # falta a 4ª parcela

            # mês seguinte: a 4ª parcela sai sozinha e o parcelamento termina
            cid = db.criar_mes(con, "Set-26", 300000, date(2026, 8, 19), date(2026, 9, 18))
            self.assertEqual(len(db.lancar_parcelamentos(con, cid, date(2026, 8, 19))), 1)
            parc = db.listar_parcelamentos(con, so_ativos=False)[0]
            self.assertEqual(parc["ativo"], 0)

    def test_serie_diaria_cobre_o_mes_inteiro(self):
        with db.sessao(self.caminho) as con:
            db.criar_mes(con, "Ago-26", 120000, date(2026, 7, 18), date(2026, 8, 18))
            c = db.obter_mes(con, "Ago-26")
            db.inserir_lancamento(con, date(2026, 8, 1), "x", "lazer", 5000)
            serie = db.serie_diaria(con, c["id"])
            self.assertEqual(len(serie), 32)
            self.assertEqual(serie[-1]["acumulado_cents"], 5000)
            self.assertEqual(serie[0]["acumulado_cents"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
