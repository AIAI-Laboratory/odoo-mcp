<h1 align="center">odoo-mcp</h1>

<p align="center">
  An MCP server for <strong>Odoo 19+</strong> that exposes generic ORM tools over Odoo's External JSON-2 API.
  Read-only by default, with write tools opt-in and guarded by a fixed policy.
</p>

<p align="center">
  <a href="https://www.python.org/"><img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white"></a>
  <a href="https://modelcontextprotocol.io/"><img alt="MCP SDK v2" src="https://img.shields.io/badge/MCP_SDK-v2-6B57FF"></a>
  <a href="https://www.odoo.com/"><img alt="Odoo 19+" src="https://img.shields.io/badge/Odoo-19%2B-714B67?logo=odoo&logoColor=white"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-green.svg"></a>
</p>

<p align="center">
  <a href="docs/assets/odoo-mcp-launch.mp4">
    <img src="docs/assets/odoo-mcp-demo.svg" alt="An assistant checks mango stock, finds three deliveries short of fruit and drafts two internal transfers for 12 kg of mangoes and 8 kg of avocados." width="100%">
  </a>
  <br>
  <a href="docs/assets/odoo-mcp-launch.mp4">Watch three inventory workflows in 26 seconds</a>
  <br>
  <sub>Simulated inventory data with writes enabled. The server defaults to read-only.</sub>
</p>

## Tools

All tools take an Odoo model name (for example `stock.picking` or `product.product`) and call Odoo's JSON-2 API using your API key.

### Read tools (always available)

| Tool | What it does |
| --- | --- |
| `list_models` | Find models visible to the API user. |
| `get_model_schema` | Inspect fields and field attributes of a model. |
| `search_records` | Search records with an Odoo domain, fields, paging and ordering. |
| `get_records` | Read records by id. |
| `count_records` | Count records matching a domain. |
| `aggregate_records` | Group and aggregate records (`groupby`, `aggregates`, `having`). |
| `name_search_records` | Search records by display name and get `id` / `name` pairs. |

### Write tools (opt-in with `ODOO_MCP_READ_ONLY=false`)

| Tool | What it does |
| --- | --- |
| `create_records` | Create records from a list of value mappings. |
| `update_records` | Update records by id. |
| `delete_records` | Delete records by id. |
| `execute_action` | Call a public model action or helper method. |

Write tools emit a metadata-only audit log. Private methods and reserved CRUD/search methods are denied by `execute_action`; denied models (`ir.*`, `base.*`, `res.users`, `res.groups`, `res.config.settings`, …) are blocked for every tool.

## Install

Requirements: Python 3.12+, [uv](https://docs.astral.sh/uv/), and an Odoo 19+ server with an API key.

```powershell
uv sync
Copy-Item .env.example .env
# edit .env: set ODOO_URL and ODOO_API_KEY (and ODOO_DATABASE if needed)
uv run odoo-mcp
```

Then add the server to your MCP client (stdio):

```json
{
  "mcpServers": {
    "odoo": {
      "command": "uv",
      "args": ["--directory", "/path/to/odoo-mcp", "run", "odoo-mcp"],
      "env": {
        "ODOO_URL": "https://your-odoo-host",
        "ODOO_API_KEY": "your-odoo-api-key",
        "ODOO_DATABASE": "your-odoo-database",
        "ODOO_MCP_READ_ONLY": "true"
      }
    }
  }
}
```

Set `ODOO_MCP_READ_ONLY=false` to enable the write tools. For Streamable HTTP, set `ODOO_MCP_TRANSPORT=streamable-http` (default endpoint `http://127.0.0.1:8000/mcp`; `ODOO_MCP_HOST` / `ODOO_MCP_PORT` change the bind address).

Keep `.env` and API keys out of Git. Odoo user permissions remain the final access control layer.
