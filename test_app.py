import re
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from threading import Thread
from urllib.parse import urlencode

from app import criar_servidor


class TesteSistema(unittest.TestCase):
    def setUp(self):
        self.servidor = criar_servidor(0)
        self.thread = Thread(target=self.servidor.serve_forever, kwargs={"poll_interval": .01})
        self.thread.start()
        self.addCleanup(self.servidor.server_close)
        self.addCleanup(self.thread.join)
        self.addCleanup(self.servidor.shutdown)

    def requisicao(self, metodo, caminho, dados=None, cookie=""):
        conexao = HTTPConnection("127.0.0.1", self.servidor.server_port, timeout=3)
        try:
            conexao.request(metodo, caminho, dados, {"Cookie": cookie})
            resposta = conexao.getresponse()
            return resposta.status, dict(resposta.getheaders()), resposta.read().decode()
        finally:
            conexao.close()

    def abrir(self, loja, cookie=""):
        status, cabecalhos, pagina = self.requisicao("GET", f"/?loja={loja}", cookie=cookie)
        self.assertEqual(status, 200)
        tentativa = re.search(r'name="tentativa" value="([^"]+)"', pagina)[1]
        return cabecalhos["Set-Cookie"].split(";")[0], tentativa, pagina

    def enviar(self, loja, sessao, itens, pagamento="aprovado"):
        cookie, tentativa, _ = sessao
        dados = {"loja": loja, "tentativa": tentativa, "pagamento": pagamento}
        dados.update({f"q:{item}": qtd for item, qtd in itens.items()})
        return self.requisicao("POST", "/pedidos", urlencode(dados), cookie)

    def comprar(self, loja, itens, pagamento="aprovado"):
        sessao = self.abrir(loja)
        status, cabecalhos, _ = self.enviar(loja, sessao, itens, pagamento)
        self.assertEqual(status, 303)
        status, _, pagina = self.requisicao("GET", cabecalhos["Location"], cookie=sessao[0])
        self.assertEqual(status, 200)
        return pagina

    def test_01_total_e_confirmacao(self):
        pagina = self.comprar("centro", {"Produto X": 2, "Produto Y": 1})
        self.assertIn("R$ 43,50", pagina)
        self.assertIn("Pedido confirmado.", pagina)

    def test_02_preco_da_unidade(self):
        pagina = self.comprar("mercado", {"Produto X": 1})
        self.assertIn("R$ 20,00", pagina)

    def test_03_pedido_vazio(self):
        status, _, pagina = self.enviar("centro", self.abrir("centro"), {})
        self.assertEqual(status, 400)
        self.assertIn("Selecione pelo menos um produto.", pagina)

    def test_04_produto_de_outra_unidade(self):
        status, _, pagina = self.enviar("centro", self.abrir("centro"), {"Produto Z": 1})
        self.assertEqual(status, 400)
        self.assertIn("Produto ou quantidade inválida.", pagina)

    def test_05_quantidade_fracionaria(self):
        status, _, pagina = self.enviar("centro", self.abrir("centro"), {"Produto Y": "1.5"})
        self.assertEqual(status, 400)
        self.assertIn("Informe quantidades inteiras.", pagina)

    def test_06_recusa_preserva_estoque(self):
        pagina = self.comprar("mercado", {"Produto Z": 1}, "recusado")
        self.assertIn("Pagamento recusado.", pagina)
        self.assertNotIn("Esgotado", self.abrir("mercado")[2])

    def test_07_pendencia_reserva_estoque(self):
        pagina = self.comprar("mercado", {"Produto Z": 1}, "pendente")
        self.assertIn("Pagamento pendente.", pagina)
        self.assertIn("Esgotado", self.abrir("mercado")[2])

    def test_08_reenvio_preserva_pedido_e_estoque(self):
        sessao = self.abrir("centro")
        itens = {"Produto Y": 1}
        primeiro = self.enviar("centro", sessao, itens)
        segundo = self.enviar("centro", sessao, itens)
        self.assertEqual(primeiro[0], 303)
        self.assertEqual(segundo[0], 303)
        self.assertEqual(primeiro[1]["Location"], segundo[1]["Location"])
        self.assertIn("4 em estoque", self.abrir("centro")[2].split("Produto Y", 1)[1])

    def test_09_disputa_pelo_ultimo_item(self):
        sessoes = [self.abrir("mercado"), self.abrir("mercado")]
        with ThreadPoolExecutor(max_workers=2) as executor:
            respostas = list(executor.map(
                lambda sessao: self.enviar("mercado", sessao, {"Produto Z": 1}), sessoes
            ))
        self.assertEqual(sorted(status for status, _, _ in respostas), [303, 400])
        erro = next(pagina for status, _, pagina in respostas if status == 400)
        self.assertIn("Quantidade indisponível na unidade.", erro)

    def test_10_estoque_isolado_por_unidade(self):
        self.comprar("centro", {"Produto X": 4})
        pagina = self.abrir("mercado")[2]
        self.assertIn("3 em estoque", pagina)
        self.assertNotIn("Esgotado", pagina)

    def pedido_pendente(self):
        sessao = self.abrir("mercado")
        status, cabecalhos, _ = self.enviar("mercado", sessao, {"Produto Z": 1}, "pendente")
        self.assertEqual(status, 303)
        return sessao, cabecalhos["Location"]

    def resolver(self, caminho, cookie, decisao):
        return self.requisicao("POST", caminho, urlencode({"decisao": decisao}), cookie)

    def test_11_aprovacao_mantem_reserva_e_pedido(self):
        sessao, caminho = self.pedido_pendente()
        pagina = self.requisicao("GET", caminho, cookie=sessao[0])[2]
        self.assertIn("Aprovar pagamento", pagina)
        self.assertIn("Recusar pagamento", pagina)
        codigo = re.search(r"<h2>Pedido (\w+)</h2>", pagina)[1]
        for decisao in ("aprovado", "aprovado", "recusado"):
            status, cabecalhos, _ = self.resolver(caminho, sessao[0], decisao)
            self.assertEqual((status, cabecalhos["Location"]), (303, caminho))
        pagina = self.requisicao("GET", caminho, cookie=sessao[0])[2]
        self.assertIn(f"Pedido {codigo}", pagina)
        self.assertIn("Pedido confirmado.", pagina)
        self.assertIn("Esgotado", self.abrir("mercado")[2])
        self.assertEqual(len(self.servidor.pedidos.registros), 1)
        self.assertEqual(self.servidor.pedidos.estoque["mercado", "Produto Z"], 0)

    def test_12_recusa_devolve_reserva_uma_vez(self):
        sessao, caminho = self.pedido_pendente()
        with ThreadPoolExecutor(max_workers=2) as executor:
            respostas = list(executor.map(
                lambda _: self.resolver(caminho, sessao[0], "recusado"), range(2)
            ))
        for status, cabecalhos, _ in respostas:
            self.assertEqual((status, cabecalhos["Location"]), (303, caminho))
        self.assertIn("Pagamento recusado.", self.requisicao("GET", caminho, cookie=sessao[0])[2])
        self.assertEqual(self.servidor.pedidos.estoque["mercado", "Produto Z"], 1)
        self.assertEqual(len(self.servidor.pedidos.registros), 1)

    def test_13_outro_navegador_nao_consulta(self):
        _, caminho = self.pedido_pendente()
        outro = self.abrir("mercado")[0]
        self.assertEqual(self.requisicao("GET", caminho, cookie=outro)[0], 404)

    def test_14_outro_navegador_nao_altera(self):
        sessao, caminho = self.pedido_pendente()
        outro = self.abrir("mercado")[0]
        for decisao in ("aprovado", "recusado"):
            self.assertEqual(self.resolver(caminho, outro, decisao)[0], 404)
        self.assertIn("Pagamento pendente.", self.requisicao("GET", caminho, cookie=sessao[0])[2])
        self.assertIn("Esgotado", self.abrir("mercado")[2])


if __name__ == "__main__":
    unittest.main()
