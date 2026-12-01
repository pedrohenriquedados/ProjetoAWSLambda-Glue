# Pipeline de Dados de Vendas na AWS

Pipeline de dados construído do zero na AWS que simula um cenário real de empresa: as **dimensões** (fornecedores, lojas e produtos) vêm de uma **API**, e as **vendas** chegam em arquivos CSV enviados pelos **fornecedores**. Os dados são validados, transformados em Parquet, catalogados e consultados em SQL no **Amazon Athena**, com todo o processamento em lote orquestrado e agendado.

> Projeto de portfólio. Todos os dados são fictícios.

---

O projeto combina dois estilos de processamento:

| Estilo | Quando roda | O que faz |
|---|---|---|
| **Orientado a eventos** | a qualquer hora, quando um fornecedor envia um arquivo | link de upload → arquivo no S3 → validação automática |
| **Em lote (batch)** | todo dia às 6h, pelo Step Functions | atualiza as dimensões → Glue Job → Crawler |

---

## Tecnologias

| Serviço | Papel no projeto |
|---|---|
| **Supabase** (Postgres) | origem das dimensões, exposta por API REST |
| **AWS Lambda** (Python) | ingestão da API, geração do link de upload e validação dos arquivos |
| **Amazon API Gateway** | endereço público do portal dos fornecedores |
| **Amazon S3** | data lake em camadas (raw, trusted, quarentena, refined) |
| **AWS Systems Manager Parameter Store** | credenciais e token, criptografados (SecureString) |
| **AWS Glue** (Spark) | transformação para Parquet, deduplicação e particionamento |
| **AWS Glue Crawler + Data Catalog** | catálogo das tabelas |
| **Amazon Athena** | consultas SQL |
| **AWS Step Functions** | orquestração do processamento em lote |
| **Amazon EventBridge Scheduler** | agendamento diário |
| **AWS IAM** | um role por serviço, com permissão mínima |

Região: **sa-east-1 (São Paulo)**.

---

## Camadas do data lake

```
s3://dados-projeto-aws-pedro/
├── raw/                         # dado como chegou, nunca alterado
│   ├── dimensoes/<tabela>/data_carga=AAAA-MM-DD/*.json
│   └── vendas/fornecedor=<codigo>/data_envio=AAAA-MM-DD/*.csv
├── trusted/vendas/...           # linhas aprovadas na validação (mesmo caminho do raw)
├── quarentena/vendas/...        # linhas reprovadas + coluna motivo_erro
├── refined/                     # Parquet, pronto para consulta
│   ├── fato_vendas/ano=AAAA/mes=M/
│   ├── dim_fornecedores/
│   ├── dim_lojas/
│   └── dim_produtos/
└── athena-resultados/
```

As pastas `chave=valor` seguem o **particionamento no estilo Hive**: o Glue e o Athena entendem `fornecedor`, `ano` e `mes` como colunas, e uma consulta filtrada lê só as pastas necessárias.

---

## Etapas do pipeline

### 1. Dimensões no Supabase
Três tabelas (`fornecedores`, `lojas`, `produtos`) com chaves estrangeiras, **RLS ligado** (a chave pública não lê nada) e dados de exemplo.
Script: [`supabase/dimensoes.sql`](supabase/dimensoes.sql)

### 2. Ingestão das dimensões — Lambda `ingestao-dimensoes`
- Lê a URL e a chave secreta do Supabase no **Parameter Store**.
- Chama a API REST de cada tabela e grava em **JSON Lines** em `raw/dimensoes/<tabela>/data_carga=AAAA-MM-DD/`, guardando o histórico de cada carga.
- As tabelas a ingerir vêm de variável de ambiente: uma tabela nova não exige mudar o código.

Código: [`lambdas/ingestao_dimensoes/`](lambdas/ingestao_dimensoes/lambda_function.py)

### 3. Portal dos fornecedores — API Gateway + Lambda `gerar-link-upload`
O fornecedor não recebe acesso ao bucket. O fluxo é:
1. Ele chama a API com um **token** no header `x-api-token`, o código do fornecedor e o nome do arquivo.
2. A Lambda confere o token (comparação em tempo constante com `hmac.compare_digest`), o fornecedor e a extensão, e limpa o nome do arquivo.
3. Ela devolve uma **URL pré-assinada** do S3, válida por 15 minutos, que só permite gravar **aquele arquivo**, na pasta **daquele fornecedor**.
4. O arquivo vai **direto para o S3**, sem passar pela Lambda (sem o limite de tamanho do API Gateway).

Código: [`lambdas/gerar_link_upload/`](lambdas/gerar_link_upload/lambda_function.py)

