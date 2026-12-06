from datetime import datetime, timedelta, timezone

from simulador_poison import (
    API_URL,
    DATASET,
    REQUIRED_SCENARIOS,
    gerar_evento,
    publicar_http,
)

HISTORY_HOURS = 24
INTERVAL_MINUTES = 5
EVENT_COUNT = HISTORY_HOURS * 60 // INTERVAL_MINUTES


def main():
    samples = DATASET.get("samples")
    if not isinstance(samples, list) or not samples:
        raise ValueError("O dataset nao contem amostras de telemetria.")
    if not API_URL:
        raise ValueError("API_URL deve ser configurada para carregar o historico.")

    scenarios = {
        sample.get("cenario")
        for sample in samples
        if isinstance(sample, dict)
    }
    missing_scenarios = REQUIRED_SCENARIOS - scenarios
    if missing_scenarios:
        raise ValueError(
            "O dataset nao contem todos os cenarios obrigatorios: "
            + ", ".join(sorted(missing_scenarios))
        )

    sequencia_inicial = DATASET["sequencia_inicial"]
    inicio = datetime.now(timezone.utc) - timedelta(
        minutes=INTERVAL_MINUTES * (EVENT_COUNT - 1)
    )
    print(
        f"Carregando {EVENT_COUNT} eventos historicos em intervalos de "
        f"{INTERVAL_MINUTES} minutos.",
        flush=True,
    )

    for indice in range(EVENT_COUNT):
        evento = gerar_evento(indice % len(samples))
        evento["sequencia"] = sequencia_inicial + indice
        evento["timestamp"] = (
            inicio + timedelta(minutes=INTERVAL_MINUTES * indice)
        ).isoformat(timespec="milliseconds")
        publicar_http(evento)

    print("Carga historica concluida.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
