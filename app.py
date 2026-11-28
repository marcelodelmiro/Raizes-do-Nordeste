from html import escape
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from secrets import token_hex
from threading import Lock
from urllib.parse import parse_qs, urlsplit

SCRIPT_RESUMO = """
const total = document.querySelector("#total");
const contagem = document.querySelector("#contagem");
const quantidades = document.querySelectorAll("[data-preco]");
const moeda = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });

function atualizarResumo() {
    let centavos = 0;
    let itens = 0;

    for (const campo of quantidades) {
        const quantidade = campo.validity.valid ? Number(campo.value) : 0;
        centavos += quantidade * Number(campo.dataset.preco);
        itens += quantidade;
    }

    total.value = moeda.format(centavos / 100);
    contagem.textContent = itens === 1 ? "1 item" : `${itens} itens`;
}

if (total) {
    for (const campo of quantidades) {
        campo.addEventListener("input", atualizarResumo);
    }
    atualizarResumo();
}
"""

PASTA = Path(__file__).resolve().parent
ARQUIVOS = {
    "/foto.png": ("foto.png", "image/png"),
    "/estilo.css": ("estilo.css", "text/css; charset=utf-8"),
}
CARDAPIOS = {
    "centro": {"Produto X": (1850, 4), "Produto Y": (650, 5)},
    "mercado": {"Produto X": (2000, 3), "Produto Z": (900, 1)},
}
PAGAMENTOS = {
    "aprovado": "Pedido confirmado.",
    "recusado": "Pagamento recusado. Estoque preservado.",
    "pendente": "Pagamento pendente. Itens reservados.",
}


def reais(centavos):
    return f"R$ {centavos // 100},{centavos % 100:02d}"


class Pedidos:
    def __init__(self):
        self.estoque = {
            (loja, item): saldo
            for loja, cardapio in CARDAPIOS.items()
            for item, (_, saldo) in cardapio.items()
        }
        self.registros = {}
        self.lock = Lock()

    def confirmar(self, chave, loja, quantidades, pagamento):
        with self.lock:
            if chave in self.registros:
                return self.registros[chave]
            cardapio = CARDAPIOS[loja]
            if any(item not in cardapio or qtd < 0 for item, qtd in quantidades.items()):
                raise ValueError("Produto ou quantidade inválida.")
            itens = {item: qtd for item, qtd in quantidades.items() if qtd}
            if not itens:
                raise ValueError("Selecione pelo menos um produto.")
            if pagamento not in PAGAMENTOS:
                raise ValueError("Opção de pagamento inválida.")
            if any(qtd > self.estoque[loja, item] for item, qtd in itens.items()):
                raise ValueError("Quantidade indisponível na unidade.")
            total = sum(cardapio[item][0] * qtd for item, qtd in itens.items())
            if pagamento != "recusado":
                for item, qtd in itens.items():
                    self.estoque[loja, item] -= qtd
            registro = (token_hex(4), loja, itens, total, pagamento)
            self.registros[chave] = registro
            return registro

    def resolver(self, chave, decisao):
        with self.lock:
            registro = self.registros.get(chave)
            if registro is None:
                return False
            codigo, loja, itens, total, pagamento = registro
            if pagamento == "pendente":
                if decisao == "recusado":
                    for item, qtd in itens.items():
                        self.estoque[loja, item] += qtd
                self.registros[chave] = (codigo, loja, itens, total, decisao)
            return True


