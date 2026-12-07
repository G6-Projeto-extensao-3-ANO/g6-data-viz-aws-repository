# Deploy da telemetria e do Grafana

## Deploy automatizado

O fluxo oficial continua sendo o GitHub Actions: execute `Deploy Application`
ou deixe-o ser disparado após `Infrastructure`. O workflow provisiona os
buckets e o banco/tabela Athena antes de iniciar o Compose; API, broker,
simulador e Grafana sobem juntos depois. A EC2 precisa de uma instance profile
com acesso ao S3 de dados e aos recursos Athena/Glue/S3 usados pelo Grafana.

Cada execução de `Deploy Application` para os containers e apaga os objetos
somente em `s3://<S3_BUCKET_NAME>/raw/`. Em seguida, a API recebe 288 eventos
gerados pelo simulador, com timestamps de evento distribuídos em intervalos de
5 minutos ao longo de 24 horas; depois, o Compose sobe normalmente e inicia o
simulador contínuo. A ingestão grava o horário real em `timestamp_ingestao`,
enquanto os painéis de tendência usam o `timestamp` simulado do evento. O bucket
de resultados do Athena e outros prefixos não são apagados. O workflow exige
que `S3_BUCKET_PREFIX` seja exatamente `raw` e que as credenciais de deploy
tenham `s3:ListBucket` e `s3:DeleteObject` nesse prefixo.

Para executar localmente, a partir da raiz do repositorio:

```bash
cp infrastructure/docker/.env.example infrastructure/docker/.env
# Preencha AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY e os segredos do Grafana.
python3 infrastructure/athena/provisionar_athena.py
# Este comando local não limpa o S3 nem carrega o histórico automaticamente.
docker compose --env-file infrastructure/docker/.env \
  -f infrastructure/docker/compose.yml up -d --build
```

Para executar manualmente apenas a carga histórica local, com a API acessível:

```bash
docker compose --env-file infrastructure/docker/.env \
  -f infrastructure/docker/compose.yml \
  --profile deploy-seed run --rm --build seed_history
```

Esse comando envia eventos à API e grava no S3; não o execute se não quiser
alterar os dados. O reset e a carga automática são feitos pelo workflow de
deploy.

O provisionador usa a cadeia padrao do AWS CLI. A API e o datasource Athena
usam as variaveis AWS do `.env` ou, na EC2, a instance profile. Um perfil AWS
local nao e montado automaticamente dentro dos containers. O arquivo `.env`
nao deve ser versionado. Seus nomes de variaveis estao em `.env.example`;
`athena.env` centraliza os defaults do projeto.
O `.env` anterior foi removido do indice Git, mas isso nao apaga seu conteudo
do historico: rotacione chaves AWS e senhas que tenham sido versionadas antes.

## Fluxo e dados

- `api_ingestao.py` recebe JSON por Flask em `/telemetria`, classifica os
  valores como `OK` ou `SUSPECT` e grava cada evento como JSON no bucket e
  prefixo configurados por `S3_BUCKET_NAME` e `S3_BUCKET_PREFIX`.
- `simulador_poison.py` carrega `telemetria_veicular.json` e publica amostras
  veiculares ao endpoint configurado em `API_URL`. Defina
  `SIMULATOR_TRANSPORT=mqtt` para usar o broker interno e `MQTT_TOPIC`.
- `seed_history.py` reutiliza o gerador e o endpoint HTTP do simulador para
  criar a janela histórica de 24 horas no deploy; usa todas as amostras em
  rotação e nao altera o arquivo de origem.
- O dataset cobre `normal`, `command_injection`, `data_poisoning` e `xss`.
  `command_injection` e `xss` usam marcadores inertes: o simulador registra
  eventos para a dashboard, mas nao executa comandos nem scripts.
  Leituras normais sao enviadas antes dos eventos suspeitos; por padrao, o
  simulador aguarda 60 segundos entre ciclos, alem dos 2 segundos entre
  amostras. Ajuste `SIMULATOR_INTERVAL_SECONDS` no `.env` para mudar a pausa.
- O simulador tenta todas as amostras do ciclo mesmo se alguma publicacao
  falhar; ao final, encerra com erro para que o Compose possa reinicia-lo.
- Mosquitto e suas portas ficam apenas na rede Docker interna. Os exemplos de
  telemetria legitima alimentam os indicadores de estado; os eventos
  adulterados sao classificados como `SUSPECT` e aparecem separados.
- O DDL Athena esta em `../athena/telemetria.sql`. O datasource provisionado
  `Athena-Metatron` usa `ATHENA_CATALOG`, `ATHENA_DATABASE`,
  `ATHENA_WORKGROUP` e `ATHENA_OUTPUT_LOCATION`.
- O dashboard `Telemetria veicular - Athena (SEC)` mantem os indicadores atuais
  filtrados por `status = 'OK'`; os dados `SUSPECT` aparecem no painel de
  eventos suspeitos.

## Validacao

Consulte dados diretamente no Athena:

```sql
SELECT * FROM metatron_db.telemetria LIMIT 10;

SELECT status, COUNT(*) AS eventos
FROM metatron_db.telemetria
GROUP BY status;
```

Confirme o endpoint da API e o estado dos containers:

```bash
docker compose -f infrastructure/docker/compose.yml ps
curl http://localhost:3333/api/health
```

Para as metricas veiculares, acesse `http://localhost:3333`, abra **Connections
> Data sources** e teste `Athena-Metatron`. O dashboard de telemetria deve
aparecer no Grafana sec. O `grafana_app` na porta 3000 conserva seu datasource
e seus dashboards anteriores; as credenciais AWS agora sao lidas do `.env`, em
vez de ficarem gravadas no YAML.

Os botoes/consultas Athena incorrem custo de varredura S3. Use faixas de tempo
pequenas e mantenha o bucket de resultados configurado.

## Limites atuais da POC

O container Kali ainda herda do Compose anterior o modo privilegiado, a porta
VNC publicada e uma senha configurada diretamente no arquivo. Restrinja essa
porta a uma rede confiavel e substitua essa credencial antes de usar fora do
laboratorio. A automacao adicionada nao executa Hydra/Metasploit nem integra
Gemini/Grok: ainda faltam evidencias controladas contra Mosquitto/CVE-2017-7650
e uma camada de IA com tratamento seguro dos logs.
