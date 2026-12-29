# odoo-mcp

An MCP (Model Context Protocol) server for **Odoo 19+** exposing generic core ORM
tools over Odoo's External JSON-2 API (`/json/2/`), using an Odoo API key and
built on the official MCP Python SDK v2. It is not Inventory-specific: the
generic `core/` package provides model discovery, schema inspection, search,
read, count, aggregate, name search and guarded create/update/delete/action
tools. Future domain-specific tools can live under `domains/` without changing
server configuration.

Read tools are always registered. Write tools are **opt-in**: they are absent
from `tools/list` unless `ODOO_MCP_READ_ONLY=false`. All logs go to stderr and
never include the API key.

## Requirements

- Python 3.12+ and [`uv`](https://docs.astral.sh/uv/)
- Odoo 19 or newer
- An Odoo API key for a user whose Odoo permissions match the operations you
  want to expose (use a dedicated user with least privilege for write access)

## Quickstart

```bash
uv sync
cp .env.example .env   # then edit .env with your Odoo URL and API key
```

On Windows PowerShell:

```powershell
uv sync
Copy-Item .env.example .env
notepad .env
```

Fill in at least `ODOO_URL` and `ODOO_API_KEY`; set `ODOO_DATABASE` when the
Odoo instance hosts multiple databases. Keep real values in `.env` (ignored by
Git) — never commit an API key.

Start the server over the default `stdio` transport:

```bash
uv run odoo-mcp
```

`uv run python -m odoo_mcp` is equivalent and runs the same CLI entrypoint.

A generic MCP client can launch the server directly over stdio (replace the
placeholders with your own values):

```json
{
  "mcpServers": {
    "odoo": {
      "command": "uv",
      "args": ["--directory", "/path/to/odoo-mcp", "run", "odoo-mcp"],
      "env": {
        "ODOO_URL": "<https://your-odoo-host>",
        "ODOO_API_KEY": "<your-odoo-api-key>",
        "ODOO_DATABASE": "<your-odoo-database>",
        "ODOO_MCP_READ_ONLY": "true"
      }
    }
  }
}
```

Set `ODOO_MCP_READ_ONLY=false` in the client's `env` block only when you want
write tools to be registered.

### Streamable HTTP transport

To serve over HTTP instead of stdio:

```powershell
$env:ODOO_MCP_TRANSPORT = "streamable-http"
$env:ODOO_MCP_HOST = "127.0.0.1"
$env:ODOO_MCP_PORT = 8000
uv run odoo-mcp
```

The MCP Python SDK v2 exposes the endpoint at `http://127.0.0.1:8000/mcp` by
default; the exact path is provided by the SDK. Use `ODOO_MCP_HOST` and
`ODOO_MCP_PORT` to change the bind address and port. The server has no built-in
authentication, so keep the bind address on localhost or put it behind a
trusted proxy.

## Configuration

Settings are read from environment variables, with an optional `.env` file in
the working directory.

| Variable | Required | Default | Meaning |
| --- | --- | --- | --- |
| `ODOO_URL` | yes | — | Base URL of the Odoo 19+ server |
| `ODOO_API_KEY` | yes | — | Odoo API key sent as `Authorization: bearer <key>`; stored as `SecretStr` and never logged |
| `ODOO_DATABASE` | no | — | Database name; sent as the `X-Odoo-Database` header only when set |
| `ODOO_MCP_READ_ONLY` | no | `true` | When `true`, write tools are **not registered** in `tools/list`; set to `false` to enable them |
| `ODOO_MCP_TRANSPORT` | no | `stdio` | Transport: `stdio` or `streamable-http` |
| `ODOO_MCP_HOST` | no | `127.0.0.1` | Bind host for `streamable-http` |
| `ODOO_MCP_PORT` | no | `8000` | Bind port for `streamable-http` (1–65535) |
| `ODOO_TIMEOUT` | no | `30` | Per-request timeout in seconds for Odoo JSON-2 calls (`> 0`) |
| `ODOO_MCP_LOG_LEVEL` | no | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, or `CRITICAL` |

Sensitive values belong in `.env` or the MCP client's environment, never in
source control. Odoo error bodies may include a `debug` traceback; the client
strips it from tool errors and redacts the API key before logging debug details.

## Tool catalog

All Odoo traffic uses `POST {ODOO_URL}/json/2/<model>/<method>` with the API
key. Every tool that takes `model` expects an Odoo ORM model name, for example
`product.product` or `res.partner`; the model must pass the policy rules
described in [Security](#security).

Paginated read tools return `Page[T]` with four fields: `items`, `total`,
`limit` (default `20`, allowed range `1..100`) and `offset` (`>= 0`, default
`0`). Batch inputs accept `1..100` entries: positive record ids for id-based
tools, or value mappings for `create_records`. Outputs are raw decoded JSON-2
values unless a normalized return type is noted.

### Read tools (always registered)

| Tool | Parameters (defaults/bounds) | Return type | Odoo methods |
| --- | --- | --- | --- |
| `list_models` | `query?`, `offset=0` (`>= 0`), `limit=20` (`1..100`) | `Page[ModelInfo]` (`items`: `model`, `name`; `total`) | `ir.model` `search_count`, `search_read` |
| `get_model_schema` | `model`, `allfields?` (`list[str]` field-name filter), `attributes?` (`list[str]`) | `dict[str, Any]` raw `fields_get` mapping | `fields_get` |
| `search_records` | `model`, `domain?`, `fields?` (`list[str]`), `offset=0` (`>= 0`), `limit=20` (`1..100`), `order?` | `Page[dict[str, Any]]` | `search_count`, `search_read` |
| `get_records` | `model`, `ids` (`1..100` positive ints), `fields?` (`list[str]`), `load?` | `list[dict[str, Any]]` raw read result | `read` |
| `count_records` | `model`, `domain?`, `limit?` (`>= 1`) | `int` | `search_count` |
| `aggregate_records` | `model`, `domain?`, `groupby?`, `aggregates?`, `having?`, `offset=0` (`>= 0`), `limit=20` (`1..100`), `order?` | `list[dict[str, Any]]` raw grouped result | `formatted_read_group` |
| `name_search_records` | `model`, `name=""`, `domain?`, `operator="ilike"`, `limit=20` (`1..100`) | `list[RecordRef]` (`id`, `name`) | `name_search` |

Notes:

- `model` is the Odoo ORM model name (technical name). Use `list_models` to
  discover technical names visible to the API user; denied models are excluded
  from both `items` and `total`.
- `fields=None` defaults to `["display_name"]` in `search_records` and
  `get_records`. Use `search_records(model=..., fields=["id"])` to retrieve ids
  only.
- `get_model_schema.allfields` is a `list[str]` filter restricting which field
  names `fields_get` returns; omit it for all fields. `attributes` optionally
  restricts which field attributes are included.
- `aggregate_records` passes `domain`, `groupby`, `aggregates` and `having`
  through to Odoo's `formatted_read_group` and returns the raw decoded result.
- `name_search_records` returns normalized `RecordRef` objects (`id`, `name`)
  and fails closed if Odoo returns an unexpected response shape.

### Write tools (registered only when `ODOO_MCP_READ_ONLY=false`)

| Tool | Parameters (defaults/bounds) | Return type | Odoo methods |
| --- | --- | --- | --- |
| `create_records` | `model`, `vals_list` (`1..100` dicts, one per record) | `list[int]` created record ids | `create` |
| `update_records` | `model`, `ids` (`1..100` positive ints), `vals` (`dict`) | `bool` | `write` |
| `delete_records` | `model`, `ids` (`1..100` positive ints) | `bool` | `unlink` |
| `execute_action` | `model`, `method`, `ids?` (`1..100` positive ints), `params?` (`dict`) | `Any` raw decoded JSON-2 result | `<method>` |

Notes:

- `create_records` returns a `list[int]` even when Odoo returns a single
  integer id for a one-record create; non-int/list responses fail closed with a
  tool error rather than fabricating ids.
- `execute_action` calls a public action or helper method on the model.
  `params` is forwarded as named keyword arguments (kwargs) to Odoo, so it is
  used for method parameters such as `fields_list` or `vals`. Its keys must not
  include the reserved names `ids`, `model`, `method` or `self`; `context` is
  allowed, must be an object/mapping, and is sent as the JSON-2 `context`
  payload.
- `execute_action` refuses the reserved CRUD/search methods and any private
  method starting with `_` (see [Security](#security)).
- All write tools emit a metadata-only audit record; field values are never
  logged.

## Security

- **Read-only by default:** with `ODOO_MCP_READ_ONLY=true` (the default), the 4
  write tools are not registered at all, so clients cannot see them via
  `tools/list`. `ToolPolicyMiddleware` also denies calls to write tool names
  while the server is read-only, even if a client invokes them directly
  (defense in depth) — the denial happens before any handler runs.
- **Fixed model denylist:** denied model prefixes are `ir.`, `base.` and
  `base_import.`; denied exact models are `res.users`, `res.users.apikeys`,
  `res.users.log`, `res.groups`, `res.groups.privilege` and
  `res.config.settings`. The denylist is fixed in code: there are no allowlist
  environment variables and no extra configuration variables.
- **Reserved action methods:** `execute_action` refuses the reserved methods
  `search_read`, `search`, `search_count`, `read`, `create`, `write`, `unlink`,
  `fields_get`, `formatted_read_group` and `name_search`. Private methods
  starting with `_` are also denied.
- **Canonical validation:** model names must match
  `^[a-z0-9_]+(\.[a-z0-9_]+)*$` and action method names must match
  `^[A-Za-z][A-Za-z0-9_]*$`. Non-canonical input (for example uppercase,
  whitespace, `/` or `..`) is rejected as-is; the server never strips or
  lowercases input. Non-string values are rejected too.
- **Defense in depth:** `ToolPolicyMiddleware` vets every `tools/call` before
  dispatch, and `OdooService` re-checks model/method policy plus input bounds
  before calling Odoo. Policy denials return a tool error result; they do not
  crash the server or reach Odoo.
- **Odoo ACL is authoritative:** the permissions of the user owning the API key
  are the final layer. Use a dedicated Odoo user with minimum required access.
- **Audit logging:** every write tool emits a structured JSON record to the
  `odoo_mcp.audit` logger on stderr with metadata only: tool name, target,
  success, model, ids, count, field names and method. Field values, payloads
  and API keys are never logged. Odoo `debug` tracebacks are stripped from tool
  errors and the API key is redacted in debug logs.
- **Annotations:** read tools carry `read_only_hint=true` and write tools carry
  appropriate annotations (`destructive_hint` for deletes and
  `execute_action`) so hosts can decide when to ask for confirmation. The server
  also instructs clients to confirm before any data change.
- **Extension:** adding a domain package under `domains/` does not require any
  new configuration or allowlist environment variables.
- **Limits:** JSON-2 requests are not retried automatically; timeouts and
  network errors surface as safe tool errors. There are no Odoo wizard handlers
  and no arbitrary Python execution tool.

### Discovering fields and custom fields

Use `list_models` to find a model and `get_model_schema` to inspect its fields
before reading or writing:

```json
{
  "name": "get_model_schema",
  "arguments": {
    "model": "product.product",
    "attributes": ["type", "string"]
  }
}
```

Then query records generically, including custom fields that exist on the
model:

```json
{
  "name": "search_records",
  "arguments": {
    "model": "product.product",
    "domain": [["name", "ilike", "paper"]],
    "fields": ["id", "name", "x_warranty_months"]
  }
}
```

### Discovering and calling an action

Use `get_model_schema` to confirm a model and `execute_action` to invoke a
public method that is not one of the reserved CRUD/search methods:

```json
{
  "name": "execute_action",
  "arguments": {
    "model": "product.product",
    "method": "default_get",
    "params": {"fields_list": ["type"]}
  }
}
```

## Development

For a local Odoo 19 + PostgreSQL stack with seeded sample data (products, lots,
stock and transfers), see [`dev/odoo19/README.md`](dev/odoo19/README.md).
Postgres runs only inside the Docker network and does not publish a host port.
Sensitive values live in `dev/odoo19/.env`, which is not committed.

Unit tests and quality gates:

```bash
uv run pytest -v
uv run ruff check .
uv run ruff format --check .
uv run mypy src
```

### Integration tests (opt-in)

Integration tests are marked `integration` and are skipped by default. They
require a bootstrapped and seeded development Odoo 19 stack and all three of
these environment variables:

- `ODOO_TEST_URL` — base URL of the test Odoo instance
- `ODOO_TEST_API_KEY` — API key for that instance
- `ODOO_TEST_DATABASE` — database name on that instance

```powershell
$env:ODOO_TEST_URL = "http://localhost:<ODOO_PORT>"
$env:ODOO_TEST_API_KEY = "<test-api-key>"
$env:ODOO_TEST_DATABASE = "<test-database>"
uv run pytest -m integration -v
```

These tests exercise the generic tools against a seeded development stack;
they **mutate the database** (creating, updating and deleting test records) and
are intended for a disposable seeded development environment only — never run
them against production. Do not commit the `ODOO_TEST_*` values or any API key.
