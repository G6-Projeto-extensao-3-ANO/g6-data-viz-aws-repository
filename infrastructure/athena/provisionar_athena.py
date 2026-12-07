#!/usr/bin/env python3
"""Provisiona banco/tabela Athena antes de subir o Grafana.

Uso manual: python3 infrastructure/athena/provisionar_athena.py
Requer Python 3, AWS CLI no PATH e credenciais AWS pela cadeia padrao
(perfil local, variaveis AWS_* ou IAM role). Veja README.md neste diretorio.
"""

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path


CONFIG_FILE = Path(__file__).with_name("athena.env")
DOCKER_ENV_FILE = Path(__file__).parents[1] / "docker" / ".env"
DDL_FILE = Path(__file__).with_name("telemetria.sql")
POLL_INTERVAL_SECONDS = 5
IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def load_config():
    for config_file in (DOCKER_ENV_FILE, CONFIG_FILE):
        if not config_file.is_file():
            continue
        for line_number, raw_line in enumerate(
            config_file.read_text(encoding="utf-8").splitlines(), start=1
        ):
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            key, separator, value = line.partition("=")
            if not separator or not key.strip():
                raise RuntimeError(
                    f"Configuracao invalida em {config_file}:{line_number}"
                )
            os.environ.setdefault(key.strip(), value.strip())


def required_env(name, default=None):
    value = os.getenv(name, default)
    if value is None or not value.strip():
        raise ValueError(f"A variavel de ambiente {name} deve ser definida.")
    return value.strip()


def validate_identifier(name, value):
    if not IDENTIFIER_PATTERN.fullmatch(value):
        raise ValueError(
            f"{name} invalido: use somente letras, numeros e underscore, "
            "comecando por letra ou underscore."
        )
    return value


