# Raízes do Nordeste — Qualidade de Software

Projeto Multidisciplinar — Trilha Qualidade de Software (UNINTER, 2026)
Aluno: João Marcelo Delmiro da Silva — RU 4932112

Aplicação web local usada para verificar os requisitos de qualidade da **finalização do pedido** da rede fictícia Raízes do Nordeste. O foco do projeto é a garantia da qualidade (requisitos, plano de testes, evidências e métricas), não um sistema completo em produção.

## O que a aplicação faz

- Duas unidades (**Centro** e **Mercado**), cada uma com cardápio, preços e estoque próprios.
- Cálculo do total na tela e recálculo no servidor com os preços da unidade.
- Pagamento **simulado** (mock) com três estados: aprovado, recusado e pendente, e latência configurável. Não há cobrança real nem dados bancários.
- Reserva de estoque enquanto o pagamento está pendente; a recusa devolve os itens uma única vez.
- Proteção contra confirmação repetida e contra disputa pelo último item.
- Cada pedido só pode ser consultado e alterado pela sessão do navegador que o criou.
- **LGPD na interface:** aviso de privacidade no resumo do pedido, página `/privacidade` e opção de receber ofertas **desmarcada por padrão** e não obrigatória.
- Registro do horário do pedido e da decisão de pagamento, e histórico de operações sem o identificador de sessão.

Os pedidos e o estoque ficam em memória: ao reiniciar o servidor, tudo volta ao estado inicial.

## Arquitetura

```
Navegador (HTML + CSS + JavaScript do total)
        │  HTTP
        ▼
app.py  — camada de apresentação/API: rotas, validação da requisição,
          cookie de sessão, páginas HTML, cabeçalhos de segurança
        │  chamadas de função
        ▼
dominio.py — camada de domínio: cardápios, cálculo do total, estoque,
             reserva, estados do pagamento, histórico de operações
        │
        ├── Pagamento simulado (mock): estado escolhido + latência configurável
        └── Armazenamento em memória (dicionários protegidos por Lock)
```

Os testes unitários exercitam `dominio.py` diretamente; os testes de sistema exercitam `app.py` via HTTP.

## Arquivos

| Arquivo | Conteúdo |
|---|---|
| `app.py` | Servidor HTTP, rotas e páginas HTML |
| `dominio.py` | Regras de negócio do pedido |
| `estilo.css` | Estilos da interface |
| `test_dominio.py` | 10 testes unitários da camada de domínio |
| `test_app.py` | 22 testes de sistema via HTTP |
| `carga.py` | Teste de carga e estresse |
| `responsividade.py` | Teste no navegador em 360, 768 e 1366 px (Playwright) |
| `RESULTADO_TESTES.txt` | Saída da execução dos 32 testes |
| `RESULTADO_COBERTURA.txt` | Cobertura de código |
| `RESULTADO_CARGA.txt` | Teste de carga: 500 usuários por 15 minutos |
| `RESULTADO_ESTRESSE.txt` | Teste de estresse: 100 a 1000 usuários |
| `evidencias/` | Capturas de tela geradas pelo teste de responsividade |
| `foto.png` | Imagem usada no banner da página inicial |

## Como executar

Requisito: Python 3 (a aplicação e os testes principais não usam bibliotecas externas).

```
py -3 app.py
```

Acesse http://127.0.0.1:8000 e mantenha o terminal aberto. No Linux ou macOS, use `python3` no lugar de `py -3`.

## Como rodar os testes

**Unitários e de sistema (32 testes):**

```
py -3 -m unittest -v
```

**Cobertura de código** (requer `py -3 -m pip install coverage`):

```
py -3 -m coverage run --branch -m unittest
py -3 -m coverage report -m --include="app.py,dominio.py"
```

**Carga e estresse** (latência de pagamento simulada em 200 ms):

```
py -3 carga.py --usuarios 500 --duracao 900
py -3 carga.py --estresse --duracao 30
```

**Responsividade** (requer `py -3 -m pip install playwright` e `py -3 -m playwright install chromium`):

```
py -3 responsividade.py
```

## Resultados obtidos

| Verificação | Resultado |
|---|---|
| Testes unitários e de sistema | 32 de 32 aprovados |
| Cobertura de código | 97% (domínio: 100%) |
| Carga: 500 usuários, 15 min | 410.934 finalizações, p95 de 1,02 s, 0 erros |
| Estresse: até 1000 usuários | p95 de 1,72 s com 1000 usuários, sem erros |
| Responsividade: 360, 768 e 1366 px | Todas as verificações aprovadas |

Os testes de carga rodaram em uma única máquina, com cliente e servidor juntos; os números servem para comparar versões e não representam um ambiente de produção.

## Limitações conhecidas

- Dados apenas em memória (sem banco de dados).
- Sem autenticação nem permissões por função (gerente, matriz).
- Avaliação de usabilidade com participantes ainda não realizada.