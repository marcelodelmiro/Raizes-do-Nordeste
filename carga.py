"""Teste de carga e estresse da finalização do pedido.

Cada usuário virtual repete o fluxo completo da compra:
  1. abre o cardápio (GET /?loja=...)
  2. confirma o pedido (POST /pedidos), com pagamento simulado de 200 ms
  3. consulta o resultado (GET /pedidos/...)

O tempo medido de cada finalização vai do envio da confirmação (passo 2)
até o recebimento da página de resultado (passo 3), como define o RQ01.

Uso:
  py -3 carga.py                       -> carga: 500 usuários por 60 s
  py -3 carga.py --usuarios 500 --duracao 900   -> 15 minutos
  py -3 carga.py --estresse            -> escada 100, 250, 500, 750, 1000
"""
import argparse
import re
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from threading import Event, Lock, Thread
from urllib.parse import urlencode

from app import criar_servidor

META_SEGUNDOS = 2.0
META_ERRO = 0.01


def requisicao(porta, metodo, caminho, dados=None, cookie=""):
    conexao = HTTPConnection("127.0.0.1", porta, timeout=30)
    try:
        conexao.request(metodo, caminho, dados, {"Cookie": cookie})
        resposta = conexao.getresponse()
        return resposta.status, resposta.getheader("Set-Cookie"), resposta.getheader("Location"), resposta.read()
    finally:
        conexao.close()


def usuario(porta, parar, resultados, trava, numero):
    loja = "centro" if numero % 2 else "mercado"
    item = "Produto Y" if loja == "centro" else "Produto Z"
    while not parar.is_set():
        try:
            status, set_cookie, _, pagina = requisicao(porta, "GET", f"/?loja={loja}")
            if status != 200:
                raise RuntimeError(f"cardápio {status}")
            cookie = set_cookie.split(";")[0]
            tentativa = re.search(rb'name="tentativa" value="([^"]+)"', pagina)[1].decode()
            dados = urlencode({"loja": loja, "tentativa": tentativa, "pagamento": "aprovado", f"q:{item}": 1})
            inicio = time.perf_counter()
            status, _, local, _ = requisicao(porta, "POST", "/pedidos", dados, cookie)
            if status == 400:
                with trava:
                    resultados["bloqueios"] += 1  # bloqueio esperado (ex.: falta de estoque)
                continue
            if status != 303:
                raise RuntimeError(f"confirmação {status}")
            status, _, _, _ = requisicao(porta, "GET", local, cookie=cookie)
            if status != 200:
                raise RuntimeError(f"consulta {status}")
            duracao = time.perf_counter() - inicio
            with trava:
                resultados["tempos"].append(duracao)
        except Exception as erro:  # erro técnico: conexão, timeout, 5xx...
            with trava:
                resultados["erros"] += 1
                resultados["tipos"][type(erro).__name__] = resultados["tipos"].get(type(erro).__name__, 0) + 1


def percentil(valores, p):
    ordenados = sorted(valores)
    return ordenados[min(len(ordenados) - 1, int(round(p / 100 * (len(ordenados) - 1))))]


def rodada(usuarios, duracao, latencia):
    servidor = criar_servidor(0, latencia_pagamento=latencia)
    for chave in servidor.pedidos.estoque:
        servidor.pedidos.estoque[chave] = 10_000_000  # estoque compatível com o volume
    Thread(target=servidor.serve_forever, daemon=True).start()
    porta = servidor.server_port
    parar, trava = Event(), Lock()
    resultados = {"tempos": [], "erros": 0, "bloqueios": 0, "tipos": {}}
    with ThreadPoolExecutor(max_workers=usuarios) as executor:
        for numero in range(usuarios):
            executor.submit(usuario, porta, parar, resultados, trava, numero)
        time.sleep(duracao)
        parar.set()
    servidor.shutdown()
    servidor.server_close()

    tempos = resultados["tempos"]
    total = len(tempos) + resultados["erros"]
    taxa_erro = resultados["erros"] / total if total else 1.0
    p95 = percentil(tempos, 95) if tempos else float("inf")
    return {
        "usuarios": usuarios,
        "duracao_s": duracao,
        "finalizacoes": len(tempos),
        "vazao_por_s": len(tempos) / duracao,
        "media_s": statistics.mean(tempos) if tempos else float("inf"),
        "p50_s": percentil(tempos, 50) if tempos else float("inf"),
        "p95_s": p95,
        "max_s": max(tempos) if tempos else float("inf"),
        "dentro_da_meta": sum(t <= META_SEGUNDOS for t in tempos) / len(tempos) if tempos else 0.0,
        "erros_tecnicos": resultados["erros"],
        "taxa_erro": taxa_erro,
        "bloqueios_esperados": resultados["bloqueios"],
        "tipos_erro": resultados["tipos"],
        "aprovado": p95 <= META_SEGUNDOS and taxa_erro < META_ERRO,
    }


def imprimir(r):
    print(f"Usuários simultâneos: {r['usuarios']} | duração: {r['duracao_s']} s")
    print(f"  Finalizações concluídas: {r['finalizacoes']} ({r['vazao_por_s']:.1f}/s)")
    print(f"  Tempo médio: {r['media_s']:.3f} s | p50: {r['p50_s']:.3f} s | "
          f"p95: {r['p95_s']:.3f} s | máximo: {r['max_s']:.3f} s")
    print(f"  Finalizações em até {META_SEGUNDOS:.0f} s: {r['dentro_da_meta']:.1%}")
    print(f"  Erros técnicos: {r['erros_tecnicos']} ({r['taxa_erro']:.2%}) {r['tipos_erro'] or ''}")
    print(f"  Bloqueios esperados (estoque): {r['bloqueios_esperados']}")
    print(f"  Resultado: {'APROVADO' if r['aprovado'] else 'REPROVADO'} "
          f"(meta: p95 <= {META_SEGUNDOS:.0f} s e erros < {META_ERRO:.0%})")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--usuarios", type=int, default=500)
    parser.add_argument("--duracao", type=int, default=60, help="segundos por rodada")
    parser.add_argument("--latencia", type=float, default=0.2, help="latência simulada do pagamento (s)")
    parser.add_argument("--estresse", action="store_true", help="aumenta a carga em degraus")
    args = parser.parse_args()

    print(f"Latência simulada do pagamento: {args.latencia * 1000:.0f} ms\n")
    if not args.estresse:
        imprimir(rodada(args.usuarios, args.duracao, args.latencia))
        return
    for usuarios in (100, 250, 500, 750, 1000):
        r = rodada(usuarios, args.duracao, args.latencia)
        imprimir(r)
        print()
        if not r["aprovado"]:
            print(f"Ponto de saturação: as metas deixaram de ser cumpridas com {usuarios} usuários.")
            break


if __name__ == "__main__":
    main()