### 4. Simulador de fornecedores (Python local)
- [`gerar_vendas.py`](simulador_fornecedor/gerar_vendas.py) gera CSVs de vendas fictícias para 5 fornecedores. Com `--com-erros`, cerca de 10% das linhas saem com problemas típicos de dados de terceiros: produto vazio, quantidade negativa, data inválida, valor como texto.
- [`enviar_arquivo.py`](simulador_fornecedor/enviar_arquivo.py) e [`enviar_todos.py`](simulador_fornecedor/enviar_todos.py) fazem o papel do fornecedor: pedem o link e enviam o arquivo.
- O endpoint e o token ficam em um `.env` (fora do Git); o modelo está em [`.env.exemplo`](simulador_fornecedor/.env.exemplo).

### 5. Validação automática — Lambda `validar-vendas`
Disparada por **evento do S3** sempre que um `.csv` chega em `raw/vendas/`.

| Regra | Exemplo de erro |
|---|---|
| Cabeçalho com as 7 colunas esperadas | coluna faltando → **arquivo inteiro** para a quarentena |
| `data_venda` no formato `AAAA-MM-DD HH:MM:SS` | `31/02/2026` |
| IDs e quantidade inteiros e maiores que zero | `quantidade = -2` |
| Preço e total numéricos | `R$ 189,90` |
| `valor_total` = `preco_unitario` × `quantidade` | total que não fecha |
| `id_venda` único no arquivo | venda repetida |

Linhas válidas vão para `trusted/`; linhas com erro vão para `quarentena/..._erros.csv` com a coluna **`motivo_erro`**. Uma linha ruim não trava as outras.
O gatilho usa prefixo (`raw/vendas/`) e sufixo (`.csv`), e a Lambda só grava fora do `raw`, o que evita invocação recursiva.

Código: [`lambdas/validar_vendas/`](lambdas/validar_vendas/lambda_function.py)

### 6. Transformação — Glue Job `transformar-vendas` (PySpark)
- **Fato:** lê `trusted/vendas/`, converte os tipos (decimal para valores, timestamp para datas), **remove vendas duplicadas** de reenvios (window `ROW_NUMBER` por `id_venda`, mantendo o envio mais recente), cria `ano` e `mes` e grava Parquet particionado.
- **Dimensões:** lê `raw/dimensoes/` e mantém só a **carga mais recente**.
- Gravação em `overwrite`: reexecutar não duplica dados.

Código: [`glue/transformar_vendas.py`](glue/transformar_vendas.py) · parâmetro do job: `--BUCKET`

### 7. Catálogo e consulta — Crawler + Athena
O crawler `carrega-vendas` lê os 4 caminhos de `refined/` e cria as tabelas no database `vendas_db`. No Athena, as consultas cruzam a fato com as dimensões: faturamento por fornecedor, top produtos, região e tipo de loja, vendas por hora.
Consultas: [`athena/consultas.sql`](athena/consultas.sql)

### 8. Orquestração e agendamento
- **Step Functions** (`pipeline-vendas`): Lambda das dimensões → Glue Job (**espera terminar**, integração `.sync`) → Crawler. Cada etapa só começa se a anterior deu certo.
- **EventBridge Scheduler**: todo dia às 6h, fuso `America/Sao_Paulo`.

Definição: [`orquestracao/pipeline_vendas.asl.json`](orquestracao/pipeline_vendas.asl.json)

---

## Segurança

- **Conta:** usuário IAM administrador no lugar do root, MFA e alerta de orçamento.
- **Menor privilégio:** cada Lambda e o Glue têm um role próprio, com acesso só às pastas e parâmetros que usam ([`iam/`](iam/)).

| Componente | Pode |
|---|---|
| `ingestao-dimensoes` | gravar em `raw/dimensoes/` · ler `/projeto-vendas/*` |
| `gerar-link-upload` | gravar em `raw/vendas/` · ler só o token |
| `validar-vendas` | ler `raw/vendas/` · gravar em `trusted/` e `quarentena/` |
| Glue Job e Crawler | ler `trusted/` e `raw/dimensoes/` · ler, gravar e apagar em `refined/` |

- **Segredos fora do código:** credenciais do Supabase e token do portal no Parameter Store (SecureString); localmente, só no `.env`, ignorado pelo Git.
- **Bucket privado:** todo o acesso público bloqueado; os fornecedores gravam só via URL pré-assinada.

---

## Como reproduzir

1. **Supabase:** crie um projeto e rode [`supabase/dimensoes.sql`](supabase/dimensoes.sql). Anote a URL do projeto e a chave secreta.
2. **Bucket:** no CloudShell, rode [`infra/criar_bucket.sh`](infra/criar_bucket.sh) (troque o nome do bucket, que precisa ser único).
3. **Parameter Store** (em `sa-east-1`):

   | Nome | Tipo |
   |---|---|
   | `/projeto-vendas/supabase_url` | String (sem `/rest/v1` no final) |
   | `/projeto-vendas/supabase_chave` | SecureString |
   | `/projeto-vendas/token_portal` | SecureString (gere com `python -c "import secrets; print(secrets.token_urlsafe(32))"`) |

