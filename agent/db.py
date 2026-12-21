"""Run read-only Snowflake queries and return JSON-safe rows."""

import datetime as dt
import decimal
import os
from pathlib import Path

import snowflake.connector

MAX_ROWS = 50          # every row goes into the model's context, so cap them
TIMEOUT_SECONDS = 10   # Snowflake cancels any statement that runs longer
DBError = snowflake.connector.Error
DATABASE = os.environ.get("SNOWFLAKE_DATABASE", "HISTORY_RETAIL_AI_AGENT_DW")

_conn: snowflake.connector.SnowflakeConnection | None = None


def plain(value: object) -> object:
    """Convert Snowflake types (Decimal, date, datetime, etc.) into JSON-safe values."""
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (dt.date, dt.datetime, dt.time)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.hex()
    return value


def _connect() -> snowflake.connector.SnowflakeConnection:
    """Log in with a key pair when SNOWFLAKE_PRIVATE_KEY_FILE is set, otherwise with the password."""
    params = {
        "account": os.environ["SNOWFLAKE_ACCOUNT"],
        "user": os.environ["SNOWFLAKE_USER"],
        "warehouse": os.environ["SNOWFLAKE_WAREHOUSE"],
        "database": os.environ["SNOWFLAKE_DATABASE"],
        "schema": os.environ["SNOWFLAKE_SCHEMA"],
        "role": os.environ["SNOWFLAKE_ROLE"],
        "client_session_keep_alive": True,
        "session_parameters": {"STATEMENT_TIMEOUT_IN_SECONDS": TIMEOUT_SECONDS},
    }
    key_file = os.environ.get("SNOWFLAKE_PRIVATE_KEY_FILE")
    if key_file:
        params["authenticator"] = "SNOWFLAKE_JWT"
        # Pass the key's text, not its path: in Docker a file from a Windows folder shows as writable by everyone
        # (mode 777), and the connector refuses to read a private_key_file like that.
        params["private_key"] = Path(key_file).read_text(encoding="utf-8")
        if os.environ.get("SNOWFLAKE_PRIVATE_KEY_PASSPHRASE"):
            params["private_key_password"] = os.environ["SNOWFLAKE_PRIVATE_KEY_PASSPHRASE"]
    else:
        params["password"] = os.environ["SNOWFLAKE_PASSWORD"]
    return snowflake.connector.connect(**params)


def connection() -> snowflake.connector.SnowflakeConnection:
    """Reuse one logged-in connection; logging in again for every query costs a second or more."""
    global _conn
    if _conn is None or _conn.is_closed():
        _conn = _connect()
    return _conn


def run(sql: str) -> list[dict]:
    """Run one Snowflake query and return at most MAX_ROWS rows."""
    with connection().cursor() as cur:
        cur.execute(sql)
        if not cur.description:
            return []
        # Snowflake returns unquoted names in UPPERCASE; lowercase them so the UI table reads cleanly.
        columns = [col[0].lower() for col in cur.description]
        return [dict(zip(columns, map(plain, row))) for row in cur.fetchmany(MAX_ROWS)]