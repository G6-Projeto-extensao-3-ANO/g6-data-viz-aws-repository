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
from simulador_poison import DATASET, gerar_evento, main


class TelemetryStatusTests(unittest.TestCase):
    def test_dataset_covers_requested_simulation_scenarios(self):
        scenarios = {sample["cenario"] for sample in DATASET["samples"]}

        self.assertTrue(
            {"normal", "command_injection", "data_poisoning", "xss"}.issubset(
                scenarios
            )
        )

        data_poisoning_samples = [
            sample for sample in DATASET["samples"]
            if sample["cenario"] == "data_poisoning"
        ]
        self.assertTrue(data_poisoning_samples)
        self.assertTrue(
            any(sample["rpm_motor"] < 0 for sample in data_poisoning_samples)
        )
        self.assertFalse(
            any(sample["rpm_motor"] == 0 for sample in data_poisoning_samples)
        )

        command_injection = next(
            sample for sample in DATASET["samples"]
            if sample["cenario"] == "command_injection"
        )
        xss = next(sample for sample in DATASET["samples"] if sample["cenario"] == "xss")
        self.assertEqual(
            command_injection["geolocalizacao"]["trecho"],
            "COMMAND_INJECTION_TEST_MARKER",
        )
        self.assertEqual(xss["geolocalizacao"]["trecho"], "XSS_TEST_MARKER")

    def test_simulator_attempts_all_samples_after_a_publication_error(self):
        attempted = []

        def publish(event):
            attempted.append(event["cenario"])
            if len(attempted) == 1:
                raise RuntimeError("simulated publication failure")

        with (
            patch("simulador_poison.publicar_evento", side_effect=publish),
            patch("simulador_poison.REPEAT", False),
            patch("simulador_poison.time.sleep"),
        ):
            result = main()

        expected = [sample["cenario"] for sample in DATASET["samples"]]
        self.assertEqual(result, 1)
        self.assertEqual(attempted, expected)
        self.assertIn("normal", attempted)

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
