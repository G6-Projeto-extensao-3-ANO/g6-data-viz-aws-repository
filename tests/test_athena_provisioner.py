import json
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import call, patch


ROOT = Path(__file__).resolve().parents[1]
ATHENA_DIR = ROOT / "infrastructure" / "athena"
sys.path.insert(0, str(ATHENA_DIR))

import provisionar_athena


class AthenaProvisionerTests(unittest.TestCase):
    def test_existing_table_without_status_gets_idempotent_migration(self):
        environment = {
            "AWS_DEFAULT_REGION": "us-east-1",
            "ATHENA_QUERY_TIMEOUT_SECONDS": "10",
            "S3_BUCKET_NAME": "data-bucket",
            "S3_BUCKET_PREFIX": "raw",
            "ATHENA_CATALOG": "AwsDataCatalog",
            "ATHENA_DATABASE": "telemetry_db",
            "ATHENA_TABLE": "telemetry",
            "ATHENA_WORKGROUP": "primary",
            "ATHENA_OUTPUT_BUCKET": "query-results",
            "ATHENA_OUTPUT_PREFIX": "results",
            "ATHENA_OUTPUT_LOCATION": "s3://query-results/results/",
        }

        with (
            patch.dict(os.environ, environment, clear=True),
            patch.object(provisionar_athena, "load_config"),
            patch.object(provisionar_athena, "ensure_bucket") as ensure_bucket,
            patch.object(
                provisionar_athena,
                "execute_query",
                side_effect=["database-query", "create-table-query", "columns-query", "alter-query"],
            ) as execute_query,
            patch.object(provisionar_athena, "get_table_columns", return_value={"scenario"}),
        ):
            self.assertEqual(provisionar_athena.main(), 0)

        self.assertEqual(
            ensure_bucket.call_args_list,
            [call("data-bucket", "us-east-1"), call("query-results", "us-east-1")],
        )
        queries = [item.args[0] for item in execute_query.call_args_list]
        self.assertIn("CREATE DATABASE IF NOT EXISTS telemetry_db", queries[0])
        self.assertIn("CREATE EXTERNAL TABLE IF NOT EXISTS telemetry", queries[1])
        self.assertIn("s3://data-bucket/raw/", queries[1])
        self.assertEqual(queries[2], "SHOW COLUMNS IN telemetry_db.telemetry")
        self.assertEqual(
            queries[3],
            "ALTER TABLE telemetry_db.telemetry ADD COLUMNS (status STRING)",
        )

    def test_query_polling_succeeds_or_reports_athena_failure(self):
        success = SimpleNamespace(
            stdout=json.dumps(
                {"QueryExecution": {"Status": {"State": "SUCCEEDED"}}}
            )
        )
        with patch.object(provisionar_athena, "run_aws", return_value=success):
            provisionar_athena.wait_for_query("query-id", "us-east-1", 1)

        failure = SimpleNamespace(
            stdout=json.dumps(
                {
                    "QueryExecution": {
                        "Status": {
                            "State": "FAILED",
                            "StateChangeReason": "invalid DDL",
                        }
                    }
                }
            )
        )
        with (
            patch.object(provisionar_athena, "run_aws", return_value=failure),
            self.assertRaisesRegex(RuntimeError, "FAILED: invalid DDL"),
        ):
            provisionar_athena.wait_for_query("query-id", "us-east-1", 1)


if __name__ == "__main__":
    unittest.main()
