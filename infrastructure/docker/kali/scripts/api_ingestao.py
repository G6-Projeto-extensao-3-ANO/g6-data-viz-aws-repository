import datetime
import json
import logging
import os
import sys
import time

import boto3
import paho.mqtt.client as mqtt
from botocore.exceptions import BotoCoreError, ClientError

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
REGIAO = os.getenv("AWS_DEFAULT_REGION", "us-east-1")
NOME_BUCKET = os.getenv("S3_BUCKET_NAME", "g6-03-bucket-raw")
PREFIXO_S3 = os.getenv("S3_BUCKET_PREFIX", "dev-sec-ops/raw")
MQTT_HOST = os.getenv("MQTT_HOST", "mosquitto")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
MQTT_TOPICO = os.getenv("MQTT_TOPIC", "clientes/+/veiculos/+/telemetria")

s3_client = boto3.client("s3", region_name=REGIAO)
logger = logging.getLogger("mqtt_ingestion")


class JsonFormatter(logging.Formatter):
    def format(self, record):
        entrada = {
            "timestamp": datetime.datetime.fromtimestamp(
                record.created, datetime.timezone.utc
            ).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "event": getattr(record, "event", "log"),
            "message": record.getMessage(),
        }
        contexto = getattr(record, "context", None)
        if contexto:
            entrada["context"] = contexto
        if record.exc_info:
            entrada["exception"] = self.formatException(record.exc_info)
        return json.dumps(entrada, ensure_ascii=False, default=str)


def configurar_logging():
    nivel = logging.getLevelName(LOG_LEVEL)
    if not isinstance(nivel, int):
        raise ValueError(f"LOG_LEVEL inválido: {LOG_LEVEL}")

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logger.handlers.clear()
    logger.addHandler(handler)
    logger.setLevel(nivel)
    logger.propagate = False


def registrar(evento, nivel, mensagem, *, exc_info=False, **contexto):
    logger.log(
        nivel,
        mensagem,
        extra={"event": evento, "context": contexto},
        exc_info=exc_info,
    )


def salvar_telemetria(dados):
    agora = datetime.datetime.now(datetime.timezone.utc)
    dados["timestamp_ingestao"] = agora.isoformat()

    caminho_s3 = f"{PREFIXO_S3}/telemetria_{agora.strftime('%Y%m%d%H%M%S%f')}.json"
    s3_client.put_object(
        Bucket=NOME_BUCKET,
        Key=caminho_s3,
        Body=json.dumps(dados) + "\n",
        ContentType="application/json",
    )
    return caminho_s3


def contexto_mensagem(mensagem, dados=None):
    contexto = {
        "topic": mensagem.topic,
        "message_id": mensagem.mid,
        "qos": mensagem.qos,
        "payload_bytes": len(mensagem.payload),
    }
    if dados:
        for campo in (
            "schema_version",
            "sessao_id",
            "sequencia",
            "cliente_id",
            "veiculo_id",
        ):
            if campo in dados:
                contexto[campo] = dados[campo]
    return contexto


def confirmar_mensagem(client, estado, mensagem, contexto):
    resultado = client.ack(mensagem.mid, mensagem.qos)
    if resultado != mqtt.MQTT_ERR_SUCCESS:
        estado["erro"] = f"MQTT ACK retornou código {resultado}"
        registrar(
            "mqtt.ack_failed",
            logging.ERROR,
            estado["erro"],
            **contexto,
        )
        client.disconnect()
        return

    registrar(
        "mqtt.acknowledged",
        logging.DEBUG,
        "Mensagem confirmada ao broker",
        **contexto,
    )


