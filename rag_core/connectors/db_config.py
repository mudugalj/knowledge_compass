"""Database connector settings, loaded only when a DB connector is selected.

Credentials are read from environment variables so a checked-in file never
contains passwords. Local SQLite and DuckDB paths can be set in the environment
or passed directly to a future connector instance.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from ..secrets import load_local_env


@dataclass(frozen=True)
class DatabaseConfig:
    sqlite_path: Path | None = None
    duckdb_path: Path | None = None
    mysql_host: str | None = None
    mysql_port: int = 3306
    mysql_database: str | None = None
    mysql_user: str | None = None
    mysql_password: str | None = field(default=None, repr=False)
    mysql_ssl_mode: str | None = None

    @classmethod
    def from_env(cls) -> "DatabaseConfig":
        """Load optional DB settings without printing or persisting credentials."""
        load_local_env()
        port = os.getenv("RAG_MYSQL_PORT", "3306")
        try:
            mysql_port = int(port)
        except ValueError as exc:
            raise ValueError("RAG_MYSQL_PORT must be an integer") from exc
        sqlite_path = os.getenv("RAG_SQLITE_PATH")
        duckdb_path = os.getenv("RAG_DUCKDB_PATH")
        return cls(
            sqlite_path=Path(sqlite_path).expanduser() if sqlite_path else None,
            duckdb_path=Path(duckdb_path).expanduser() if duckdb_path else None,
            mysql_host=os.getenv("RAG_MYSQL_HOST"),
            mysql_port=mysql_port,
            mysql_database=os.getenv("RAG_MYSQL_DATABASE"),
            mysql_user=os.getenv("RAG_MYSQL_USER"),
            mysql_password=os.getenv("RAG_MYSQL_PASSWORD"),
            mysql_ssl_mode=os.getenv("RAG_MYSQL_SSL_MODE"),
        )

    def require_mysql(self) -> dict:
        """Return MySQL kwargs or fail clearly if the connector is not configured."""
        missing = [name for name in ("mysql_host", "mysql_database", "mysql_user") if not getattr(self, name)]
        if missing:
            raise RuntimeError(
                "MySQL connector needs RAG_MYSQL_HOST, RAG_MYSQL_DATABASE, and RAG_MYSQL_USER"
            )
        return {
            "host": self.mysql_host,
            "port": self.mysql_port,
            "database": self.mysql_database,
            "user": self.mysql_user,
            "password": self.mysql_password,
            "ssl_mode": self.mysql_ssl_mode,
        }



def mysql_settings(*, write=False):
    """Shared driver settings for schema discovery, queries and explicit imports."""
    settings = DatabaseConfig.from_env().require_mysql()
    user = os.getenv("RAG_MYSQL_IMPORT_USER")
    if write and user:
        settings.update(user=user, password=os.getenv("RAG_MYSQL_IMPORT_PASSWORD"))
        if not settings["password"]:
            raise ValueError("Set RAG_MYSQL_IMPORT_PASSWORD for the configured import user.")
    mode = (settings.pop("ssl_mode", None) or "").lower()
    if mode not in ("", "disabled", "preferred", "required", "verify_ca", "verify_identity"):
        raise ValueError("Unknown RAG_MYSQL_SSL_MODE.")
    if mode == "disabled":
        settings["ssl_disabled"] = True
    elif mode:
        import ssl
        context = ssl.create_default_context(cafile=os.getenv("RAG_MYSQL_CA_FILE"))
        context.check_hostname = mode != "verify_ca"
        settings["ssl"] = context
    return dict(settings, charset="utf8mb4", connect_timeout=6, read_timeout=60, write_timeout=60)
