"""Application configuration loaded from environment variables and `.env`."""

from typing import Literal

from pydantic import AnyHttpUrl, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for the odoo-mcp server.

    Values are read from environment variables (and an optional `.env` file).
    Field names map to upper-case environment variable names automatically.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    odoo_url: AnyHttpUrl
    odoo_api_key: SecretStr = Field(min_length=1)
    odoo_database: str | None = None
    odoo_mcp_read_only: bool = True
    odoo_mcp_transport: Literal["stdio", "streamable-http"] = "stdio"
    odoo_mcp_host: str = "127.0.0.1"
    odoo_mcp_port: int = Field(default=8000, ge=1, le=65535)
    odoo_timeout: float = Field(default=30.0, gt=0)
    odoo_mcp_log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = (
        "INFO"
    )
