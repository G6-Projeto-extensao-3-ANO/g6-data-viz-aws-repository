import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "infrastructure" / "docker" / "kali" / "scripts"
DATASET_FILE = SCRIPTS / "telemetria_veicular.json"
os.environ["TELEMETRIA_DATASET_CONFIG"] = str(DATASET_FILE)
sys.path.insert(0, str(SCRIPTS))

from config import classificar_status, load_telemetry_dataset
from simulador_poison import DATASET, gerar_evento


class TelemetryStatusTests(unittest.TestCase):
    def test_project_dataset_classifies_normal_and_poisoned_events(self):
        dataset = load_telemetry_dataset(DATASET_FILE)

        for index, sample in enumerate(DATASET["samples"]):
            with self.subTest(scenario=sample["cenario"], index=index):
                expected = "OK" if sample["cenario"] == "normal" else "SUSPECT"
                self.assertEqual(
                    classificar_status(gerar_evento(index), dataset),
                    expected,
                )

    def test_malformed_nested_metrics_are_suspect(self):
        dataset = load_telemetry_dataset(DATASET_FILE)
        event = gerar_evento(0)
        event["metricas"]["rpm_motor"] = None

        self.assertEqual(classificar_status(event, dataset), "SUSPECT")

    def test_boolean_measurement_is_not_accepted_as_numeric(self):
        dataset = load_telemetry_dataset(DATASET_FILE)
        event = gerar_evento(0)
        event["metricas"]["pressao_oleo"]["pressao_oleo_bar"] = True

        self.assertEqual(classificar_status(event, dataset), "SUSPECT")

    def test_blank_dataset_path_uses_packaged_dataset(self):
        with patch.dict(os.environ, {"TELEMETRIA_DATASET_CONFIG": ""}):
            dataset = load_telemetry_dataset()

        self.assertEqual(len(dataset["samples"]), len(DATASET["samples"]))


if __name__ == "__main__":
    unittest.main()