4. **Lambdas** (Python, role próprio com a política de [`iam/`](iam/)):

   | Função | Variáveis de ambiente | Gatilho | Timeout |
   |---|---|---|---|
   | `ingestao-dimensoes` | `BUCKET`, `TABELAS=fornecedores,lojas,produtos`, `PARAM_URL`, `PARAM_CHAVE` | — (Step Functions) | 30 s |
   | `gerar-link-upload` | `BUCKET`, `FORNECEDORES=alfa,bela,sabor,movimento,papiro`, `PARAM_TOKEN` | API Gateway (HTTP API) | padrão |
   | `validar-vendas` | — (o bucket vem no evento) | S3: prefixo `raw/vendas/`, sufixo `.csv` | 1 min |

5. **Simulador:** em `simulador_fornecedor/`, copie `.env.exemplo` para `.env`, preencha `URL_API` e `TOKEN`, e rode:
   ```bash
   python gerar_vendas.py --com-erros
   python enviar_todos.py
   ```
6. **Glue:** role com `AWSGlueServiceRole` + [`iam/glue_job_e_crawler.json`](iam/glue_job_e_crawler.json); database `vendas_db`; job Spark com o script do Glue (G.1X, 2 workers, bookmark desligado, `--BUCKET`); crawler nos 4 caminhos de `refined/` (sem credenciais do Lake Formation).
7. **Athena:** local de resultados em `s3://<bucket>/athena-resultados/`.
8. **Step Functions + Scheduler:** importe [`orquestracao/pipeline_vendas.asl.json`](orquestracao/pipeline_vendas.asl.json) e agende `cron(0 6 * * ? *)` no fuso `America/Sao_Paulo`.

---

## Estrutura do repositório

```
├── infra/criar_bucket.sh                 # bucket + camadas via AWS CLI
├── supabase/dimensoes.sql                # tabelas de dimensão e dados de exemplo
├── lambdas/
│   ├── ingestao_dimensoes/               # API do Supabase -> raw/dimensoes
│   ├── gerar_link_upload/                # token -> URL pré-assinada
│   └── validar_vendas/                   # raw/vendas -> trusted | quarentena
├── glue/transformar_vendas.py            # trusted/raw -> refined (Parquet)
├── orquestracao/pipeline_vendas.asl.json # Step Functions
├── athena/consultas.sql                  # consultas de análise
├── iam/                                  # políticas de menor privilégio
└── simulador_fornecedor/                 # gerador e envio de CSVs
```

---

## Decisões técnicas e aprendizados

- **Lambda × Glue:** Lambda para trabalho pequeno e por evento (uma API, um arquivo por vez); Glue (Spark) para o processamento em lote de tudo junto.
- **Step Functions × Glue Workflow:** o Glue Workflow orquestra só jobs e crawlers; como o fluxo começa por uma Lambda, o Step Functions junta tudo numa sequência com dependência entre as etapas.
- **URL pré-assinada:** o bucket continua privado, o fornecedor não escolhe o destino e não há limite de tamanho do API Gateway.
- **Endpoint regional do S3:** em buckets novos fora de `us-east-1`, o endpoint global responde `307 TemporaryRedirect` e invalida a assinatura do link; a Lambda gera a URL com o endpoint regional.
- **Quarentena por linha:** o arquivo não é rejeitado inteiro por causa de poucas linhas ruins, e cada erro fica explicado em `motivo_erro`.
- **Parquet × formatos de tabela:** hoje o `refined` é Parquet com `overwrite`. Com cargas incrementais e consultas durante a carga, o próximo passo seria **Apache Iceberg** (nativo no Athena), com `MERGE` e transações.

---

## Custos

Com o volume do projeto, Lambda, API Gateway e Step Functions ficam no nível gratuito. O maior custo é o Glue Job e o Crawler: alguns centavos por execução, cerca de US$ 2 a 3 por mês com execução diária. O agendamento pode ser desativado no Scheduler sem apagar nada.

## Limitações conhecidas

O projeto foi feito para estudo e portfólio. Num ambiente de produção, estes pontos precisariam de atenção:

| Limitação | Impacto | Como resolver |
|---|---|---|
| Um único token para todos os fornecedores | quem tem o token pode enviar arquivo em nome de outro fornecedor | um token por fornecedor, com o fornecedor descoberto pelo token (ou autorizador do API Gateway / Cognito) |
| Falhas não geram alerta | um erro na validação ou no pipeline passa despercebido | alerta por e-mail (SNS) no Step Functions e DLQ na Lambda de validação |
| A validação não confere as dimensões | aceita produto inexistente ou de outro fornecedor | checar `id_produto` e `id_loja` contra as dimensões do `refined` |
| Reprocessamento completo a cada execução | custo e tempo crescem com o histórico | carga incremental com Iceberg e `MERGE` |
| Infraestrutura criada pelo console | ambiente difícil de recriar do zero | Terraform ou CloudFormation |
| Step Functions sem retry e com role amplo | falhas momentâneas interrompem o pipeline | `Retry`/`Catch` nas etapas e role de menor privilégio |
| Dimensões sem histórico no `refined` | não dá para analisar vendas com o cadastro da época | dimensões SCD tipo 2 |