def receber_mensagem(client, estado, mensagem):
    contexto = contexto_mensagem(mensagem)
    registrar(
        "mqtt.message_received",
        logging.INFO,
        "Mensagem recebida",
        **contexto,
    )

    try:
        dados = json.loads(mensagem.payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as erro:
        registrar(
            "mqtt.payload_invalid",
            logging.WARNING,
            "Payload não é JSON UTF-8 válido; mensagem descartada",
            error=str(erro),
            **contexto,
        )
        confirmar_mensagem(client, estado, mensagem, contexto)
        return

    if not isinstance(dados, dict):
        registrar(
            "mqtt.payload_invalid",
            logging.WARNING,
            "Payload JSON deve ser um objeto; mensagem descartada",
            **contexto,
        )
        confirmar_mensagem(client, estado, mensagem, contexto)
        return

    contexto = contexto_mensagem(mensagem, dados)
    inicio = time.perf_counter()
    try:
        caminho_s3 = salvar_telemetria(dados)
    except (BotoCoreError, ClientError) as erro:
        estado["erro"] = f"Erro ao salvar no S3: {erro}"
        registrar(
            "s3.write_failed",
            logging.ERROR,
            "Falha ao persistir telemetria; mensagem não será confirmada",
            exc_info=True,
            **contexto,
        )
        client.disconnect()
        return

    contexto["s3_key"] = caminho_s3
    contexto["duration_ms"] = round((time.perf_counter() - inicio) * 1000, 2)
    registrar(
        "s3.write_succeeded",
        logging.INFO,
        "Telemetria persistida no S3",
        **contexto,
    )
    confirmar_mensagem(client, estado, mensagem, contexto)


def conectar(client, estado, flags, motivo, propriedades):
    if motivo != 0:
        estado["erro"] = f"Broker recusou a conexão MQTT: {motivo}"
        registrar(
            "mqtt.connection_rejected",
            logging.ERROR,
            estado["erro"],
            reason_code=str(motivo),
        )
        client.disconnect()
        return

    resultado, message_id = client.subscribe(MQTT_TOPICO, qos=1)
    if resultado != mqtt.MQTT_ERR_SUCCESS:
        estado["erro"] = f"Não foi possível assinar {MQTT_TOPICO}: {resultado}"
        registrar(
            "mqtt.subscribe_failed",
            logging.ERROR,
            estado["erro"],
            topic_filter=MQTT_TOPICO,
            result_code=resultado,
        )
        client.disconnect()
        return

    registrar(
        "mqtt.connected",
        logging.INFO,
        "Conectado ao broker MQTT",
        host=MQTT_HOST,
        port=MQTT_PORT,
        topic_filter=MQTT_TOPICO,
        qos=1,
        session_present=getattr(flags, "session_present", None),
    )
    registrar(
        "mqtt.subscribe_requested",
        logging.INFO,
        "Solicitação de assinatura enviada ao broker",
        message_id=message_id,
        topic_filter=MQTT_TOPICO,
        qos=1,
    )


def assinatura_confirmada(client, estado, message_id, codigos, propriedades):
    falhas = [
        str(codigo)
        for codigo in codigos
        if getattr(codigo, "is_failure", False)
    ]
    if falhas:
        estado["erro"] = f"Broker recusou assinatura MQTT: {falhas}"
        registrar(
            "mqtt.subscribe_rejected",
            logging.ERROR,
            estado["erro"],
            message_id=message_id,
            topic_filter=MQTT_TOPICO,
            reason_codes=falhas,
        )
        client.disconnect()
        return

    registrar(
        "mqtt.subscribe_ack",
        logging.INFO,
        "Broker confirmou assinatura",
        message_id=message_id,
        topic_filter=MQTT_TOPICO,
        reason_codes=[str(codigo) for codigo in codigos],
    )


def desconectado(client, estado, flags, motivo, propriedades):
    nivel = logging.WARNING if motivo != 0 else logging.INFO
    registrar(
        "mqtt.disconnected",
        nivel,
        "Conexão com broker MQTT encerrada",
        reason_code=str(motivo),
        error=estado.get("erro"),
    )


def falha_conexao(client, estado):
    registrar(
        "mqtt.connect_retry",
        logging.WARNING,
        "Falha ao conectar ao broker; cliente tentará reconectar",
        host=MQTT_HOST,
        port=MQTT_PORT,
    )


def main():
    configurar_logging()
    estado = {"erro": None}
    registrar(
        "ingestion.starting",
        logging.INFO,
        "Iniciando consumidor MQTT de telemetria",
        mqtt_host=MQTT_HOST,
        mqtt_port=MQTT_PORT,
        topic_filter=MQTT_TOPICO,
        qos=1,
        s3_bucket=NOME_BUCKET,
        s3_prefix=PREFIXO_S3,
        aws_region=REGIAO,
    )

    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id="api-ingestao",
        clean_session=False,
        manual_ack=True,
    )
    client.user_data_set(estado)
    client.on_connect = conectar
    client.on_message = receber_mensagem
    client.on_subscribe = assinatura_confirmada
    client.on_disconnect = desconectado
    client.on_connect_fail = falha_conexao

    try:
        registrar(
            "mqtt.connecting",
            logging.INFO,
            "Conectando ao broker MQTT",
            host=MQTT_HOST,
            port=MQTT_PORT,
        )
        client.connect(MQTT_HOST, MQTT_PORT, keepalive=60)
        client.loop_forever()
    except (OSError, mqtt.MQTTException) as erro:
        registrar(
            "mqtt.connect_failed",
            logging.ERROR,
            "Não foi possível iniciar conexão MQTT",
            exc_info=True,
            host=MQTT_HOST,
            port=MQTT_PORT,
            error=str(erro),
        )
        return 1

    codigo_saida = 1 if estado["erro"] else 0
    registrar(
        "ingestion.stopped",
        logging.ERROR if codigo_saida else logging.INFO,
        "Consumidor MQTT encerrado",
        exit_code=codigo_saida,
        error=estado["erro"],
    )
    return codigo_saida


if __name__ == "__main__":
    raise SystemExit(main())
