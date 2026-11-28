"""Testes unitários da camada de domínio (dominio.py).

Testam as regras do pedido diretamente, sem subir o servidor HTTP.
"""
import unittest
from datetime import datetime, timedelta, timezone

from dominio import Pedidos, reais


class RelogioFalso:
    """Relógio controlado pelo teste, para conferir horários exatos."""

    def __init__(self):
        self.momento = datetime(2026, 11, 28, 12, 0, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.momento

    def avancar(self, segundos):
        self.momento += timedelta(seconds=segundos)


class TesteDominio(unittest.TestCase):
    def setUp(self):
        self.relogio = RelogioFalso()
        self.pedidos = Pedidos(relogio=self.relogio)

    def test_u01_formatacao_em_reais(self):
        self.assertEqual(reais(4350), "R$ 43,50")
        self.assertEqual(reais(650), "R$ 6,50")
        self.assertEqual(reais(5), "R$ 0,05")

    def test_u02_total_calculado_com_precos_da_unidade(self):
        centro = self.pedidos.confirmar(("s", "1"), "centro", {"Produto X": 2, "Produto Y": 1}, "aprovado")
        mercado = self.pedidos.confirmar(("s", "2"), "mercado", {"Produto X": 1}, "aprovado")
        self.assertEqual(centro.total, 4350)
        self.assertEqual(mercado.total, 2000)

    def test_u03_entradas_invalidas(self):
        casos = [
            ("centro", {}, "aprovado", "Selecione pelo menos um produto."),
            ("centro", {"Produto Y": 0}, "aprovado", "Selecione pelo menos um produto."),
            ("centro", {"Produto Z": 1}, "aprovado", "Produto ou quantidade inválida."),
            ("centro", {"Produto Y": -1}, "aprovado", "Produto ou quantidade inválida."),
            ("centro", {"Produto Y": 1}, "talvez", "Opção de pagamento inválida."),
            ("centro", {"Produto Y": 6}, "aprovado", "Quantidade indisponível na unidade."),
            ("praia", {"Produto Y": 1}, "aprovado", "Unidade inválida."),
        ]
        for loja, itens, pagamento, mensagem in casos:
            with self.subTest(loja=loja, itens=itens, pagamento=pagamento):
                with self.assertRaisesRegex(ValueError, mensagem):
                    self.pedidos.confirmar(("s", str(itens)), loja, itens, pagamento)
        self.assertEqual(self.pedidos.registros, {})
        self.assertEqual(self.pedidos.estoque["centro", "Produto Y"], 5)

    def test_u04_efeito_do_pagamento_no_estoque(self):
        self.pedidos.confirmar(("s", "1"), "centro", {"Produto Y": 1}, "aprovado")
        self.pedidos.confirmar(("s", "2"), "centro", {"Produto Y": 1}, "recusado")
        self.pedidos.confirmar(("s", "3"), "centro", {"Produto Y": 1}, "pendente")
        self.assertEqual(self.pedidos.estoque["centro", "Produto Y"], 3)

    def test_u05_reenvio_retorna_o_mesmo_pedido(self):
        primeiro = self.pedidos.confirmar(("s", "1"), "centro", {"Produto Y": 2}, "aprovado")
        for _ in range(10):
            repetido = self.pedidos.confirmar(("s", "1"), "centro", {"Produto Y": 2}, "aprovado")
            self.assertIs(repetido, primeiro)
        self.assertEqual(len(self.pedidos.registros), 1)
        self.assertEqual(self.pedidos.estoque["centro", "Produto Y"], 3)

    def test_u06_recusa_de_pendente_devolve_uma_vez(self):
        self.pedidos.confirmar(("s", "1"), "mercado", {"Produto Z": 1}, "pendente")
        self.assertEqual(self.pedidos.estoque["mercado", "Produto Z"], 0)
        for _ in range(3):
            self.assertTrue(self.pedidos.resolver(("s", "1"), "recusado"))
        self.assertEqual(self.pedidos.estoque["mercado", "Produto Z"], 1)
        self.assertEqual(self.pedidos.registros["s", "1"].pagamento, "recusado")

    def test_u07_decisao_sobre_pedido_inexistente(self):
        self.assertFalse(self.pedidos.resolver(("outra", "1"), "aprovado"))

    def test_u08_ofertas_desmarcadas_por_padrao(self):
        pedido = self.pedidos.confirmar(("s", "1"), "centro", {"Produto Y": 1}, "aprovado")
        self.assertFalse(pedido.ofertas)
        com_ofertas = self.pedidos.confirmar(("s", "2"), "centro", {"Produto Y": 1}, "aprovado", ofertas=True)
        self.assertTrue(com_ofertas.ofertas)

    def test_u09_horarios_de_criacao_e_decisao(self):
        criado = self.relogio()
        self.pedidos.confirmar(("s", "1"), "mercado", {"Produto Z": 1}, "pendente")
        self.relogio.avancar(90)
        self.pedidos.resolver(("s", "1"), "aprovado")
        pedido = self.pedidos.registros["s", "1"]
        self.assertEqual(pedido.criado_em, criado)
        self.assertEqual(pedido.atualizado_em, criado + timedelta(seconds=90))

    def test_u10_historico_sem_identificador_de_sessao(self):
        sessao = "a" * 32
        self.pedidos.confirmar((sessao, "1"), "mercado", {"Produto Z": 1}, "pendente")
        self.pedidos.resolver((sessao, "1"), "recusado")
        acoes = [(op.acao, op.resultado) for op in self.pedidos.historico]
        self.assertEqual(acoes, [("confirmacao", "pendente"), ("decisao", "recusado")])
        for operacao in self.pedidos.historico:
            self.assertNotIn(sessao, repr(operacao))
            self.assertIsNotNone(operacao.horario)


if __name__ == "__main__":
    unittest.main()
