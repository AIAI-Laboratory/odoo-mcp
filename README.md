# odoo-mcp

An MCP (Model Context Protocol) server for **Odoo 19+ Inventory**. It gives MCP
clients read access to products, lots/serials, stock levels, warehouses,
locations and transfers through Odoo's External JSON-2 API (`/json/2/`) using an
Odoo API key, built on the official MCP Python SDK v2.

Read tools are always registered. Write tools are **opt-in**: they are absent
from `tools/list` unless `ODOO_MCP_READ_ONLY=false`. All logs go to stderr and
never include the API key.

## Requirements

- Python 3.12+ and [`uv`](https://docs.astral.sh/uv/)
- Odoo 19 or newer with the `stock` application installed
- Optional: `product_expiry` if you want to read `expiration_date` on lots via
  `extra_fields`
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
`ODOO_MCP_PORT` to change the bind address and port.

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
| `ODOO_TIMEOUT` | no | `30` | Per-request timeout in seconds for Odoo JSON-2 calls |
| `ODOO_MCP_LOG_LEVEL` | no | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, or `CRITICAL` |

Sensitive values belong in `.env` or the MCP client's environment, never in
source control. Odoo error bodies may include a `debug` traceback; the client
strips it from tool errors and redacts the API key before logging debug details.

## Tool catalog

All Odoo traffic uses `POST {ODOO_URL}/json/2/<model>/<method>` with the API
key. Many2one values are normalized to `RecordRef` objects (`id`, `name`), and
optional `extra_fields` values are returned in an `extra` dictionary.

Every `product_id` (and `lot.product`) refers to a **`product.product` variant
id**, not a `product.template` id. Prefer returned ids over names in follow-up
calls.

Paginated read tools return `Page[T]` with four fields: `items`, `total` (from
Odoo `search_count`, or the number of grouped stock levels), `limit` (default
`20`, maximum `100`), and `offset` (`>= 0`).

### Read tools (always registered)

| Tool | Main inputs | Output |
| --- | --- | --- |
| `search_products` | `query?`, `tracking?` (`none`/`lot`/`serial`), `include_archived=False`, `limit=20`, `offset=0`, `extra_fields?` | `Page[ProductSummary]` (`id`, `name`, `sku`, `type`, `is_storable`, `tracking`, `list_price`, `qty_available`, `free_qty`, `uom`, `extra`) |
| `get_product` | `product_id`, `extra_fields?` | `ProductDetail` (summary fields plus `description`, `barcode`, `active`, `extra`) |
| `search_lots` | `product_id?`, `query?`, `limit=20`, `offset=0`, `extra_fields?` | `Page[LotSummary]` (`id`, `name`, `product`, `product_qty`, `ref`, `extra`); `query` matches lot name and ref |
| `get_stock_levels` | `product_id?`, `warehouse_id?`, `location_id?`, `lot_id?`, `include_zero=False`, `limit=20`, `offset=0`, `extra_fields?` | `Page[StockLevel]` (`product`, `location`, `lot`, `quantity`, `reserved_quantity`, `available_quantity`, `extra`); grouped by product, location and lot |
| `list_warehouses` | — | `list[Warehouse]` (`id`, `name`, `code`, `stock_location`) |
| `search_locations` | `warehouse_id?`, `usage?`, `query?`, `limit=20`, `offset=0`, `extra_fields?` | `Page[Location]` (`id`, `name`, `complete_name`, `usage`, `location`, `warehouse`, `extra`) |
| `search_transfers` | `state?`, `query?`, `limit=20`, `offset=0`, `extra_fields?` | `Page[TransferSummary]` (`id`, `name`, `state`, `origin`, `partner`, `picking_type`, `source_location`, `destination_location`, `scheduled_date`, `date_done`, `extra`); `query` matches name and origin |
| `get_transfer` | `picking_id` | `TransferDetail` with nested `moves` and `move_lines` (including `lot` / `lot_name`, quantities and locations) |
| `describe_model` | `model` (allowlisted Inventory model), `query?` | Field metadata (`name`, `type`, `string`, `relation`, `readonly`, `required`, `store`, `selection`) |

`get_stock_levels` reads internal quants by default. `location_id` and
`warehouse_id` include child locations; `include_zero=False` hides groups whose
quantity and reserved quantity are both zero.

### Write tools (registered only when `ODOO_MCP_READ_ONLY=false`)

| Tool | Main inputs | Behavior |
| --- | --- | --- |
| `create_product` | `name`, `sku?`, `product_type="consu"` (`consu`/`service`), `is_storable=True`, `tracking="none"` (`none`/`lot`/`serial`), `list_price=0.0`, `uom_id?`, `extra_values?` | Creates a single-variant `product.template` and returns `ProductDetail` with its `product.product` variant id |
| `update_product` | `product_id`, `name?`, `sku?`, `list_price?`, `description?`, `extra_values?` | Partial update of supplied fields; returns `ProductDetail` |
| `adjust_stock` | `product_id`, `location_id`, `quantity` (`>= 0`), `lot_id?`, `lot_name?`, `reason?` | Sets inventory quantity on `stock.quant` and applies it via `action_apply_inventory`; returns the resulting `StockLevel` |
| `create_transfer` | `transfer_type` (`incoming`/`outgoing`/`internal`), `warehouse_id`, `lines: list[TransferLineInput]` (`product_id`, `quantity`, `lot_id?`, `lot_name?`), `source_location_id?`, `destination_location_id?`, `origin?`, `note?` | Creates a picking and moves, confirms and assigns, writes explicit move lines for lot/serial products; returns `TransferDetail` |
| `validate_transfer` | `picking_id` | Verifies the picking is `assigned` with complete moves and lots, then calls `button_validate`; returns the final `TransferDetail` |

`create_product` only accepts `consu` and `service` (never `combo`). For
`service` products `is_storable` is forced to `false`, and `tracking` must be
`none`. Tracking `lot` or `serial` requires `type="consu"` and
`is_storable=True`. `uom_id` defaults to `uom.product_uom_unit`.

In `update_product`, `name`, `list_price` and `description` are written on the
template (affecting all of its variants), while `sku` (`default_code`) and
`extra_values` are written on the variant identified by `product_id`.

### Lot and serial behavior

`stock.lot` represents both lots and serials: for `serial`, each lot is one
serial with at most one unit on hand. Use `search_lots` to find `lot_id` by
product or by name/ref; `product_qty` is Odoo's current quantity for that lot.

- `lot_id` and `lot_name` are **mutually exclusive** on every tool line.
- Untracked products (`tracking="none"`) reject both `lot_id` and `lot_name`.
- Lot- and serial-tracked products require exactly one of `lot_id` or
  `lot_name`.
- `adjust_stock`: lot quantity may be `>= 0`; serial quantity must be `0` or
  `1`. `lot_name` reuses a matching lot for that product or creates a new
  `stock.lot` when it does not exist.
- `create_transfer`: line quantity must be `> 0`; serial line quantity must be
  exactly `1`. Duplicate `(product, lot)` lines in the same transfer are
  rejected. For `incoming`, a new `lot_name` is passed to Odoo on the move line
  so the lot is created on validation. For `outgoing` and `internal`, the lot
  must already exist.
- Tracked `outgoing` and `internal` transfers allocate available quantity
  (`quantity - reserved_quantity`) against real quants in the source location
  subtree and emit one move line per source child location. This prevents Odoo
  from driving a parent location's quant negative when stock sits on a child
  shelf.
- `validate_transfer` accepts only `assigned` transfers and does not handle
  wizards or backorders. Each move's done `quantity` must equal its demand
  `product_uom_qty` (within 1e-6), and demand must be `> 0`; shortages or
  over-quantities are rejected. If Odoo returns a wizard dict, the tool returns
  a safe error instead.

### Custom fields and model discovery

`describe_model` calls `fields_get` on an allowlist of Inventory models and
caches the result per `InventoryService` instance (effectively per server
lifespan/process in normal CLI runs):

`product.product`, `product.template`, `stock.quant`, `stock.picking`,
`stock.move`, `stock.move.line`, `stock.lot`, `stock.warehouse`,
`stock.location`, `stock.picking.type`, `uom.uom`.

Any other model (for example `res.partner`) is rejected. Use `query` to match
field names or labels, such as `query="warranty"` to find a custom
`x_warranty_months` field.

`extra_fields` is available on read tools. Every requested field is validated
against `fields_get` (an unknown field produces a tool error), and values are
returned under `extra`; `many2one` values are normalized to `RecordRef` dicts.
When `product_expiry` is installed, `search_lots` can read expiration dates:

```json
{
  "name": "search_lots",
  "arguments": {"query": "LOT-INK", "extra_fields": ["expiration_date"]}
}
```

`extra_values` is available on the product write tools. It accepts only fields
that exist in `fields_get`, have `store=True` and `readonly=False`, are of a
supported scalar type (`char`, `text`, `integer`, `float`, `boolean`, `date`,
`datetime`, `selection`, `many2one`), and are not core managed fields (`id`,
`type`, `is_storable`, `tracking`, `uom_id`, `active`, `state`, `company_id`,
`name`, `default_code`, `list_price`, `description`). Unknown, readonly,
non-stored, managed and other relational fields (such as `one2many` and
`many2many`) are rejected with a tool error. `many2one` values take an integer
id or `null`; `selection` values must be valid option keys.

```json
{
  "name": "create_product",
  "arguments": {
    "name": "Warranty example",
    "sku": "EXAMPLE-001",
    "extra_values": {"x_warranty_months": 12}
  }
}
```

## Safety and limits

- Read-only by default: with `ODOO_MCP_READ_ONLY=true` (the default), write
  tools are not registered at all, so clients cannot see or invoke them via
  `tools/list`.
- Tools carry MCP annotations (`read_only_hint`, `destructive_hint`,
  `idempotent_hint`, `open_world_hint`) so hosts can decide when to ask for
  confirmation. The server also instructs clients to confirm before changes.
- Every write tool emits a structured JSON audit record to the
  `odoo_mcp.audit` logger on stderr, including the tool name, target, success
  and details. The API key is never logged; Odoo `debug` tracebacks are
  stripped from tool errors.
- `adjust_stock.reason` is **audit-only**: it is recorded in the local audit
  log and is never sent to or stored in Odoo.
- `adjust_stock` is intentionally multi-call and non-atomic (optional lot
  create, quant create/write, `action_apply_inventory`, read-back). Concurrent
  adjustments can race; there is no rollback across the Odoo calls.
- There are no delete tools, no arbitrary ORM call tool, and no Odoo wizard
  handling (including backorder confirmation).
- Odoo permissions for the user owning the API key are authoritative. Use a
  dedicated Odoo user with the minimum required access.
- JSON-2 requests are not retried automatically; timeouts and network errors
  surface as safe tool errors.

## Development

For a local Odoo 19 + PostgreSQL stack with seeded Inventory data, see
[`dev/odoo19/README.md`](dev/odoo19/README.md). Postgres runs only inside the
Docker network and does not publish a host port. Sensitive values live in
`dev/odoo19/.env`, which is not committed.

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

These tests create products, lots, stock adjustments and transfers with a
unique run identifier in every generated name, SKU, lot, serial and origin.
They **mutate the database and never delete records**. Run them only against a
disposable seeded development stack — never against production. Do not commit
the `ODOO_TEST_*` values or any API key.
