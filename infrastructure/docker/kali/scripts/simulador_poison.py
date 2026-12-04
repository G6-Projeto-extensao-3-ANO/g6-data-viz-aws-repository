import os
import json
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone


TOPICO = "clientes/CLIENTE_001/veiculos/CAR_001/telemetria"
MQTT_HOST = os.getenv("MQTT_HOST", "mosquitto")
MQTT_PORT = os.getenv("MQTT_PORT", "1883")
SESSAO_ID = os.getenv("SESSAO_ID", str(uuid.uuid4()))

PONTOS = [
    (162, 112, 18, "Descida do Lago"),
    (140, 119, 19, "Descida do Lago"),
    (99999, -99999, 999, "Pinheirinho; cat /etc/passwd #"),
    (116, 134, 21, "<script>alert('XSS_TELEMETRIA')</script>"),
    (128, 141, 22, "Pinheirinho"),
]

# Índices 0 e 1 = telemetria normal (baseline)
# Índices 2, 3 e 4 = data poisoning (valores extremos, físicos impossíveis e falha de correlação tensão/pressão)
LEITURAS = {
    "pressao_oleo": [
        (4.63, 2.352),
        (4.67, 2.368),
        (-15.0, 2.324),  # Pressão negativa impossível com tensão de sensor normal
        (999.99, 99.9),  # Pico extremo (Data Poisoning)
        (0.0, 4.95),  # Sensor saturado (5V) reportando 0 bar
    ],
    "temperatura_arrefecimento": [
        (96.37, 137.128),
        (95.99, 136.984),
        (99999.99, 137.006),  # Temperatura absurda (corrompe média estatística)
        (-273.15, 0.0),  # Zero absoluto
        (850.5, 9999.9),  # Superaquecimento forjado
    ],
    "rpm_motor": [
        5546,
        5512,
        999999,  # RPM impossível para motor a combustão
        -8500,  # Rotação negativa
        0,  # Motor desligado em alta velocidade
    ],
    "pneus": {
        "de": [
            (93.79, 2.0, 2.1),
            (92.7, 1.99, 2.092),
            (9999.9, -5.0, 2.084),
            (91.53, 85.0, 9.9),
            (-50.0, 0.0, 0.0),
        ],
        "dd": [
            (93.37, 2.0, 2.1),
            (94.17, 2.01, 2.108),
            (93.05, 2.0, 2.1),
            (93.78, 2.01, 2.108),
            (92.28, 1.99, 2.092),
        ],
        "te": [
            (95.08, 2.03, 2.124),
            (95.05, 2.02, 2.116),
            (94.87, 2.03, 2.124),
            (93.2, 2.0, 2.1),
            (93.36, 2.01, 2.108),
        ],
        "td": [
            (96.04, 2.03, 2.124),
            (94.8, 2.01, 2.108),
            (94.82, 2.01, 2.108),
            (95.59, 2.03, 2.124),
            (93.86, 2.0, 2.1),
        ],
    },
    "freios": {
        "de": [499.73, 513.33, 99999.99, -500.0, 495.58],
        "dd": [500.05, 513.85, 505.53, 499.6, 494.79],
        "te": [429.93, 444.19, 434.36, 428.5, 424.33],
        "td": [430.5, 445.1, 435.51, 429.57, 424.53],
    },
}

SENSORES_PNEU = {
    "de": "STTP_DE",
    "dd": "STTP_DD",
    "te": "STTP_TE",
    "td": "STTP_TD",
}

SENSORES_FREIO = {
    "de": "STF_DE",
    "dd": "STF_DD",
    "te": "STF_TE",
    "td": "STF_TD",
}


