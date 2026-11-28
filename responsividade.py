"""Teste de responsividade e do fluxo no navegador (Playwright).

Para cada largura (360, 768 e 1366 px):
  - abre o cardápio, informa as quantidades e confere o total na tela;
  - verifica se não há rolagem horizontal;
  - verifica se o aviso de privacidade, a caixa de ofertas e o botão estão visíveis;
  - confirma o pedido e confere a página de resultado;
  - salva capturas de tela na pasta evidencias/.

Requisitos (só para este teste):
  py -3 -m pip install playwright
  py -3 -m playwright install chromium
Uso:
  py -3 responsividade.py
"""
from pathlib import Path
from threading import Thread

from playwright.sync_api import sync_playwright

from app import criar_servidor
from dominio import Pedidos

LARGURAS = [(360, 780, "celular"), (768, 1024, "tablet"), (1366, 768, "computador")]
PASTA = Path(__file__).resolve().parent / "evidencias"


def sem_rolagem_horizontal(pagina):
    return pagina.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")


def main():
    PASTA.mkdir(exist_ok=True)
    servidor = criar_servidor(0)
    Thread(target=servidor.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{servidor.server_port}"
    falhas = 0

    with sync_playwright() as p:
        navegador = p.chromium.launch()
        for largura, altura, nome in LARGURAS:
            servidor.pedidos = Pedidos()  # estoque inicial em cada largura
            contexto = navegador.new_context(
                viewport={"width": largura, "height": altura},
                is_mobile=largura < 700, has_touch=largura < 700, locale="pt-BR",
            )
            pagina = contexto.new_page()
            pagina.goto(f"{base}/?loja=centro")
            pagina.fill("#q0", "2")
            pagina.fill("#q1", "1")
            verificacoes = {
                "total de R$ 43,50 na tela": "43,50" in pagina.inner_text("#total"),
                "contagem de 3 itens": pagina.inner_text("#contagem") == "3 itens",
                "sem rolagem horizontal (cardápio)": sem_rolagem_horizontal(pagina),
                "aviso de privacidade visível": pagina.is_visible(".privacidade"),
                "caixa de ofertas desmarcada": not pagina.is_checked("input[name=ofertas]"),
                "botão Confirmar visível": pagina.is_visible("text=Confirmar pedido"),
            }
            pagina.screenshot(path=PASTA / f"{largura}px_{nome}_cardapio.png", full_page=True)
            pagina.click("text=Confirmar pedido")
            pagina.wait_for_url("**/pedidos/**")
            texto = pagina.inner_text("main")
            verificacoes["pedido confirmado com R$ 43,50"] = "Pedido confirmado." in texto and "R$ 43,50" in texto
            verificacoes["sem rolagem horizontal (resultado)"] = sem_rolagem_horizontal(pagina)
            pagina.screenshot(path=PASTA / f"{largura}px_{nome}_resultado.png", full_page=True)
            if largura == 360:
                pagina.goto(f"{base}/privacidade")
                verificacoes["página de privacidade sem rolagem horizontal"] = sem_rolagem_horizontal(pagina)
                pagina.screenshot(path=PASTA / "360px_celular_privacidade.png", full_page=True)

            print(f"{largura} px ({nome}):")
            for descricao, ok in verificacoes.items():
                print(f"  [{'OK' if ok else 'FALHOU'}] {descricao}")
                falhas += not ok
            contexto.close()
        navegador.close()

    servidor.shutdown()
    servidor.server_close()
    print(f"\n{'Todas as verificações passaram.' if not falhas else f'{falhas} verificação(ões) falharam.'}")
    print(f"Capturas salvas em: {PASTA}")
    raise SystemExit(1 if falhas else 0)


if __name__ == "__main__":
    main()
