import pytest
from pydantic import ValidationError

from odoo_mcp.config import Settings

ALL_ENV = [
    "ODOO_URL",
    "ODOO_API_KEY",
    "ODOO_DATABASE",
    "ODOO_MCP_READ_ONLY",
    "ODOO_MCP_TRANSPORT",
    "ODOO_MCP_HOST",
    "ODOO_MCP_PORT",
    "ODOO_TIMEOUT",
    "ODOO_MCP_LOG_LEVEL",
]


@pytest.fixture(autouse=True)
def clear_env(monkeypatch):
    for key in ALL_ENV:
        monkeypatch.delenv(key, raising=False)


def make_settings():
    return Settings(_env_file=None)


def test_defaults(monkeypatch):
    monkeypatch.setenv("ODOO_URL", "http://localhost:8069")
    monkeypatch.setenv("ODOO_API_KEY", "secret-key")
    s = make_settings()
    assert str(s.odoo_url).rstrip("/") == "http://localhost:8069"
    assert s.odoo_api_key.get_secret_value() == "secret-key"
    assert s.odoo_database is None
    assert s.odoo_mcp_read_only is True
    assert s.odoo_mcp_transport == "stdio"
    assert s.odoo_mcp_host == "127.0.0.1"
    assert s.odoo_mcp_port == 8000
    assert s.odoo_timeout == 30.0
    assert s.odoo_mcp_log_level == "INFO"


def test_reads_all_env_vars_and_hides_secret(monkeypatch):
    monkeypatch.setenv("ODOO_URL", "https://odoo.example.com")
    monkeypatch.setenv("ODOO_API_KEY", "top-secret")
    monkeypatch.setenv("ODOO_DATABASE", "prod")
    monkeypatch.setenv("ODOO_MCP_READ_ONLY", "false")
    monkeypatch.setenv("ODOO_MCP_TRANSPORT", "streamable-http")
    monkeypatch.setenv("ODOO_MCP_HOST", "0.0.0.0")
    monkeypatch.setenv("ODOO_MCP_PORT", "9000")
    monkeypatch.setenv("ODOO_TIMEOUT", "5.5")
    monkeypatch.setenv("ODOO_MCP_LOG_LEVEL", "DEBUG")
    s = make_settings()
    assert s.odoo_mcp_read_only is False
    assert s.odoo_mcp_transport == "streamable-http"
    assert s.odoo_mcp_port == 9000
    assert s.odoo_timeout == 5.5
    assert s.odoo_mcp_log_level == "DEBUG"
    assert "top-secret" not in repr(s) and "top-secret" not in str(s)


@pytest.mark.parametrize("missing", ["ODOO_URL", "ODOO_API_KEY"])
def test_missing_required_raises(monkeypatch, missing):
    monkeypatch.setenv("ODOO_URL", "http://localhost:8069")
    monkeypatch.setenv("ODOO_API_KEY", "secret")
    monkeypatch.delenv(missing)
    with pytest.raises(ValidationError):
        make_settings()


@pytest.mark.parametrize(
    "key,value",
    [
        ("ODOO_URL", "not-a-url"),
        ("ODOO_MCP_TRANSPORT", "sse"),
        ("ODOO_MCP_PORT", "0"),
        ("ODOO_MCP_PORT", "70000"),
        ("ODOO_TIMEOUT", "0"),
        ("ODOO_MCP_LOG_LEVEL", "TRACE"),
    ],
)
def test_invalid_values_rejected(monkeypatch, key, value):
    monkeypatch.setenv("ODOO_URL", "http://localhost:8069")
    monkeypatch.setenv("ODOO_API_KEY", "secret")
    monkeypatch.setenv(key, value)
    with pytest.raises(ValidationError):
        make_settings()


def test_empty_api_key_rejected_with_value_free_error(monkeypatch):
    from odoo_mcp.__main__ import _config_error_summary

    monkeypatch.setenv("ODOO_URL", "http://localhost:8069")
    monkeypatch.setenv("ODOO_API_KEY", "")
    with pytest.raises(ValidationError) as info:
        make_settings()
    summary = _config_error_summary(info.value)
    assert "odoo_api_key" in summary
    assert "at least 1" in summary
    assert "input" not in summary.lower()