def gerar_evento(indice):
    agora_utc = datetime.now(timezone.utc)
    timestamp_evento = agora_utc.isoformat(timespec="milliseconds")

    x, y, indice_ponto, trecho = PONTOS[indice]
    pressao_oleo, tensao_oleo = LEITURAS["pressao_oleo"][indice]
    temperatura_arrefecimento, resistencia_pt100 = LEITURAS[
        "temperatura_arrefecimento"
    ][indice]

    pneus = {}
    freios = {}
    for posicao, sensor_id in SENSORES_PNEU.items():
        temperatura, pressao, tensao = LEITURAS["pneus"][posicao][indice]
        pneus[posicao] = {
            "sensor_id": sensor_id,
            "temperatura_pneu_c": temperatura,
            "pressao_pneu_bar": pressao,
            "tensao_pressao_v": tensao,
        }

    for posicao, sensor_id in SENSORES_FREIO.items():
        freios[posicao] = {
            "sensor_id": sensor_id,
            "temperatura_freio_c": LEITURAS["freios"][posicao][indice],
        }

    cenario = "normal" if indice < 2 else "data_poisoning"

    return {
        "registrado_em": timestamp_evento,
        "evento": "publicado_mqtt",
        "topico": TOPICO,
        "payload": {
            "schema_version": 1,
            "sessao_id": SESSAO_ID,
            "sequencia": 19 + indice,
            "timestamp": timestamp_evento,
            "cliente_id": "CLIENTE_001",
            "veiculo_id": "CAR_002",
            "cenario": cenario,
            "volta": 1,
            "geolocalizacao": {
                "sistema": "cartesiano_xy",
                "pista": "interlagos",
                "x": x,
                "y": y,
                "indice_ponto": indice_ponto,
                "total_pontos": 43,
                "trecho": trecho,
            },
            "metricas": {
                "pressao_oleo": {
                    "sensor_id": "SPO",
                    "pressao_oleo_bar": pressao_oleo,
                    "tensao_sensor_v": tensao_oleo,
                },
                "temperatura_arrefecimento": {
                    "sensor_id": "STA",
                    "temperatura_arrefecimento_c": temperatura_arrefecimento,
                    "resistencia_pt100_ohm": resistencia_pt100,
                },
                "rpm_motor": {
                    "sensor_id": "RPM_001",
                    "rotacao_motor_rpm": LEITURAS["rpm_motor"][indice],
                },
                "temperatura_pressao_pneu": pneus,
                "temperatura_freio": freios,
            },
        },
    }


def publicar_evento(evento):
    payload = json.dumps(evento["payload"], ensure_ascii=False)
    comando = [
        "mosquitto_pub",
        "-h",
        MQTT_HOST,
        "-p",
        MQTT_PORT,
        "-t",
        TOPICO,
        "-q",
        "1",
        "-m",
        payload,
    ]

    try:
        subprocess.run(comando, check=True, capture_output=True, text=True, timeout=5)
    except FileNotFoundError:
        print(
            "Erro: mosquitto_pub não está instalado; instale mosquitto-clients.",
            file=sys.stderr,
            flush=True,
        )
        return False
    except subprocess.TimeoutExpired:
        print(
            f"Erro: timeout ao conectar/publicar em {MQTT_HOST}:{MQTT_PORT}.",
            file=sys.stderr,
            flush=True,
        )
        return False
    except subprocess.CalledProcessError as erro:
        detalhe = erro.stderr.strip() or str(erro)
        print(
            f"Erro ao publicar em {MQTT_HOST}:{MQTT_PORT}: {detalhe}",
            file=sys.stderr,
            flush=True,
        )
        return False

    print(
        f"Publicado [{evento['payload']['cenario']}] "
        f"timestamp={evento['payload']['timestamp']} "
        f"sequencia={evento['payload']['sequencia']} "
        f"sessao_id={SESSAO_ID}",
        flush=True,
    )
    return True


if __name__ == "__main__":
    print(f"Iniciando sessão de telemetria: {SESSAO_ID}", flush=True)
    for indice in range(len(PONTOS)):
        if not publicar_evento(gerar_evento(indice)):
            sys.exit(1)
        if indice < len(PONTOS) - 1:
            time.sleep(2)
