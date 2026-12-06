# Provisionamento do Athena

O deploy executa `provisionar_athena.py` antes de iniciar os containers do
Grafana. O script carrega `athena.env`, cria/verifica os buckets de dados e de
resultados, executa a criacao do banco e da tabela e aguarda cada query
terminar em `SUCCEEDED`. O arquivo `telemetria.sql` descreve o JSON publicado
pelo simulador e gravado pela API. Se a tabela ja existir sem a coluna `status`,
o provisionador a adiciona sem remover dados.

## Execucao manual

Na raiz do repositorio:

```bash
python3 infrastructure/athena/provisionar_athena.py
```

Requer Python 3, AWS CLI instalado e credenciais disponiveis por perfil AWS,
variaveis padrao `AWS_*` ou IAM role. A identidade precisa poder verificar e
criar os buckets, executar queries Athena e ler/escrever no Glue Data Catalog,
além de gravar os resultados no bucket de saida. A role da EC2 tambem precisa
permitir que a API grave telemetria no bucket de dados e que o Grafana leia a
tabela e os resultados Athena.

`athena.env` centraliza regiao, bucket/prefixo dos dados, catalog, banco,
tabela, workgroup e destino dos resultados. Variaveis de ambiente ja
definidas prevalecem sobre os valores do arquivo. O prefixo `S3_BUCKET_PREFIX`
pode ficar vazio para gravar/consultar a raiz do bucket; no deploy integrado o
valor padrao e `raw`.

## Validacao

No console SQL do Athena ou pelo datasource do Grafana:

```sql
SELECT * FROM metatron_db.telemetria LIMIT 10;
```

O database, tabela, catalog, workgroup e localizacao de resultados estao
alinhados com os dois datasources provisionados do Grafana. O workgroup
`primary` precisa permitir a gravacao no destino configurado.
