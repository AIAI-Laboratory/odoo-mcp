# odoo-mcp

MCP server for Odoo 19+ Inventory. It exposes inventory operations to AI agents
through the Model Context Protocol, using Odoo's JSON-2 API with an API key.

Read-only mode is enabled by default: write tools are only registered when
`ODOO_MCP_READ_ONLY=false`. Logs are written to stderr and never include the
API key.

## Quickstart

Requirements: Python 3.12+ and [`uv`](https://docs.astral.sh/uv/).

```bash
uv sync
cp .env.example .env   # then edit .env with your Odoo URL and API key
uv run python -m odoo_mcp
```

On Windows PowerShell, copy the example file with `Copy-Item .env.example .env`.

The server uses the `stdio` transport by default. Set
`ODOO_MCP_TRANSPORT=streamable-http` to serve over HTTP on `ODOO_MCP_HOST` and
`ODOO_MCP_PORT` instead.

## Configuration

All settings are read from environment variables or a `.env` file in the
working directory.

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `ODOO_URL` | yes | — | Base URL of the Odoo 19+ server |
| `ODOO_API_KEY` | yes | — | Odoo API key (kept secret in logs and repr) |
| `ODOO_DATABASE` | no | — | Database name; sent as `X-Odoo-Database` when set |
| `ODOO_MCP_READ_ONLY` | no | `true` | When `true`, write tools are not registered |
| `ODOO_MCP_TRANSPORT` | no | `stdio` | `stdio` or `streamable-http` |
| `ODOO_MCP_HOST` | no | `127.0.0.1` | Host for the HTTP transport |
| `ODOO_MCP_PORT` | no | `8000` | Port for the HTTP transport |
| `ODOO_TIMEOUT` | no | `30` | Timeout in seconds for each Odoo request |
| `ODOO_MCP_LOG_LEVEL` | no | `INFO` | One of `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` |

## Tools

The tool catalog will be documented here once the inventory tools are
implemented.

## Development

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy src
```
