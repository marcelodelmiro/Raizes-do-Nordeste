"""Regras de negócio do pedido (camada de domínio).

Não depende de HTTP nem de HTML: pode ser testada isoladamente
(test_dominio.py) e reutilizada por outros canais (totem, balcão, app).
"""
from dataclasses import dataclass, replace
from datetime import datetime
from secrets import token_hex
from threading import Lock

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


def agora():
    return datetime.now().astimezone()


@dataclass(frozen=True)
class Pedido:
    codigo: str
    loja: str
    itens: dict
    total: int
    pagamento: str
    ofertas: bool
    criado_em: datetime
    atualizado_em: datetime


@dataclass(frozen=True)
class Operacao:
    """Linha do histórico. Guarda só o necessário para auditoria:
    nunca o identificador de sessão do cliente."""
    horario: datetime
    codigo: str
    loja: str
    acao: str
    resultado: str


class Pedidos:
    def __init__(self, relogio=agora):
        self.relogio = relogio
        self.estoque = {
            (loja, item): saldo
            for loja, cardapio in CARDAPIOS.items()
            for item, (_, saldo) in cardapio.items()
        }
        self.registros = {}
        self.historico = []
        self.lock = Lock()

    def confirmar(self, chave, loja, quantidades, pagamento, ofertas=False):
        with self.lock:
            if chave in self.registros:
                return self.registros[chave]
            if loja not in CARDAPIOS:
                raise ValueError("Unidade inválida.")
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
            momento = self.relogio()
            pedido = Pedido(token_hex(4), loja, itens, total, pagamento, bool(ofertas), momento, momento)
            self.registros[chave] = pedido
            self.historico.append(Operacao(momento, pedido.codigo, loja, "confirmacao", pagamento))
            return pedido

    def resolver(self, chave, decisao):
        with self.lock:
            pedido = self.registros.get(chave)
            if pedido is None:
                return False
            if pedido.pagamento == "pendente":
                if decisao == "recusado":
                    for item, qtd in pedido.itens.items():
                        self.estoque[pedido.loja, item] += qtd
                momento = self.relogio()
                self.registros[chave] = replace(pedido, pagamento=decisao, atualizado_em=momento)
                self.historico.append(Operacao(momento, pedido.codigo, pedido.loja, "decisao", decisao))
            return True
