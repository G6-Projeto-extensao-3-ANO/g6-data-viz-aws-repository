import os
from pathlib import Path


SCRIPT_CONFIG = Path(__file__).with_name("telemetria_veicular.json")
ATHENA_ENV = Path(__file__).resolve().parents[3] / "athena" / "athena.env"
DOCKER_ENV = Path(__file__).resolve().parents[2] / ".env"


def load_environment():
    for config_path in (DOCKER_ENV, ATHENA_ENV):
        if not config_path.is_file():
            continue
        for line_number, raw_line in enumerate(
            config_path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            key, separator, value = line.partition("=")
            if not separator or not key.strip():
                raise ValueError(
                    f"Configuracao invalida em {config_path}:{line_number}"
                )
            os.environ.setdefault(key.strip(), value.strip())


def load_telemetry_dataset(path=None):
    import json

    configured_path = path or os.getenv("TELEMETRIA_DATASET_CONFIG") or SCRIPT_CONFIG
    dataset_path = Path(configured_path)
    try:
        return json.loads(dataset_path.read_text(encoding="utf-8"))
    except OSError as error:
        raise RuntimeError(
            f"Nao foi possivel ler o dataset de telemetria {dataset_path}: {error}"
        ) from error
    except json.JSONDecodeError as error:
        raise RuntimeError(
            f"Dataset de telemetria invalido em {dataset_path}: {error}"
        ) from error


def classificar_status(dados, dataset):
    if dados.get("cenario") != "normal":
        return "SUSPECT"

    metricas = dados.get("metricas")
    if not isinstance(metricas, dict):
        return "SUSPECT"

    limites = dataset["limites"]

    def dentro_dos_limites(valor, campo):
        minimo, maximo = limites[campo]
        return (
            isinstance(valor, (int, float))
            and not isinstance(valor, bool)
            and minimo <= valor <= maximo
        )

    pressao_oleo = metricas.get("pressao_oleo")
    temperatura = metricas.get("temperatura_arrefecimento")
    rpm = metricas.get("rpm_motor")
    if not all(isinstance(item, dict) for item in (pressao_oleo, temperatura, rpm)):
        return "SUSPECT"
    if not (
        dentro_dos_limites(pressao_oleo.get("pressao_oleo_bar"), "pressao_oleo_bar")
        and dentro_dos_limites(
            temperatura.get("temperatura_arrefecimento_c"),
            "temperatura_arrefecimento_c",
        )
        and dentro_dos_limites(rpm.get("rotacao_motor_rpm"), "rotacao_motor_rpm")
    ):
        return "SUSPECT"

    pneus = metricas.get("temperatura_pressao_pneu")
    freios = metricas.get("temperatura_freio")
    if not isinstance(pneus, dict) or not isinstance(freios, dict):
        return "SUSPECT"
    for posicao in ("de", "dd", "te", "td"):
        pneu = pneus.get(posicao)
        freio = freios.get(posicao)
        if not isinstance(pneu, dict) or not isinstance(freio, dict):
            return "SUSPECT"
        if not (
            dentro_dos_limites(pneu.get("temperatura_pneu_c"), "temperatura_pneu_c")
            and dentro_dos_limites(pneu.get("pressao_pneu_bar"), "pressao_pneu_bar")
            and dentro_dos_limites(pneu.get("tensao_pressao_v"), "tensao_pressao_v")
            and dentro_dos_limites(
                freio.get("temperatura_freio_c"), "temperatura_freio_c"
            )
        ):
            return "SUSPECT"

    return "OK"