class Pagina(BaseHTTPRequestHandler):
    def log_message(self, formato, *args):
        pass

    def responder(self, conteudo, status=200, cookie=None):
        pagina = f"""<!doctype html><html lang="pt-BR"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Raízes do Nordeste</title>
<link rel="stylesheet" href="/estilo.css">
</head><body>
<header class="topo"><a href="/">Raízes do Nordeste</a><span>Pedidos por unidade</span></header>
<main>{conteudo}</main><script>{SCRIPT_RESUMO}</script></body></html>"""
        dados = pagina.encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(dados)))
        if cookie:
            self.send_header("Set-Cookie", f"comprador={cookie}; HttpOnly; SameSite=Strict; Path=/")
        self.end_headers()
        self.wfile.write(dados)

    def comprador(self):
        cookies = SimpleCookie(self.headers.get("Cookie", ""))
        return cookies["comprador"].value if "comprador" in cookies else None

    def cardapio(self, loja, erro=None, status=200):
        comprador = self.comprador() or token_hex(16)
        with self.server.pedidos.lock:
            produtos = [
                (item, preco, self.server.pedidos.estoque[loja, item])
                for item, (preco, _) in CARDAPIOS[loja].items()
            ]
        campos = []
        for numero, (item, preco, saldo) in enumerate(produtos):
            nome = escape(item)
            if saldo:
                controle = (
                    f'<label for="q{numero}">Quantidade</label> '
                    f'<input id="q{numero}" type="number" name="q:{nome}" min="0" '
                    f'max="{saldo}" value="0" data-preco="{preco}">'
                )
                disponibilidade = f"{saldo} em estoque"
            else:
                controle = ""
                disponibilidade = "Esgotado"

            campos.append(
                f'<article class="produto"><h3>{nome}</h3>'
                f'<div class="preco"><strong>{reais(preco)}</strong>'
                f'<small>{disponibilidade}</small></div>'
                f'<div class="quantidade">{controle}</div></article>'
            )

        aviso = f'<p role="alert">{escape(erro)}</p>' if erro else ""
        centro = 'aria-current="page"' if loja == "centro" else ""
        mercado = 'aria-current="page"' if loja == "mercado" else ""
        conteudo = f"""<section class="capa">
<div><h1>Seu pedido começa aqui</h1>
<p>Escolha a unidade e monte seu pedido com os pratos disponíveis no cardápio.</p></div>
<img src="/foto.png" alt="Pessoa sorrindo, de camiseta azul, ao ar livre" width="432" height="436">
</section>
<nav aria-label="Unidades"><a href="/?loja=centro" {centro}>Centro</a>
<a href="/?loja=mercado" {mercado}>Mercado</a></nav>
<h2>Cardápio da unidade {loja.title()}</h2>{aviso}
<form class="grade" action="/pedidos" method="post">
<input type="hidden" name="loja" value="{loja}">
<input type="hidden" name="tentativa" value="{token_hex(16)}">
<div class="produtos">{''.join(campos)}</div>
<aside class="resumo">
<h3>Resumo do pedido</h3>
<p id="contagem">0 itens</p>
<p class="total">Total estimado <output id="total" aria-live="polite">R$ 0,00</output></p>
<label for="pagamento">Pagamento</label>
<select id="pagamento" name="pagamento">
<option value="aprovado">Aprovado</option>
<option value="recusado">Recusado</option>
<option value="pendente">Pendente</option>
</select>
<button>Confirmar pedido</button>
</aside>
</form>"""
        self.responder(conteudo, status, comprador)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path in ARQUIVOS:
            nome, tipo = ARQUIVOS[url.path]
            dados = (PASTA / nome).read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(dados)))
            self.end_headers()
            self.wfile.write(dados)
            return
        if url.path == "/":
            loja = parse_qs(url.query).get("loja", ["centro"])[0]
            if loja in CARDAPIOS:
                self.cardapio(loja)
                return
        elif url.path.startswith("/pedidos/"):
            tentativa = url.path.removeprefix("/pedidos/")
            with self.server.pedidos.lock:
                registro = self.server.pedidos.registros.get((self.comprador(), tentativa))
            if registro:
                codigo, loja, itens, total, pagamento = registro
                lista = "".join(f"<li>{qtd} × {escape(item)}</li>" for item, qtd in itens.items())
                acoes = ""
                if pagamento == "pendente":
                    caminho = escape(url.path, quote=True)
                    acoes = (
                        f'<form method="post" action="{caminho}">'
                        '<button name="decisao" value="aprovado">Aprovar pagamento</button>'
                        '<button name="decisao" value="recusado">Recusar pagamento</button>'
                        '</form>'
                    )
                self.responder(
                    f"<article><h2>Pedido {codigo}</h2><p>Unidade {loja.title()}</p>"
                    f"<ul>{lista}</ul><p>Total {reais(total)}</p>"
                    f"<p>{PAGAMENTOS[pagamento]}</p>{acoes}</article>"
                    f'<p><a href="/?loja={loja}">Voltar ao cardápio</a></p>'
                )
                return
        self.responder("<p>Página ou pedido indisponível.</p>", 404)

    def do_POST(self):
        resolucao = self.path.startswith("/pedidos/")
        if self.path != "/pedidos" and not resolucao:
            self.responder("<p>Página indisponível.</p>", 404)
            return
        try:
            tamanho = int(self.headers.get("Content-Length", "0"))
            if not 0 < tamanho <= 4096:
                raise ValueError
            dados = parse_qs(self.rfile.read(tamanho).decode(), max_num_fields=20)
        except ValueError:
            self.responder("<p>Solicitação inválida.</p>", 400)
            return
        if resolucao:
            tentativa = self.path.removeprefix("/pedidos/")
            decisao = dados.get("decisao", [""])[0]
            if decisao not in ("aprovado", "recusado"):
                self.responder("<p>Decisão inválida.</p>", 400)
                return
            if not self.server.pedidos.resolver((self.comprador(), tentativa), decisao):
                self.responder("<p>Página ou pedido indisponível.</p>", 404)
                return
            self.redirecionar(tentativa)
            return

        loja = dados.get("loja", [""])[0]
        tentativa = dados.get("tentativa", [""])[0]
        comprador = self.comprador()
        if loja not in CARDAPIOS or not comprador or len(tentativa) != 32 or any(
            letra not in "0123456789abcdef" for letra in tentativa
        ):
            self.responder("<p>Solicitação inválida.</p>", 400)
            return
        try:
            quantidades = {
                campo[2:]: int(valor[0]) for campo, valor in dados.items() if campo.startswith("q:")
            }
        except ValueError:
            self.cardapio(loja, "Informe quantidades inteiras.", 400)
            return
        try:
            self.server.pedidos.confirmar(
                (comprador, tentativa), loja, quantidades, dados.get("pagamento", [""])[0]
            )
        except ValueError as erro:
            self.cardapio(loja, str(erro), 400)
            return
        self.redirecionar(tentativa)

    def redirecionar(self, tentativa):
        self.send_response(303)
        self.send_header("Location", f"/pedidos/{tentativa}")
        self.end_headers()


def criar_servidor(porta=8000):
    servidor = ThreadingHTTPServer(("127.0.0.1", porta), Pagina)
    servidor.pedidos = Pedidos()
    return servidor


if __name__ == "__main__":
    with criar_servidor() as servidor:
        print("http://127.0.0.1:8000")
        try:
            servidor.serve_forever()
        except KeyboardInterrupt:
            pass
