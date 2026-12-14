"""Sincronização com o Meu Pluggy: o que entra, o que fica de fora, o que é
reconhecido e que repetir não duplica. Dados inventados."""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from gastos import db, sincronizar  # noqa: E402
from gastos.pluggy import Conta, Leitura, Transacao  # noqa: E402

HOJE = date.today()
D = lambda n: (HOJE - timedelta(days=n)).isoformat()  # noqa: E731


def _t(id_, data, desc, reais, status="POSTED", operacao="", parcela=""):
    return Transacao(data=data, descricao=desc, valor_cents=round(reais * 100), status=status,
                     operacao=operacao, parcela=parcela, id=id_)


def _leitura():
    conta = Conta("Banco Teste", "Conta corrente", "conta", 0, titular="Fulano De Tal Exemplo", transacoes=[
        _t("c1", D(10), "Compra no débito - No estabelecimento PADARIA MODELO", -12.50),
        _t("c2", D(9), "Pix enviado - Fulano De Tal Exemplo", -300.00),          # para si mesmo
        _t("c3", D(8), "Pix recebido - Maria", 50.00),                           # entrada
        _t("c4", D(-5), "Boleto agendado", -99.00, status="PENDING"),            # futuro
        _t("c5", D(7), "Pix enviado - Mercado Novo", -30.00),
    ])
    cartao = Conta("Banco Teste", "Cartão Gold", "cartao", 0, transacoes=[
        _t("k1", D(12), "Anthropic* Claude Sub", -114.40),
        _t("k2", D(11), "IOF de compra internacional", -4.00),                    # da k1
        _t("k3", D(20), "Mlp *Loja-Loja 3/4", -70.71, parcela="3/4"),
        _t("k4", D(6), "MLP *LOJA-LOJA 3/4", -70.71, status="PENDING", parcela="3/4"),  # fantasma
        _t("k5", D(5), "Limite convertido em saldo", -29.16, operacao="OPERACOES_CREDITO_CONTRATADAS_CARTAO"),
        _t("k6", D(4), "Livraria Exemplo", -40.00),
        _t("k7", D(3), "Pagamento recebido", 300.00, operacao="PAGAMENTO_FATURA"),
    ])
    return Leitura(D(40), HOJE.isoformat(), [conta, cartao])


class NomeLimpo(unittest.TestCase):
    def test_tira_prefixo_do_banco_e_caixa_alta(self):
        self.assertEqual(sincronizar.nome_limpo("Compra no débito - No estabelecimento PADARIA AVENIDA"),
                         "Padaria Avenida")
        self.assertEqual(sincronizar.nome_limpo("Pix enviado - Ifoodcom Agencia"), "Ifoodcom Agencia")
        self.assertEqual(sincronizar.nome_limpo("Compra no débito - Mercearia Central Bra"), "Mercearia Central")
        self.assertEqual(sincronizar.nome_limpo("Livraria Exemplo"), "Livraria Exemplo")


class Fatura(unittest.TestCase):
    """O mês do cartão segue a fatura que o banco informa."""

    def test_vencimento_informado_manda(self):
        # dia 18 caiu na fatura que vence em 25/11 (Nubank), não na de outubro
        t = _t("x", "2026-10-18", "Pag*Steam 2/3", -12.66, parcela="2/3")
        t.fatura = "2026-11-25"
        self.assertEqual(sincronizar.rotulo_da_fatura(t), "Nov-26")

    def test_sem_vencimento_usa_o_fechamento(self):
        self.assertEqual(sincronizar.rotulo_da_fatura(_t("x", "2026-12-06", "Loja", -10.0)), "Dez-26")

    def test_parcela_futura_na_data_da_compra_vai_para_a_fatura_dela(self):
        t = _t("x", "2026-12-06", "Pag Steam", -47.49, parcela="2/2")
        t.compra = "2026-12-06"
        self.assertEqual(sincronizar.rotulo_da_fatura(t), "Jan-27")

    def test_fatura_aberta_e_a_seguinte_a_ultima(self):
        from gastos import pluggy
        fechada = _t("a", "2026-11-15", "Youtube", -16.90); fechada.fatura = "2026-11-25"
        aberta = _t("b", "2026-11-18", "Pag*Steam 3/3", -99.66)
        pluggy._completar_faturas([aberta, fechada])
        self.assertEqual(aberta.fatura, "2026-12-25")
        self.assertEqual(sincronizar.rotulo_da_fatura(aberta), "Dez-26")


