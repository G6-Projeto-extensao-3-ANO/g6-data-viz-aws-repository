CREATE EXTERNAL TABLE IF NOT EXISTS {{ATHENA_TABLE}} (
    schema_version INT,
    sessao_id STRING,
    sequencia INT,
    `timestamp` STRING,
    cliente_id STRING,
    veiculo_id STRING,
    cenario STRING,
    status STRING,
    volta INT,
    geolocalizacao STRUCT<
        sistema:STRING,
        pista:STRING,
        x:DOUBLE,
        y:DOUBLE,
        indice_ponto:INT,
        total_pontos:INT,
        trecho:STRING
    >,
    metricas STRUCT<
        pressao_oleo:STRUCT<
            sensor_id:STRING,
            pressao_oleo_bar:DOUBLE,
            tensao_sensor_v:DOUBLE
        >,
        temperatura_arrefecimento:STRUCT<
            sensor_id:STRING,
            temperatura_arrefecimento_c:DOUBLE,
            resistencia_pt100_ohm:DOUBLE
        >,
        rpm_motor:STRUCT<
            sensor_id:STRING,
            rotacao_motor_rpm:INT
        >,
        temperatura_pressao_pneu:STRUCT<
            de:STRUCT<
                sensor_id:STRING,
                temperatura_pneu_c:DOUBLE,
                pressao_pneu_bar:DOUBLE,
                tensao_pressao_v:DOUBLE
            >,
            dd:STRUCT<
                sensor_id:STRING,
                temperatura_pneu_c:DOUBLE,
                pressao_pneu_bar:DOUBLE,
                tensao_pressao_v:DOUBLE
            >,
            te:STRUCT<
                sensor_id:STRING,
                temperatura_pneu_c:DOUBLE,
                pressao_pneu_bar:DOUBLE,
                tensao_pressao_v:DOUBLE
            >,
            td:STRUCT<
                sensor_id:STRING,
                temperatura_pneu_c:DOUBLE,
                pressao_pneu_bar:DOUBLE,
                tensao_pressao_v:DOUBLE
            >
        >,
        temperatura_freio:STRUCT<
            de:STRUCT<sensor_id:STRING, temperatura_freio_c:DOUBLE>,
            dd:STRUCT<sensor_id:STRING, temperatura_freio_c:DOUBLE>,
            te:STRUCT<sensor_id:STRING, temperatura_freio_c:DOUBLE>,
            td:STRUCT<sensor_id:STRING, temperatura_freio_c:DOUBLE>
        >
    >,
    timestamp_ingestao STRING
)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
STORED AS INPUTFORMAT 'org.apache.hadoop.mapred.TextInputFormat'
OUTPUTFORMAT 'org.apache.hadoop.hive.ql.io.HiveIgnoreKeyTextOutputFormat'
LOCATION '{{S3_LOCATION}}'