def run_aws(*arguments, check=True):
    try:
        result = subprocess.run(
            ["aws", *arguments],
            check=False,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError as error:
        raise RuntimeError(
            "AWS CLI nao encontrado. Instale e configure o AWS CLI antes "
            "de executar o provisionamento."
        ) from error

    if check and result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(
            f"AWS CLI falhou em '{arguments[0]}': {detail or 'erro sem detalhes'}"
        )
    return result


def verify_bucket_region(bucket, region):
    location = run_aws(
        "s3api",
        "get-bucket-location",
        "--bucket",
        bucket,
        "--region",
        region,
        "--query",
        "LocationConstraint",
        "--output",
        "text",
    ).stdout.strip()
    actual_region = "us-east-1" if location in {"", "None", "null"} else location
    if actual_region != region:
        raise RuntimeError(
            f"O bucket s3://{bucket} esta na regiao {actual_region}, "
            f"mas a configuracao pede {region}."
        )


def ensure_bucket(bucket, region):
    head = run_aws(
        "s3api",
        "head-bucket",
        "--bucket",
        bucket,
        "--region",
        region,
        check=False,
    )
    if head.returncode:
        create_arguments = [
            "s3api",
            "create-bucket",
            "--bucket",
            bucket,
            "--region",
            region,
        ]
        if region != "us-east-1":
            create_arguments.extend(
                [
                    "--create-bucket-configuration",
                    json.dumps({"LocationConstraint": region}),
                ]
            )
        creation = run_aws(*create_arguments, check=False)
        creation_error = creation.stderr.strip()
        if creation.returncode and "BucketAlreadyOwnedByYou" not in creation_error:
            raise RuntimeError(
                f"Nao foi possivel criar/verificar o bucket s3://{bucket}: "
                f"{creation_error or 'erro sem detalhes'}"
            )

    verify_bucket_region(bucket, region)


def wait_for_query(query_id, region, timeout_seconds):
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        response = run_aws(
            "athena",
            "get-query-execution",
            "--query-execution-id",
            query_id,
            "--region",
            region,
            "--output",
            "json",
        )
        query = json.loads(response.stdout)["QueryExecution"]
        status = query["Status"]
        state = status["State"]
        if state == "SUCCEEDED":
            print(f"Query Athena concluida: {query_id}")
            return
        if state in {"FAILED", "CANCELLED"}:
            reason = status.get("StateChangeReason", "sem detalhes")
            raise RuntimeError(f"Query Athena {state}: {reason}")
        time.sleep(POLL_INTERVAL_SECONDS)

    raise RuntimeError(
        f"Timeout aguardando a query Athena {query_id} "
        f"apos {timeout_seconds} segundos."
    )


def execute_query(
    query, *, catalog, database, workgroup, output_location, region, timeout_seconds
):
    context = {"Catalog": catalog}
    if database:
        context["Database"] = database

    query_id = run_aws(
        "athena",
        "start-query-execution",
        "--query-string",
        query,
        "--query-execution-context",
        json.dumps(context),
        "--result-configuration",
        json.dumps({"OutputLocation": output_location}),
        "--work-group",
        workgroup,
        "--region",
        region,
        "--query",
        "QueryExecutionId",
        "--output",
        "text",
    ).stdout.strip()
    if not query_id or query_id == "None":
        raise RuntimeError("Athena nao retornou um identificador para a query.")

    print(f"Query Athena iniciada: {query_id}")
    wait_for_query(query_id, region, timeout_seconds)
    return query_id


def get_table_columns(query_id, region):
    response = run_aws(
        "athena",
        "get-query-results",
        "--query-execution-id",
        query_id,
        "--region",
        region,
        "--output",
        "json",
    )
    rows = json.loads(response.stdout).get("ResultSet", {}).get("Rows", [])
    columns = set()
    for row in rows:
        cells = row.get("Data", [])
        if not cells:
            continue
        column_name = cells[0].get("VarCharValue", "").strip().lower()
        if column_name and column_name not in {"col_name", "# partition information"}:
            columns.add(column_name)
    return columns


def main():
    load_config()

    region = required_env("AWS_DEFAULT_REGION", "us-east-1")
    timeout_seconds = int(required_env("ATHENA_QUERY_TIMEOUT_SECONDS", "600"))
    if timeout_seconds <= 0:
        raise ValueError("ATHENA_QUERY_TIMEOUT_SECONDS deve ser maior que zero.")
    data_bucket = required_env("S3_BUCKET_NAME")
    data_prefix = os.getenv("S3_BUCKET_PREFIX", "").strip("/")
    catalog = validate_identifier(
        "ATHENA_CATALOG", required_env("ATHENA_CATALOG", "AwsDataCatalog")
    )
    database = validate_identifier(
        "ATHENA_DATABASE", required_env("ATHENA_DATABASE", "g6_glue_catalog_caio_2026")
    )
    table = validate_identifier(
        "ATHENA_TABLE", required_env("ATHENA_TABLE", "tb_raw_logs")
    )
    workgroup = required_env("ATHENA_WORKGROUP", "primary")
    output_bucket = required_env("ATHENA_OUTPUT_BUCKET", data_bucket)
    output_prefix = os.getenv("ATHENA_OUTPUT_PREFIX", "athena-results").strip("/")
    output_location = (
        f"s3://{output_bucket}/{output_prefix}/"
        if output_prefix
        else f"s3://{output_bucket}/"
    )
    configured_output_location = os.getenv("ATHENA_OUTPUT_LOCATION")
    if configured_output_location and configured_output_location != output_location:
        raise ValueError(
            "ATHENA_OUTPUT_LOCATION deve corresponder a "
            "ATHENA_OUTPUT_BUCKET/ATHENA_OUTPUT_PREFIX: "
            f"{output_location}"
        )

    ensure_bucket(data_bucket, region)
    ensure_bucket(output_bucket, region)

    execute_query(
        f"CREATE DATABASE IF NOT EXISTS {database}",
        catalog=catalog,
        database=None,
        workgroup=workgroup,
        output_location=output_location,
        region=region,
        timeout_seconds=timeout_seconds,
    )

    s3_location = (
        f"s3://{data_bucket}/{data_prefix}/"
        if data_prefix
        else f"s3://{data_bucket}/"
    )
    ddl = DDL_FILE.read_text(encoding="utf-8")
    ddl = ddl.replace("{{ATHENA_TABLE}}", table).replace(
        "{{S3_LOCATION}}", s3_location
    )
    if "{{" in ddl or "}}" in ddl:
        raise RuntimeError(f"Placeholders nao resolvidos no DDL: {DDL_FILE}")

    execute_query(
        ddl,
        catalog=catalog,
        database=database,
        workgroup=workgroup,
        output_location=output_location,
        region=region,
        timeout_seconds=timeout_seconds,
    )

    columns_query_id = execute_query(
        f"SHOW COLUMNS IN {database}.{table}",
        catalog=catalog,
        database=database,
        workgroup=workgroup,
        output_location=output_location,
        region=region,
        timeout_seconds=timeout_seconds,
    )
    if "status" not in get_table_columns(columns_query_id, region):
        execute_query(
            f"ALTER TABLE {database}.{table} ADD COLUMNS (status STRING)",
            catalog=catalog,
            database=database,
            workgroup=workgroup,
            output_location=output_location,
            region=region,
            timeout_seconds=timeout_seconds,
        )

    print(
        "Provisionamento Athena concluido: "
        f"{catalog}.{database}.{table}; dados em {s3_location}; "
        f"resultados em {output_location}"
    )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError) as error:
        print(f"Erro no provisionamento do Athena: {error}", file=sys.stderr)
        sys.exit(1)