class Sincronizar(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.con = db.conectar(Path(self.tmp.name) / "t.db")
        db.migrar(self.con)
        # histórico para as categorias dos novos (antes da assinatura: criar o
        # mês desses lançamentos lançaria a assinatura nele)
        db.inserir_lancamento(self.con, date.fromisoformat(D(60)), "Mercado Novo", "lazer", 1000)
        db.inserir_lancamento(self.con, date.fromisoformat(D(60)), "Livraria Exemplo", "educacao", 1000)
        # já lançados antes: a padaria (com outro nome) e a assinatura do Claude
        db.inserir_lancamento(self.con, date.fromisoformat(D(10)), "padaria", "lazer", 1250)
        a = db.upsert_assinatura(self.con, "Claude", 11447, 401)
        claude = db.inserir_lancamento(self.con, date.fromisoformat(D(14)), "Claude", "assinaturas", 11447,
                                       iof_cents=401, origem="assinatura", assinatura_id=a, meio="cartao")
        # o mês do cartão pode ter sido criado agora, com a assinatura lançada nele: fica só a do teste
        self.con.execute("DELETE FROM lancamento WHERE assinatura_id = ? AND id != ?", (a, claude))
        self.con.commit()
        self.desde, self.ate = date.fromisoformat(D(40)), HOJE

    def tearDown(self):
        self.con.close()
        self.tmp.cleanup()

    def _rodar(self):
        plano = sincronizar.preparar(self.con, _leitura(), self.desde, self.ate)
        res = sincronizar.gravar(self.con, plano)
        self.con.commit()
        return res

    def test_pix_pequeno_para_si_mesmo_e_gasto(self):
        leit = _leitura()
        leit.contas[0].transacoes.append(_t("c6", D(9), "Pix enviado - Fulano De Tal Exemplo", -99.99))
        plano = sincronizar.preparar(self.con, leit, self.desde, self.ate)
        fora = [i["valor_cents"] for i in plano.descartados["transferência para você mesmo"]]
        self.assertEqual(fora, [30000])   # o de R$ 300 continua de fora
        self.assertIn(-9999, [m.valor_cents for m in plano.conta])

    def test_separa_o_que_nao_e_gasto_e_lanca_o_resto(self):
        res = self._rodar()
        fora = {m: [i["descricao"] for i in v] for m, v in res.plano.descartados.items()}
        self.assertEqual(fora["transferência para você mesmo"], ["Pix enviado - Fulano De Tal Exemplo"])
        self.assertNotIn("Boleto agendado", {r[0] for r in self.con.execute("SELECT nome FROM lancamento")})
        self.assertEqual(fora["pendente repetido (a compra já caiu)"], ["MLP *LOJA-LOJA 3/4"])
        self.assertEqual(fora["crédito contratado no cartão"], ["Limite convertido em saldo"])
        self.assertEqual(fora["IOF de compra já lançada"], ["IOF de compra internacional"])

        novos = {(r["nome"], r["valor_cents"], r["banco"], r["origem"], r["pluggy_id"]) for r in self.con.execute(
            "SELECT nome, valor_cents, banco, origem, pluggy_id FROM lancamento WHERE origem = 'pluggy'")}
        self.assertEqual(novos, {("Mercado Novo", 3000, "Banco Teste", "pluggy", "c5"),
                                 ("Livraria Exemplo", 4000, "Banco Teste", "pluggy", "k6"),
                                 ("Mlp *Loja-Loja 3/4", 7071, "Banco Teste", "pluggy", "k3")})
        self.assertEqual(res.cartao.parcelas, [])   # parcela entra como gasto do mês em que cai

    def test_reconhecidos_ganham_banco_sem_mudar_mais_nada(self):
        self._rodar()
        padaria = self.con.execute("SELECT nome, data, valor_cents, banco, pluggy_id FROM lancamento "
                                   "WHERE nome = 'padaria'").fetchone()
        self.assertEqual(tuple(padaria), ("padaria", D(10), 1250, "Banco Teste", "c1"))
        claude = self.con.execute("SELECT valor_cents, iof_cents, banco FROM lancamento "
                                  "WHERE origem = 'assinatura'").fetchone()
        self.assertEqual(tuple(claude), (11447, 401, "Banco Teste"))

    def test_repetir_nao_duplica(self):
        self._rodar()
        antes = self.con.execute("SELECT COUNT(*) FROM lancamento").fetchone()[0]
        res = self._rodar()
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM lancamento").fetchone()[0], antes)
        self.assertEqual(sum(r.inseridos for r in res.relatorios()), 0)

    def test_iof_de_compra_nova_vai_junto_dela(self):
        self.con.execute("DELETE FROM lancamento WHERE origem = 'assinatura'")
        self.con.execute("DELETE FROM assinatura")
        db.inserir_lancamento(self.con, date.fromisoformat(D(60)), "Anthropic* Claude Sub", "assinaturas", 1000,
                              meio="cartao")
        self.con.commit()
        self._rodar()
        r = self.con.execute("SELECT valor_cents, iof_cents FROM lancamento WHERE pluggy_id = 'k1'").fetchone()
        self.assertEqual(tuple(r), (11440, 400))
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM lancamento WHERE nome LIKE 'IOF%'").fetchone()[0], 0)

    def test_janela_padrao_comeca_na_ultima_sincronizacao(self):
        self.assertEqual(sincronizar.janela_padrao(self.con, HOJE), date.fromisoformat(D(60)))
        sincronizar.registrar(self.con, HOJE)
        self.assertEqual(sincronizar.janela_padrao(self.con, HOJE), HOJE - timedelta(days=10))

    def test_pendente_sem_categoria_segura_a_janela(self):
        from types import SimpleNamespace
        rel = SimpleNamespace(sem_categoria=[{"data": D(7)}])
        res = SimpleNamespace(relatorios=lambda: [rel])
        # registrado 30 dias depois, a janela ainda começa no pendente
        sincronizar.registrar(self.con, HOJE + timedelta(days=30), res)
        self.assertEqual(sincronizar.janela_padrao(self.con, HOJE + timedelta(days=30)), date.fromisoformat(D(7)))
        rel.sem_categoria = []   # decidido: a janela volta a andar
        sincronizar.registrar(self.con, HOJE, res)
        self.assertEqual(sincronizar.janela_padrao(self.con, HOJE), HOJE - timedelta(days=10))

    def test_categoria_historico_antes_de_palavra_chave_e_mapa(self):
        cat = sincronizar.Categorizador(self.con, herdadas={"x1": "educacao"})
        def com(id_, desc, categoria):
            tr = _t(id_, D(1), desc, -10.0)
            tr.categoria = categoria
            return tr
        self.assertEqual(cat.para(com("x1", "Pag*Steam", "Leisure"), "Pag*Steam"), "educacao")      # sua escolha
        self.assertEqual(cat.para(com("x2", "Mercado Novo", "Groceries"), "Mercado Novo"), "lazer")  # histórico
        self.assertEqual(cat.para(com("x3", "Pag*Steam", "Leisure"), "Pag*Steam"), "jogos")          # palavra-chave
        self.assertEqual(cat.para(com("x4", "Claude.Ai", "Digital services"), "Claude.Ai"), "assinaturas")  # mapa
        self.assertEqual(cat.para(com("x5", "Loja Qualquer", "Shopping"), "Loja Qualquer"), "lazer")  # padrão

    def test_substituir_troca_os_lancamentos_e_herda_a_categoria(self):
        self.con.execute("UPDATE lancamento SET categoria_id = 'educacao' WHERE nome = 'padaria'")
        sub = sincronizar.substituir(self.con, _leitura(), self.desde, self.ate)
        self.con.commit()
        nomes = {r["nome"]: r["categoria_id"] for r in self.con.execute("SELECT nome, categoria_id FROM lancamento")}
        self.assertNotIn("padaria", nomes)                       # o antigo saiu
        self.assertEqual(nomes["Padaria Modelo"], "educacao")    # e o novo herdou a sua categoria
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM lancamento WHERE pluggy_id IS NULL "
                                          "AND origem != 'assinatura'").fetchone()[0], 0)
        self.assertEqual(sub.removidos, 4)   # Mercado Novo, Livraria, padaria e Claude

    def test_resgate_abate_a_aplicacao_e_so_o_que_fica_conta(self):
        aplic = []
        for dia, reais, pid in ((30, 600, "a1"), (20, 100, "a2")):
            lid = db.inserir_lancamento(self.con, date.fromisoformat(D(dia)), "Aplicação - Cdb Porq", "investimento",
                                        reais * 100, pluggy_id=pid)
            aplic.append(lid)
        for dia, reais, pid in ((15, 150, "r1"), (5, 520, "r2")):   # 670 voltam, com 0 de rendimento... e 30 ficam
            self.con.execute("INSERT INTO resgate_banco VALUES (?,?,?,?)", (pid, D(dia), reais * 100, "Resgate - Cdb"))
        tot = sincronizar.abater_resgates(self.con)
        valores = [tuple(self.con.execute("SELECT valor_cents, aplicado_cents FROM lancamento WHERE id=?",
                                          (i,)).fetchone()) for i in aplic]
        # r1 (150) tira 100 da a2 (mais recente) e 50 da a1; r2 (520) tira 520 da a1
        self.assertEqual(valores, [(3000, 60000), (0, 10000)])
        self.assertEqual((tot["voltou_cents"], tot["ficou_cents"], tot["rendimento_cents"]), (67000, 3000, 0))
        # recalcular dá o mesmo, e resgate maior que o aplicado vira rendimento
        self.con.execute("INSERT INTO resgate_banco VALUES ('r3', ?, 5000, 'Resgate')", (D(1),))
        tot = sincronizar.abater_resgates(self.con)
        self.assertEqual((tot["ficou_cents"], tot["rendimento_cents"]), (0, 2000))

    def test_recebimento_vem_das_fontes_de_renda_e_o_manual_vence(self):
        from gastos.pluggy import Conta, Leitura
        conta = Conta("Banco Teste", "Conta corrente", "conta", 0, titular="Fulano De Tal Exemplo", transacoes=[
            _t("e1", HOJE.isoformat(), "Pix recebido - Empresa Exemplo Ltda", 1200.00),
            _t("e2", HOJE.isoformat(), "Pix recebido - Empresa Exemplo Ltda", 300.00),
            _t("e3", HOJE.isoformat(), "Pix recebido - Amigo Qualquer", 50.00),      # rateio: não é renda
            _t("e4", HOJE.isoformat(), "Resgate - Cdb", 500.00),
        ])
        leit = Leitura(D(5), HOJE.isoformat(), [conta])
        self.assertEqual(sincronizar.guardar_entradas(self.con, leit, ["Empresa Exemplo"]), 2)
        rot = db.rotulo_conta_para_data(self.con, HOJE)
        self.assertIn(rot, [m for m, _, _ in sincronizar.atualizar_recebimentos(self.con)])
        self.assertEqual(db.obter_mes(self.con, rot)["recebimento_cents"], 150000)
        # adiantamento: a entrada conta no mês escolhido, os gastos não mudam
        outro = db.garantir_mes_por_rotulo(self.con, "Jan-30")["rotulo"]
        self.con.execute("UPDATE entrada_banco SET rotulo = ? WHERE pluggy_id = 'e2'", (outro,))
        sincronizar.atualizar_recebimentos(self.con)
        self.assertEqual(db.obter_mes(self.con, rot)["recebimento_cents"], 120000)
        self.assertEqual(db.obter_mes(self.con, outro)["recebimento_cents"], 30000)
        # digitado à mão: não é recalculado
        self.con.execute("UPDATE ciclo SET recebimento_cents = 99900, recebimento_manual = 1 WHERE rotulo = ?", (rot,))
        sincronizar.atualizar_recebimentos(self.con)
        self.assertEqual(db.obter_mes(self.con, rot)["recebimento_cents"], 99900)

    def test_automatico_nao_roda_antes_da_primeira_sincronizacao(self):
        import io
        from contextlib import redirect_stdout
        from gastos import cli
        saida = io.StringIO()
        with redirect_stdout(saida):
            rc = cli.main(["--db", str(Path(self.tmp.name) / "t.db"), "sincronizar", "--automatico"])
        self.assertEqual(rc, 0)
        self.assertIn("primeira sincronização ainda não feita", saida.getvalue())


if __name__ == "__main__":
    unittest.main()
