# Voltz ERP

[![Testes](https://github.com/gxstxz/voltz-erp/actions/workflows/tests.yml/badge.svg)](https://github.com/gxstxz/voltz-erp/actions/workflows/tests.yml)
[![Segurança](https://github.com/gxstxz/voltz-erp/actions/workflows/seguranca.yml/badge.svg)](https://github.com/gxstxz/voltz-erp/actions/workflows/seguranca.yml)

ERP para uma loja fictícia de eletrônicos e acessórios, feito com Django. Reúne catálogo, estoque, compras, vendas, financeiro, equipe e relatórios em um único sistema: uma compra recebida aumenta o estoque e gera uma conta a pagar; uma venda baixa o estoque, gera o recebimento e a comissão; os indicadores refletem tudo isso.

[![Capa do vídeo: tela inicial com faturamento, lucro, ticket médio e ROI](docs/img/video-capa.png)](https://cdn.jsdelivr.net/gh/gxstxz/voltz-erp@main/docs/video/voltz-erp.mp4)

**[Assista ao vídeo](https://cdn.jsdelivr.net/gh/gxstxz/voltz-erp@main/docs/video/voltz-erp.mp4)**: cada parte do sistema em 2 min 33 s, com narração (voz sintética) e legendas.

## O que o sistema faz

- **Vendas:** PDV em tela cheia com leitor de código de barras, atalhos de teclado, desconto com limite por perfil, pagamento dividido, troco e comprovante. Devolução parcial ou cancelamento com estorno. Abertura e fechamento de caixa, com sangria e suprimento.
- **Estoque e compras:** saldo por movimentação, custo médio, alerta de reposição, pedidos de compra com recebimento parcial.
- **Financeiro:** contas a pagar e a receber, parcelas, taxas de cartão, vencidos e fluxo de caixa com previsão.
- **Equipe:** funcionários, folha de pagamento, metas e comissões com percentual por categoria e fechamento mensal.
- **Relatórios:** vendas, margem e ROI, giro de estoque, resultado do período e desempenho por vendedor. Todos têm escolha de período, versão para impressão e exportação em CSV.
- **Controle:** cinco perfis de acesso e registro de quem fez o quê.

| PDV | Margem e ROI |
|---|---|
| ![PDV com três produtos no carrinho](docs/img/pdv.png) | ![Lucro bruto, margem e ROI por categoria](docs/img/margem-roi.png) |
| **Resultado do período** | **Comissões** |
| ![Do faturamento ao resultado, com as despesas](docs/img/resultado.png) | ![Vendas, metas e comissão de cada vendedor](docs/img/comissoes.png) |
| **Tema escuro** | **No celular** |
| ![Tela inicial no tema escuro](docs/img/inicio-escuro.png) | <img src="docs/img/celular.png" alt="Tela inicial no celular" width="240"> |

## Como executar

Requer Python 3.12 ou mais recente. No PowerShell, dentro da pasta do projeto:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_demo
.\.venv\Scripts\python.exe manage.py runserver
```

Abra <http://127.0.0.1:8000>.

O `seed_demo` simula 180 dias de operação pelos mesmos serviços usados nas telas: vendas, caixas, compras, pagamentos, cancelamentos e comissões. Leva alguns segundos. O histórico só é criado em um banco sem movimentações.

Para manter um banco de demonstração separado do seu, defina `DB_NAME` antes dos comandos: `$env:DB_NAME = "demo.sqlite3"`.

### Usuários de demonstração

Todos usam a senha `voltz`, só para demonstração. Depois de cinco erros, o login fica bloqueado por 15 minutos.

| Usuário | Perfil | Acesso |
|---|---|---|
| `admin` | Administrador | Tudo |
| `gerente` | Gerente | Tudo, menos usuários, dados da loja e auditoria |
| `vendedor`, `vendedor2` | Vendedor | PDV, próprio caixa, próprias vendas e comissão, clientes e consulta de produtos (sem custo e margem) |
| `estoque` | Estoquista | Catálogo, estoque, compras e fornecedores |
| `financeiro` | Financeiro | Contas, fluxo de caixa, relatórios, fechamento de comissões e consulta de funcionários, vendas, caixas, compras e cadastros |

O `seed_demo` só funciona com `DEBUG=True`, porque cria usuários com senha conhecida. Pessoas, empresas e marcas são inventadas; os documentos são gerados aleatoriamente.

## Arquitetura

Cada área da loja é um app Django: `catalog`, `partners`, `inventory`, `purchasing`, `sales`, `finance`, `hr` e `reports`, sobre a base comum de `core` e `accounts`.

As regras de negócio ficam nos arquivos `services.py`, dentro de transações. As telas só chamam esses serviços, e o `seed_demo` também, então os dados de demonstração passam pelas mesmas validações do uso real.

```mermaid
flowchart LR
    purchasing[Compras] --> inventory[Estoque]
    sales[PDV e vendas] --> inventory
    purchasing --> finance[Financeiro]
    sales --> finance
    sales --> hr[Comissões]
    hr --> finance
    inventory --> reports[Indicadores e relatórios]
    sales --> reports
    finance --> reports
```

O [diagrama do banco de dados](docs/banco-de-dados.md) é gerado a partir dos modelos, e um teste falha se ele ficar desatualizado.

## Decisões de projeto

**Integridade dos dados**

- **Estoque só muda por movimentação** ([inventory/services.py](inventory/services.py)). Cada entrada ou saída grava saldo resultante, custo, responsável e origem, e o saldo nunca fica negativo.
- **Venda atômica** ([sales/services.py](sales/services.py)). Estoque, pagamento, caixa e financeiro são gravados juntos ou nada é gravado. Preço, desconto e troco são recalculados no servidor.
- **Sem venda duplicada**: cada carrinho tem um identificador, então repetir o envio após uma queda de rede devolve a venda já registrada.
- **Cancelamento por estorno**: o estoque volta, as parcelas em aberto são canceladas e o que já foi recebido gera um lançamento inverso.
- **Devolução parcial sem perder centavos**: o valor de cada item considera o desconto da venda e tudo o que já foi devolvido. Os testes verificam que devolver e depois cancelar termina sempre em zero, em todas as formas de pagamento.
- **Diferença de caixa no financeiro**: a falta vira despesa e a sobra vira receita no fechamento.
- **Cadastros são inativados, não apagados**, para preservar o histórico.
- **Somas em centavos**: o SQLite guarda decimais como ponto flutuante, por isso toda soma feita pelo banco é arredondada ([core/money.py](core/money.py)).

**Cálculos**

- **Custo médio ponderado** recalculado a cada recebimento de compra, com arredondamento em centavos.
- **Margem e ROI históricos** ([reports/services.py](reports/services.py)). Cada item vendido guarda o preço e o custo do dia, então mudar o cadastro não altera meses passados. ROI é o lucro bruto dividido pelo custo do que foi vendido.
- **Giro sobre o estoque médio**, ponderado pelo tempo a partir das movimentações, e não só pelo saldo do dia.
- **Taxa de cartão por parcela**, com o percentual vigente no dia da venda. O fluxo de caixa prevê o valor líquido e o Resultado mostra o custo das taxas.
- **Resultado por competência**: a despesa entra pelo vencimento e a mercadoria só vira custo quando é vendida. O fluxo de caixa mostra o dinheiro que de fato entrou e saiu.
- **Comissão congelada no fechamento** ([hr/services.py](hr/services.py)). No mês aberto ela é calculada na hora; ao fechar, vira uma conta a pagar. Venda cancelada ou com devolução depois disso é descontada no fechamento seguinte.

**Segurança e uso**

- **Permissões em uma matriz única** ([accounts/permissions.py](accounts/permissions.py)). O servidor e o menu consultam a mesma fonte.
- **Login com limite de tentativas** ([accounts/security.py](accounts/security.py)): cinco erros por usuário e endereço, ou 30 por endereço, em 15 minutos. Bloquear a combinação, e não só o usuário, impede que alguém tranque a conta de outra pessoa de propósito.
- **Ataque de muitos endereços contido**: com 20 erros na mesma conta, somando todos os endereços, só entram os aparelhos em que a pessoa já entrou antes. Quem ataca fica de fora, e o dono da conta continua trabalhando.
- **Limite de acessos por endereço** ([core/middleware.py](core/middleware.py)): 600 por minuto, recusados antes de chegar ao banco.
- **Banco e cópias criptografados** ([core/sqlcipher](core/sqlcipher/base.py)), com AES-256 no arquivo inteiro. Buscas, somas e relatórios funcionam igual. [Como ativar](#criptografia).
- **LGPD** ([partners/privacy.py](partners/privacy.py)): a gerência baixa os dados de um cliente ou os anonimiza. A anonimização limpa também as cópias do nome no financeiro e na auditoria, e as vendas continuam nos relatórios. Um teste procura vestígios em todas as tabelas.
- **Navegador só executa scripts do próprio sistema** (Content Security Policy), uma segunda barreira contra código gravado em um cadastro.
- **Sessão expira após duas horas sem uso**. O carrinho do PDV é mantido e a venda pode ser concluída depois de entrar de novo.
- **Auditoria** de criações, alterações, cancelamentos, inativações, entradas, saídas e erros de login, com tela de consulta. Os cadastros guardam o valor anterior e o novo. Senhas nunca são registradas.
- **Sem o admin do Django**, que permitiria alterar dados sem passar pelas regras de negócio.
- **CSV pronto para o Excel em português**, com proteção contra fórmulas escondidas em nomes de produtos.
- **Busca sem acentos** por uma coluna normalizada, já que o SQLite não ignora acentuação.
- **CNPJ alfanumérico** aceito junto com o formato numérico.
- **Sem etapa de build**: HTMX, Chart.js e CSS são servidos como arquivos estáticos, sem CDN.

## Limitações

- Os pagamentos são registrados, mas não cobrados: a integração com uma operadora de cartão exige contrato e CNPJ, e a loja é fictícia. As taxas são calculadas.
- O comprovante não tem valor fiscal. Emitir nota exige certificado digital e credenciamento na Secretaria da Fazenda.
- A folha soma os salários brutos. Não calcula INSS, FGTS, horas extras nem rescisão.

De segurança:

- Não há verificação em duas etapas nem recuperação de senha por e-mail; o administrador redefine a senha.
- Os limites de acesso protegem o sistema, não a conexão. Um ataque que esgote a internet do servidor só pode ser contido antes dele, por um serviço como o Cloudflare.
- A criptografia protege arquivos copiados ou roubados. Quem controla o servidor ligado, ou leva o `.env` junto com o banco, consegue ler os dados. As fotos dos produtos não são criptografadas.
- A anonimização não alcança cópias de segurança antigas nem nomes digitados em textos livres de outras telas, como o motivo de um cancelamento.
- Os testes de ataque são automáticos. Não houve um teste de invasão feito por um especialista independente, recomendado antes de usar o sistema com dados reais.

## Testes

```powershell
.\.venv\Scripts\python.exe manage.py test
```

São 182 testes, cobrindo as regras de negócio, os acessos de cada perfil, a proteção do login, a criptografia, a LGPD, o backup, a configuração de produção e um fluxo completo, da compra ao relatório. A cada envio, o GitHub roda todos em SQLite e em PostgreSQL.

### Testes de segurança

- **Em todas as rotas do sistema, inclusive as que forem criadas depois**: visitante sem login e formulário forjado por outro site. Nas páginas e listagens, também textos de ataque nos parâmetros ([core/tests/test_attacks.py](core/tests/test_attacks.py)).
- **A cada envio e toda segunda-feira**, o GitHub procura falhas conhecidas nas bibliotecas (`pip-audit`) e padrões perigosos no código (`bandit`), e ataca uma loja descartável com o [OWASP ZAP](https://www.zaproxy.org/), conectado como administrador. Risco médio ou alto reprova o envio.

## Criptografia

Com o sistema parado:

```powershell
.\.venv\Scripts\python.exe manage.py encrypt_db
```

O comando cria uma chave na linha `DB_KEY` do `.env`, criptografa o banco, confere todas as tabelas e mantém o arquivo antigo até você apagá-lo. Daí em diante, o `backup` também gera cópias criptografadas.

**Guarde a chave fora do computador, como em um gerenciador de senhas. Sem ela, ninguém recupera os dados.** A chave vale para todos os bancos SQLite usados com o mesmo `.env`. No PostgreSQL, use a criptografia de disco do servidor.

## Cópia de segurança

```powershell
.\.venv\Scripts\python.exe manage.py backup
```

Cria em `backups/` um `.zip` com o banco e as fotos, e pode rodar com o sistema em uso. Mantém as 30 cópias mais recentes; mude com `--manter`, e a pasta com `--pasta`. Guarde uma cópia fora do computador.

Para restaurar, pare o sistema, apague `db.sqlite3-wal` e `db.sqlite3-shm`, se existirem, e extraia o `.zip` na pasta do projeto. Uma cópia criptografada só abre com a `DB_KEY` da época.

## Produção

Com `DEBUG=False`, o sistema exige `SECRET_KEY`, redireciona tudo para HTTPS, usa cookies seguros e serve CSS e JavaScript compactados. Depois de definir `DEBUG`, `SECRET_KEY` e `ALLOWED_HOSTS` no `.env`:

```powershell
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py collectstatic --no-input
.\.venv\Scripts\python.exe manage.py createsuperuser
.\.venv\Scripts\waitress-serve.exe --listen=127.0.0.1:8000 --trusted-proxy=127.0.0.1 --trusted-proxy-headers="x-forwarded-for x-forwarded-proto" config.wsgi:application
```

O certificado HTTPS fica em um proxy à frente, como Caddy ou Nginx, que precisa enviar esses dois cabeçalhos. `--trusted-proxy` é o endereço dele: sem isso, o redirecionamento para HTTPS entra em repetição e o limite de login enxerga todos os visitantes como um só. Use um banco novo, nunca o de demonstração, porque as senhas dele são públicas.

## Configuração

As opções estão em [.env.example](.env.example). O padrão é SQLite; para PostgreSQL, instale `requirements-postgres.txt` e defina `DB_ENGINE=postgresql` com os dados de conexão.
