import datetime
import json
import logging
import os
import sys
import time

import boto3
import paho.mqtt.client as mqtt
from botocore.exceptions import BotoCoreError, ClientError
from flask import Flask, jsonify, request

from config import classificar_status, load_environment, load_telemetry_dataset

load_environment()

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
REGIAO = os.getenv("AWS_DEFAULT_REGION")
NOME_BUCKET = os.getenv("S3_BUCKET_NAME")
PREFIXO_S3 = os.getenv("S3_BUCKET_PREFIX", "").strip("/")
MQTT_HOST = os.getenv("MQTT_HOST")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
MQTT_TOPICO = os.getenv("MQTT_TOPIC")
MQTT_CLIENT_ID = os.getenv("MQTT_CLIENT_ID", "api-ingestao")
API_HOST = os.getenv("API_HOST", "0.0.0.0")
API_PORT = int(os.getenv("API_PORT", "5000"))
INGESTION_MODE = os.getenv("INGESTION_MODE", "http").lower()

if not REGIAO:
    raise ValueError("AWS_DEFAULT_REGION deve ser configurada em runtime.")
if not NOME_BUCKET:
    raise ValueError("S3_BUCKET_NAME deve ser configurado em runtime.")

s3_client = boto3.client("s3", region_name=REGIAO)
logger = logging.getLogger("mqtt_ingestion")
dataset = load_telemetry_dataset()
app = Flask(__name__)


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
    dados["status"] = classificar_status(dados, dataset)

    nome_arquivo = f"telemetria_{agora.strftime('%Y%m%d%H%M%S%f')}.json"
    caminho_s3 = f"{PREFIXO_S3}/{nome_arquivo}" if PREFIXO_S3 else nome_arquivo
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
    if INGESTION_MODE == "mqtt":
        return main_mqtt()
    if INGESTION_MODE != "http":
        raise ValueError("INGESTION_MODE deve ser 'http' ou 'mqtt'.")

    configurar_logging()
    registrar(
        "ingestion.starting",
        logging.INFO,
        "Iniciando API HTTP de ingestão",
        s3_bucket=NOME_BUCKET,
        s3_prefix=PREFIXO_S3,
        aws_region=REGIAO,
    )
    app.run(host=API_HOST, port=API_PORT, threaded=True)
    return 0


@app.get("/health")
def healthcheck():
    return jsonify({"status": "ok"}), 200


@app.post("/telemetria")
def ingerir_http():
    dados = request.get_json(silent=True)
    if not isinstance(dados, dict):
        return jsonify({"error": "Payload JSON deve ser um objeto."}), 400

    try:
        caminho_s3 = salvar_telemetria(dados)
    except (BotoCoreError, ClientError) as erro:
        registrar(
            "s3.write_failed",
            logging.ERROR,
            "Falha ao persistir telemetria recebida por HTTP",
            exc_info=True,
            error=str(erro),
        )
        return jsonify({"error": "Falha ao persistir telemetria."}), 503

    registrar(
        "s3.write_succeeded",
        logging.INFO,
        "Telemetria HTTP persistida no S3",
        s3_key=caminho_s3,
        status=dados["status"],
    )
    return jsonify({"s3_key": caminho_s3, "status": dados["status"]}), 201


def main_mqtt():
    if not MQTT_HOST or not MQTT_TOPICO:
        raise ValueError("MQTT_HOST e MQTT_TOPIC são obrigatórios no modo MQTT.")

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
        client_id=MQTT_CLIENT_ID,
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
