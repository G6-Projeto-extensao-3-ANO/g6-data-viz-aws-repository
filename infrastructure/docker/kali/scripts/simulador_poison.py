import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone

from config import load_environment, load_telemetry_dataset

load_environment()

MQTT_HOST = os.getenv("MQTT_HOST")
MQTT_PORT = os.getenv("MQTT_PORT")
MQTT_TOPIC = os.getenv("MQTT_TOPIC")
TRANSPORT = os.getenv("SIMULATOR_TRANSPORT", "http").lower()
API_URL = os.getenv("API_URL")
INTERVAL_SECONDS = int(os.getenv("SIMULATOR_INTERVAL_SECONDS", "60"))
REPEAT = os.getenv("SIMULATOR_REPEAT", "true").lower() in {"1", "true", "yes"}
SESSION_ID = os.getenv("SESSAO_ID", str(uuid.uuid4()))
DATASET = load_telemetry_dataset()
REQUIRED_SCENARIOS = {"normal", "command_injection", "data_poisoning", "xss"}


def gerar_evento(indice):
    amostra = DATASET["samples"][indice]
    sensores = DATASET["sensores"]
    agora = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    pneus = {}
    freios = {}

    for posicao, sensor_id in sensores["pneus"].items():
        temperatura, pressao, tensao = amostra["pneus"][posicao]
        pneus[posicao] = {
            "sensor_id": sensor_id,
            "temperatura_pneu_c": temperatura,
            "pressao_pneu_bar": pressao,
            "tensao_pressao_v": tensao,
        }

    for posicao, sensor_id in sensores["freios"].items():
        freios[posicao] = {
            "sensor_id": sensor_id,
            "temperatura_freio_c": amostra["freios"][posicao],
        }

    pressao_oleo, tensao_oleo = amostra["pressao_oleo"]
    temperatura_arrefecimento, resistencia_pt100 = amostra[
        "temperatura_arrefecimento"
    ]
    geolocalizacao = amostra["geolocalizacao"].copy()
    geolocalizacao["pista"] = DATASET["pista"]
    geolocalizacao["total_pontos"] = DATASET["total_pontos"]

    return {
        "schema_version": 1,
        "sessao_id": SESSION_ID,
        "sequencia": DATASET["sequencia_inicial"] + indice,
        "timestamp": agora,
        "cliente_id": DATASET["cliente_id"],
        "veiculo_id": DATASET["veiculo_id"],
        "cenario": amostra["cenario"],
        "volta": DATASET["volta"],
        "geolocalizacao": geolocalizacao,
        "metricas": {
            "pressao_oleo": {
                "sensor_id": sensores["pressao_oleo"],
                "pressao_oleo_bar": pressao_oleo,
                "tensao_sensor_v": tensao_oleo,
            },
            "temperatura_arrefecimento": {
                "sensor_id": sensores["temperatura_arrefecimento"],
                "temperatura_arrefecimento_c": temperatura_arrefecimento,
                "resistencia_pt100_ohm": resistencia_pt100,
            },
            "rpm_motor": {
                "sensor_id": sensores["rpm_motor"],
                "rotacao_motor_rpm": amostra["rpm_motor"],
            },
            "temperatura_pressao_pneu": pneus,
            "temperatura_freio": freios,
        },
    }


def publicar_http(evento):
    if not API_URL:
        raise ValueError("API_URL deve ser configurada para transporte HTTP.")
    requisicao = urllib.request.Request(
        API_URL,
        data=json.dumps(evento, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(requisicao, timeout=10) as resposta:
        if resposta.status != 201:
            raise RuntimeError(f"API respondeu HTTP {resposta.status}.")
        status = resposta.read().decode("utf-8")
    print(
        f"Publicado via HTTP [{evento['cenario']}] "
        f"sequencia={evento['sequencia']} sessao_id={SESSION_ID} "
        f"resposta={status}",
        flush=True,
    )


def publicar_mqtt(evento):
    if not MQTT_HOST or not MQTT_PORT or not MQTT_TOPIC:
        raise ValueError(
            "MQTT_HOST, MQTT_PORT e MQTT_TOPIC devem ser configurados."
        )
    comando = [
        "mosquitto_pub",
        "-h",
        MQTT_HOST,
        "-p",
        MQTT_PORT,
        "-t",
        MQTT_TOPIC,
        "-q",
        "1",
        "-m",
        json.dumps(evento, ensure_ascii=False),
    ]
    try:
        subprocess.run(comando, check=True, capture_output=True, text=True, timeout=5)
    except FileNotFoundError as error:
        raise RuntimeError("mosquitto_pub nao esta instalado.") from error
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(
            f"Timeout ao conectar/publicar em {MQTT_HOST}:{MQTT_PORT}."
        ) from error
    except subprocess.CalledProcessError as error:
        detalhe = error.stderr.strip() or str(error)
        raise RuntimeError(
            f"Falha ao publicar em {MQTT_HOST}:{MQTT_PORT}: {detalhe}"
        ) from error

    print(
        f"Publicado via MQTT [{evento['cenario']}] "
        f"sequencia={evento['sequencia']} sessao_id={SESSION_ID}",
        flush=True,
    )


def publicar_evento(evento):
    if TRANSPORT == "http":
        publicar_http(evento)
    elif TRANSPORT == "mqtt":
        publicar_mqtt(evento)
    else:
        raise ValueError("SIMULATOR_TRANSPORT deve ser 'http' ou 'mqtt'.")


def main():
    if not DATASET.get("samples"):
        raise ValueError("O dataset nao contem amostras de telemetria.")
    scenarios = {sample.get("cenario") for sample in DATASET["samples"]}
    missing_scenarios = REQUIRED_SCENARIOS - scenarios
    if missing_scenarios:
        raise ValueError(
            "O dataset nao contem todos os cenarios obrigatorios: "
            + ", ".join(sorted(missing_scenarios))
        )
    if INTERVAL_SECONDS < 0:
        raise ValueError("SIMULATOR_INTERVAL_SECONDS nao pode ser negativo.")

    print(f"Iniciando sessao de telemetria: {SESSION_ID}", flush=True)
    while True:
        failures = 0
        for indice in range(len(DATASET["samples"])):
            try:
                publicar_evento(gerar_evento(indice))
            except (
                OSError,
                RuntimeError,
                ValueError,
                urllib.error.URLError,
            ) as error:
                scenario = DATASET["samples"][indice].get("cenario", "desconhecido")
                print(
                    f"Erro ao publicar amostra [{scenario}]: {error}",
                    file=sys.stderr,
                )
                failures += 1
            if indice < len(DATASET["samples"]) - 1:
                time.sleep(2)

        if failures:
            print(
                f"Ciclo concluido com {failures} falha(s) de publicacao.",
                file=sys.stderr,
            )
            return 1
        if not REPEAT:
            return 0
        time.sleep(INTERVAL_SECONDS)


if __name__ == "__main__":
    raise SystemExit(main())
