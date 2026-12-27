# odoo-mcp Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a Python MCP server for Odoo 19+ Inventory with read tools by default, opt-in write tools (products, stock adjustments, transfers including lot/serial), and a tested JSON-2 client.

**Architecture:** `MCPServer` from the official MCP Python SDK v2 owns tool schemas/runtime. Thin conventions (`@mcp.tool()`, Pydantic models, Google docstrings, type hints) sit on top of `core` (JSON-2 HTTP client, error mapping, audit logging) and `domains/inventory` (service business logic + tool registration). The service talks only to the `OdooClient` Protocol, which leaves room for XML-RPC or other domains later.

**Tech Stack:** Python 3.12+, `uv`, `mcp>=2,<3`, `httpx` async, Pydantic v2, `pydantic-settings`, `pytest`, `pytest-asyncio`, `ruff`, `mypy`.

**Spec:** `docs/superpowers/specs/2026-12-27-odoo-mcp-design.md`

## Global Constraints

- Odoo 19+ only for MVP; all Odoo traffic uses `POST {ODOO_URL}/json/2/<model>/<method>` with `Authorization: bearer <API_KEY>`, `Content-Type: application/json`, `User-Agent: odoo-mcp/<version>`; send `X-Odoo-Database` only when `ODOO_DATABASE` is set.
- `mcp>=2,<3`: `from mcp.server import MCPServer`; `from mcp.server.mcpserver import Context`; `from mcp.server.mcpserver.exceptions import ToolError`; `from mcp.types import ToolAnnotations`; in-memory tests use `from mcp import Client`.
- Transport: `stdio` default; `streamable-http` optional via `ODOO_MCP_TRANSPORT`. One `MCPServer` and the same tools for both.
- Config env vars: `ODOO_URL` (required), `ODOO_API_KEY` (required, `SecretStr`), `ODOO_DATABASE`, `ODOO_MCP_READ_ONLY=true`, `ODOO_MCP_TRANSPORT=stdio`, `ODOO_MCP_HOST=127.0.0.1`, `ODOO_MCP_PORT=8000`, `ODOO_TIMEOUT=30`, `ODOO_MCP_LOG_LEVEL=INFO`.
- Read-only default: write tools are **not registered** unless `ODOO_MCP_READ_ONLY=false`. No elicitation/confirmation, no arbitrary ORM tool, no Odoo wizards, no delete tools. Logs go to **stderr only** and never include the API key; never expose Odoo `debug` tracebacks to the model.
- `product_id` always means `product.product` variant id. `page` default limit 20, max 100, offset >= 0; `total` from `search_count`.
- `adjust_stock.reason` is written only to the local audit log. `adjust_stock` is intentionally multi-call/non-atomic (optional lot create, quant create/write, `action_apply_inventory`, read-back).
- Lot/serial rules are fixed by spec section 5.8: tracking none rejects lot fields; lot/serial require exactly one of `lot_id`/`lot_name`; serial quantity is only 0 or 1 for adjustments and must be 1 per transfer line; duplicate `(product, lot)` lines rejected; tracked outbound/internal allocates against real quants in the source location subtree using `quantity - reserved_quantity` and emits move lines per source location; inbound new `lot_name` is passed to Odoo to create on validate.
- `extra_values` accepts only existing, stored, non-readonly scalar fields (`char`, `text`, `integer`, `float`, `boolean`, `date`, `datetime`, `selection`, `many2one`) and rejects core managed fields (`id`, `type`, `is_storable`, `tracking`, `uom_id`, `active`, `state`, `company_id`, `name`, `default_code`, `list_price`, `description`).
- Quality gates: `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src` must pass. Ruff rules E,F,W,I,UP,B,D (Google docstrings, line length 88); mypy strict on `src`.
- **Language:** README files, code comments, docstrings, tool descriptions and error messages are written in **English**. Vietnamese is used only for sample business data/seed data. Design spec stays Vietnamese.
- Dev environment already exists at `dev/odoo19/` (do not modify behavior; root `.env.example` is for the MCP server, not Docker).

## Review Focus

1. **Odoo error bodies contain `debug` tracebacks and may contain sensitive values** — a failed call must surface only the safe message and must never log the API key. Test: Task 2 `test_error_maps_and_strips_debug` + redaction test.
2. **Customized Odoo may lack some core fields** — read tools must drop absent core fields from `fields` and return `None`/defaults instead of `KeyError`. Test: Task 3 `test_search_products_missing_core_field_degrades`.
3. **Odoo returns wizard dicts from `action_apply_inventory` / `button_validate`** — these must become `ToolError`/`OperationError`, never crash or leak raw dict. Test: Task 6 `test_adjust_returns_wizard_error`, Task 8 `test_validate_transfer_wizard_dict_raises`.
4. **Stock exists only in child shelves while source is `WH/Stock`** — outbound/internal tracked lines must allocate to the child location; using the parent would make Odoo drive the parent quant negative. Test: Task 7 `test_create_transfer_outgoing_allocates_child_location_quants`.
5. **Read-only mode must hide write tools from `tools/list` (not merely reject calls)** — test Task 9 `test_read_only_mode_hides_write_tools_and_sets_annotations`.

## File Structure

```
pyproject.toml                         # project metadata, deps, ruff/mypy/pytest config
.env.example                           # MCP server config sample (English comments)
README.md                              # English setup, usage, tools, safety notes
src/odoo_mcp/
├── __init__.py                        # __version__
├── __main__.py                        # CLI entrypoint: Settings -> logging -> server.run()
├── config.py                          # pydantic-settings Settings
├── runtime.py                         # AppState(service) yielded by lifespan
├── server.py                          # create_server(settings), lifespan, instructions
├── core/
│   ├── __init__.py
│   ├── errors.py                      # OdooError hierarchy + OperationError
│   ├── schemas.py                     # Page[T], RecordRef
│   ├── client.py                      # OdooClient Protocol + Json2Client
│   └── safety.py                      # audit_write JSON log to stderr logger
└── domains/
    ├── __init__.py
    └── inventory/
        ├── __init__.py
        ├── models.py                  # Pydantic input/output models
        ├── service.py                 # InventoryService (read + write business logic)
        └── tools.py                   # register_tools(mcp, read_only=...) -> @mcp.tool()
tests/
├── unit/
│   ├── conftest.py                    # FakeOdooClient/Call helper
│   ├── test_config.py
│   ├── test_client.py
│   ├── test_safety.py
│   ├── test_inventory_products_lots.py
│   ├── test_inventory_stock_read.py
│   ├── test_inventory_product_write.py
│   ├── test_inventory_adjust_stock.py
│   ├── test_inventory_create_transfer.py
│   ├── test_inventory_validate_transfer.py
│   ├── test_inventory_tools.py
│   └── test_server.py
└── integration/
    ├── conftest.py
    └── test_inventory_integration.py
```

---

### Task 1: Project bootstrap and configuration

**Files:**
- Create: `pyproject.toml`, `src/odoo_mcp/__init__.py`, `src/odoo_mcp/config.py`, `.env.example`
- Test: `tests/unit/test_config.py`

**Interfaces:**
- Produces: `Settings` in `odoo_mcp.config` with fields `odoo_url: AnyHttpUrl`, `odoo_api_key: SecretStr`, `odoo_database: str | None = None`, `odoo_mcp_read_only: bool = True`, `odoo_mcp_transport: Literal["stdio", "streamable-http"] = "stdio"`, `odoo_mcp_host: str = "127.0.0.1"`, `odoo_mcp_port: int = Field(default=8000, ge=1, le=65535)`, `odoo_timeout: float = Field(default=30.0, gt=0)`, `odoo_mcp_log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"`.
- `Settings` uses `SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")`; pydantic-settings maps field `odoo_mcp_read_only` to `ODOO_MCP_READ_ONLY` automatically.

- [ ] **Step 1: Write scaffolding + failing config tests**

Create `pyproject.toml` with:
- `[project]` name `odoo-mcp`, version `0.1.0`, requires-python `>=3.12`, dependencies `mcp>=2,<3`, `httpx>=0.28`, `pydantic>=2`, `pydantic-settings>=2`.
- `[dependency-groups] dev = ["pytest>=8", "pytest-asyncio>=0.24", "ruff>=0.9", "mypy>=1.14"]`.
- `[build-system] requires = ["hatchling"]`, `build-backend = "hatchling.build"`, `[tool.hatch.build.targets.wheel] packages = ["src/odoo_mcp"]`.
- `[tool.pytest.ini_options] testpaths = ["tests"]`, `asyncio_mode = "auto"`, `markers = ["integration: opt-in tests against a real Odoo 19 server"]`.
- `[tool.ruff] line-length = 88`, `target-version = "py312"`, `extend-exclude = ["dev"]`; `[tool.ruff.lint] select = ["E","F","W","I","UP","B","D"]`; `[tool.ruff.lint.pydocstyle] convention = "google"`; `[tool.ruff.lint.per-file-ignores] "tests/**/*.py" = ["D"]`.
- `[tool.mypy] strict = true`, `python_version = "3.12"`, `mypy_path = "src"`, `packages = ["odoo_mcp"]`.

Create `src/odoo_mcp/__init__.py` with `__version__ = "0.1.0"` and a module docstring. Create `tests/unit/test_config.py`:

```python
import pytest
from pydantic import ValidationError
from odoo_mcp.config import Settings

ALL_ENV = ["ODOO_URL","ODOO_API_KEY","ODOO_DATABASE","ODOO_MCP_READ_ONLY",
           "ODOO_MCP_TRANSPORT","ODOO_MCP_HOST","ODOO_MCP_PORT","ODOO_TIMEOUT","ODOO_MCP_LOG_LEVEL"]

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

@pytest.mark.parametrize("key,value", [
    ("ODOO_URL", "not-a-url"),
    ("ODOO_MCP_TRANSPORT", "sse"),
    ("ODOO_MCP_PORT", "0"),
    ("ODOO_MCP_PORT", "70000"),
    ("ODOO_TIMEOUT", "0"),
    ("ODOO_MCP_LOG_LEVEL", "TRACE"),
])
def test_invalid_values_rejected(monkeypatch, key, value):
    monkeypatch.setenv("ODOO_URL", "http://localhost:8069")
    monkeypatch.setenv("ODOO_API_KEY", "secret")
    monkeypatch.setenv(key, value)
    with pytest.raises(ValidationError):
        make_settings()
```

- [ ] **Step 2: Run tests to verify failure**

Run: `uv sync` then `uv run pytest tests/unit/test_config.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'odoo_mcp.config'`.

- [ ] **Step 3: Implement `config.py` + `.env.example` + `README.md` skeleton**

Implement `Settings` exactly as in Interfaces. Create root `.env.example` (English comments) listing all 9 env vars with safe placeholders. Create root `README.md` in **English** with project description, quickstart (`uv sync`, env copy, run), config table, and placeholders noting tool catalog is added in Task 10.

- [ ] **Step 4: Run tests to verify pass**

Run: `uv run pytest tests/unit/test_config.py -v`
Expected: PASS (all tests).

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml uv.lock src/odoo_mcp/__init__.py src/odoo_mcp/config.py .env.example README.md tests/unit/test_config.py
git commit -m "feat: scaffold project and configuration"
```

---

### Task 2: Core errors, schemas, JSON-2 client, audit log

**Files:**
- Create: `src/odoo_mcp/core/__init__.py`, `core/errors.py`, `core/schemas.py`, `core/client.py`, `core/safety.py`
- Test: `tests/unit/test_client.py`, `tests/unit/test_safety.py`

**Interfaces:**
- `errors.py`: `OperationError(Exception)` (safe business/input error); `OdooError(Exception)` with `.message: str` and `.code: str`; subclasses `OdooAuthError(code="auth_error")`, `OdooValidationError("validation_error")`, `OdooNotFoundError("not_found")`, `OdooServerError("server_error")`, `OdooConnectionError("connection_error")`.
- `schemas.py`: `RecordRef(BaseModel)` with `id: int`, `name: str`; `Page(BaseModel, Generic[T])` with `items: list[T]`, `total: int`, `limit: int`, `offset: int`.
- `client.py`: `OdooClient(Protocol)` with `async def call(self, model: str, method: str, *, ids: Sequence[int] | None = None, context: Mapping[str, Any] | None = None, **params: Any) -> Any`; `Json2Client(base_url: str, api_key: SecretStr, *, database: str | None = None, timeout: float = 30.0, transport: httpx.AsyncBaseTransport | None = None)` with `call`, `aclose`, `__aenter__`, `__aexit__`.
- `safety.py`: `audit_write(tool: str, target: str, *, success: bool, details: Mapping[str, Any] | None = None, error: str | None = None) -> None` using logger named `odoo_mcp.audit`; emits one INFO record `audit <json>` with keys `tool`, `target`, `success` plus optional `details`/`error`.

- [ ] **Step 1: Write failing client/safety tests**

Create `tests/unit/test_client.py` with MockTransport tests:

```python
import logging
import httpx
import pytest
from pydantic import SecretStr
from odoo_mcp.core.client import Json2Client
from odoo_mcp.core.errors import (OdooAuthError, OdooConnectionError, OdooNotFoundError,
    OdooServerError, OdooValidationError)
from odoo_mcp.core.schemas import Page, RecordRef

def make_client(handler, **kwargs):
    return Json2Client("https://odoo.example.com/", SecretStr("key123"),
                       transport=httpx.MockTransport(handler), **kwargs)

async def test_call_sends_json2_request_and_parses_json():
    seen = {}
    def handler(request):
        seen["url"] = str(request.url)
        seen["headers"] = dict(request.headers)
        seen["body"] = request.read().decode()
        return httpx.Response(200, json=[[7, "WH/Stock"]])
    async with make_client(handler, database="prod") as client:
        result = await client.call("stock.quant", "search_read", domain=[], fields=["id"], context={"lang": "vi_VN"})
    assert result == [[7, "WH/Stock"]]
    assert seen["url"] == "https://odoo.example.com/json/2/stock.quant/search_read"
    assert seen["headers"]["authorization"] == "bearer key123"
    assert seen["headers"]["x-odoo-database"] == "prod"
    assert seen["headers"]["user-agent"].startswith("odoo-mcp/")
    assert '"ids"' not in seen["body"]
    assert '"context": {"lang": "vi_VN"}' in seen["body"].replace("'", '"') or '"context"' in seen["body"]

async def test_call_includes_ids_and_omits_database_header():
    bodies, headers = [], []
    def handler(request):
        headers.append(dict(request.headers)); bodies.append(request.read())
        return httpx.Response(200, json=[{"id": 1}])
    async with make_client(handler) as client:
        await client.call("res.partner", "write", ids=[3, 4], vals={"name": "X"})
    assert "x-odoo-database" not in headers[0]
    import json; body = json.loads(bodies[0])
    assert body == {"ids": [3, 4], "vals": {"name": "X"}}

@pytest.mark.parametrize("status,body,exc_type,text", [
    (401, {"name": "odoo.exceptions.AccessError", "message": "Invalid apikey", "debug": "TRACE key123"}, OdooAuthError, "Invalid apikey"),
    (403, {"name": "werkzeug.exceptions.Forbidden", "message": "Access denied", "debug": "TRACE"}, OdooAuthError, "Access denied"),
    (400, {"name": "odoo.exceptions.MissingError", "message": "Record not found", "debug": "TRACE"}, OdooNotFoundError, "Record not found"),
    (400, {"name": "odoo.exceptions.UserError", "message": "Invalid lot", "debug": "TRACE"}, OdooValidationError, "Invalid lot"),
    (404, {"name": "werkzeug.exceptions.NotFound", "message": "Unknown model", "debug": "TRACE"}, OdooNotFoundError, "Unknown model"),
    (422, {"name": "werkzeug.exceptions.UnprocessableEntity", "message": "Bad args", "debug": "TRACE"}, OdooValidationError, "Bad args"),
    (500, {"name": "builtins.ValueError", "message": "Boom", "debug": "TRACE"}, OdooServerError, "Boom"),
])
async def test_error_maps_and_strips_debug(caplog, status, body, exc_type, text):
    def handler(request):
        return httpx.Response(status, json=body)
    caplog.set_level(logging.DEBUG, logger="odoo_mcp.client")
    async with make_client(handler) as client:
        with pytest.raises(exc_type) as info:
            await client.call("stock.picking", "button_validate", ids=[1])
    assert text in str(info.value)
    assert "TRACE" not in str(info.value) and "key123" not in str(info.value)
    assert "key123" not in caplog.text

async def test_timeout_maps_to_connection_error():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)
    async with make_client(handler) as client:
        with pytest.raises(OdooConnectionError, match="timed out"):
            await client.call("res.partner", "search_count", domain=[])
```

Create `tests/unit/test_safety.py` asserting `audit_write("adjust_stock", "product:1 location:5", success=True, details={"reason": "count"})` logs to logger `odoo_mcp.audit` containing `"tool": "adjust_stock"`, `"success": true`, `"reason": "count"`; failure call includes `"success": false` and `"error": "shortage"`.

- [ ] **Step 2: Run tests to verify failure**

Run: `uv run pytest tests/unit/test_client.py tests/unit/test_safety.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'odoo_mcp.core'`.

- [ ] **Step 3: Implement core modules**

`Json2Client` details:
- Store base URL normalized `str(base_url).rstrip("/")`, API key `SecretStr`, create `httpx.AsyncClient(base_url=f"{base}/json/2/", timeout=timeout, transport=transport, headers={"Authorization": f"bearer {key}", "Content-Type": "application/json", "User-Agent": f"odoo-mcp/{__version__}"})`; add `X-Odoo-Database` header when `database` truthy.
- `call`: build payload `dict(params)`; add `"ids": list(ids)` when `ids is not None`; add `"context": dict(context)` when `context is not None`; `POST f"{model}/{method}"` with `json=payload`.
- 200: parse JSON (invalid JSON → `OdooServerError`). Catch `httpx.TimeoutException` → `OdooConnectionError("Odoo request timed out after ... seconds")`; other `httpx.HTTPError` → `OdooConnectionError("Could not connect to Odoo: ...")`.
- Non-200: parse body dict if possible → `name = str(body.get("name") or "")`, `message = str(body.get("message") or name or f"HTTP {status}")`; never include `debug` in exception. Log `debug` only at DEBUG on logger `odoo_mcp.client` after replacing the secret API key string with `***`. Map 401/403 → `OdooAuthError`; 404 or `name.endswith("MissingError")` → `OdooNotFoundError`; 400/422 → `OdooValidationError`; >=500 → `OdooServerError`; other → `OdooError`.
- `aclose()` closes the `AsyncClient`; `__aenter__` returns self; `__aexit__` calls `aclose()`.

- [ ] **Step 4: Run tests + lint/format/type**

Run: `uv run pytest tests/unit/test_client.py tests/unit/test_safety.py -v`; `uv run ruff check src tests`; `uv run mypy src`
Expected: PASS / no errors.

- [ ] **Step 5: Commit**

```bash
git add src/odoo_mcp/core tests/unit/test_client.py tests/unit/test_safety.py
git commit -m "feat: add JSON-2 client, errors, schemas and audit logging"
```

---

### Task 3: Inventory models + read service for products, lots, describe_model

**Files:**
- Create: `src/odoo_mcp/domains/__init__.py`, `domains/inventory/__init__.py`, `domains/inventory/models.py`, `domains/inventory/service.py`
- Create: `tests/unit/conftest.py`, `tests/unit/test_inventory_products_lots.py`

**Interfaces:**
- `models.py` base `_Model(BaseModel)` with `model_config = ConfigDict(extra="ignore")`. Models (all inherit `_Model`; `extra: dict[str, Any] = Field(default_factory=dict)` on read models):
  - `ProductSummary`: `id: int`, `name: str`, `sku: str | None = None`, `type: str | None = None`, `is_storable: bool | None = None`, `tracking: str | None = None`, `list_price: float | None = None`, `qty_available: float | None = None`, `free_qty: float | None = None`, `uom: RecordRef | None = None`, `extra: dict[str, Any]`.
  - `ProductDetail(ProductSummary)`: adds `description: str | None = None`, `barcode: str | None = None`, `active: bool | None = None`.
  - `LotSummary`: `id`, `name`, `product: RecordRef | None = None`, `product_qty: float | None = None`, `ref: str | None = None`, `extra`.
  - `StockLevel`: `product: RecordRef`, `location: RecordRef`, `lot: RecordRef | None = None`, `quantity: float`, `reserved_quantity: float`, `available_quantity: float`, `extra`.
  - `Warehouse`: `id`, `name`, `code: str | None = None`, `stock_location: RecordRef | None = None`.
  - `Location`: `id`, `name`, `complete_name: str | None = None`, `usage: str | None = None`, `location: RecordRef | None = None`, `warehouse: RecordRef | None = None`, `extra`.
  - `TransferSummary`: `id`, `name`, `state: str | None = None`, `origin: str | None = None`, `partner: RecordRef | None = None`, `picking_type: RecordRef | None = None`, `source_location: RecordRef | None = None`, `destination_location: RecordRef | None = None`, `scheduled_date: str | None = None`, `date_done: str | None = None`, `extra`.
  - `Move`: `id`, `product: RecordRef | None = None`, `product_uom_qty: float = 0.0`, `quantity: float = 0.0`, `state: str | None = None`, `picked: bool = False`, `location: RecordRef | None = None`, `location_dest: RecordRef | None = None`.
  - `MoveLine`: `id`, `product: RecordRef | None = None`, `lot: RecordRef | None = None`, `lot_name: str | None = None`, `quantity: float = 0.0`, `picked: bool = False`, `location: RecordRef | None = None`, `location_dest: RecordRef | None = None`.
  - `TransferDetail(TransferSummary)`: `note: str | None = None`, `moves: list[Move] = Field(default_factory=list)`, `move_lines: list[MoveLine] = Field(default_factory=list)`.
  - `ModelField`: `name: str`, `type: str | None = None`, `string: str | None = None`, `relation: str | None = None`, `readonly: bool | None = None`, `required: bool | None = None`, `store: bool | None = None`, `selection: list[tuple[str, str]] | None = None`; `ModelDescription`: `model: str`, `fields: list[ModelField]`.
  - Inputs (also in this task): `TransferLineInput`: `product_id: int = Field(gt=0)`, `quantity: float = Field(gt=0, allow_inf_nan=False)`, `lot_id: int | None = Field(default=None, gt=0)`, `lot_name: str | None = None`.
- `service.py`: `ALLOWED_MODELS` frozenset exactly: `{"product.product","product.template","stock.quant","stock.picking","stock.move","stock.move.line","stock.lot","stock.warehouse","stock.location","stock.picking.type","uom.uom"}`. `InventoryService(client: OdooClient)` with methods:
  - `async def describe_model(self, model: str, *, query: str | None = None) -> ModelDescription`
  - `async def search_products(self, *, query: str | None = None, tracking: str | None = None, include_archived: bool = False, limit: int = 20, offset: int = 0, extra_fields: list[str] | None = None) -> Page[ProductSummary]`
  - `async def get_product(self, product_id: int, *, extra_fields: list[str] | None = None) -> ProductDetail`
  - `async def search_lots(self, *, product_id: int | None = None, query: str | None = None, limit: int = 20, offset: int = 0, extra_fields: list[str] | None = None) -> Page[LotSummary]`
  - Private helpers reused by later tasks: `async def _fields_get(self, model: str) -> dict[str, dict[str, Any]]` (cached per instance), `async def _validate_extra_fields(self, model: str, extra_fields: Sequence[str] | None) -> list[str]` (dedupe preserving order; unknown field → `OperationError(f"Unknown field '{field}' on model '{model}'")`), `async def _present_fields(self, model: str, core: Sequence[str], extra: Sequence[str]) -> list[str]` (dedupe preserving order, only fields present in metadata), module helpers `_ref(value: Any) -> RecordRef | None`, `_ref_id(value: Any) -> int | None`, `_first_id(value: Any) -> int`.
- `tests/unit/conftest.py`: `Call` dataclass (`model`, `method`, `ids: list[int] | None`, `context: dict[str, Any] | None`, `params: dict[str, Any]`); `FakeOdooClient(handler: Callable[[Call], Any])` stores `calls`, awaits handler result if awaitable.

- [ ] **Step 1: Write failing tests**

Create `tests/unit/test_inventory_products_lots.py` covering exact expectations:
- `test_describe_model_caches_and_filters`: handler returns metadata for `product.product` including `name`, `state` with `selection: [["draft","Draft"],["done","Done"]]`, `x_warranty_months`; call `describe_model("product.product")` twice + `describe_model("product.product", query="WARR")`; assert fields sorted by name, `selection == [("draft","Draft"),("done","Done")]`, only `x_warranty_months` for query; exactly one `fields_get` call with `params["attributes"] == ["string","type","relation","readonly","required","store","selection"]`. `describe_model("res.partner")` raises `OperationError` mentioning model not allowed.
- `test_search_products_filters_pagination_and_extra_fields`: handler returns metadata (core fields + `x_warranty_months` integer + `categ_id` many2one), `search_count` → 25, `search_read` → 2 rows. Call `search_products(query="Laptop", tracking="serial", include_archived=False, limit=2, offset=4, extra_fields=["x_warranty_months","categ_id"])`. Assert `search_count` params `domain == [("active","=",True), "|", ("name","ilike","Laptop"), ("default_code","ilike","Laptop"), ("tracking","=","serial")]`; `search_read` gets same domain, `limit=2`, `offset=4`, `order="name, id"`, fields contain core + extras; result `Page` total 25, limit 2, offset 4; item `ProductSummary` has `uom == RecordRef(id=1, name="Units")`, `extra == {"x_warranty_months": 24, "categ_id": {"id": 3, "name": "All"}}`.
- `test_search_products_include_archived_omits_active_filter`: `include_archived=True` with no query/tracking → `search_count` and `search_read` domains `[]` and both receive `context == {"active_test": False}` (otherwise Odoo's default active_test would still hide archived rows).
- `test_search_products_rejects_unknown_extra_field`: metadata lacks `nope`; `OperationError` matching `Unknown field 'nope'`; no `search_count`/`search_read` calls.
- `test_search_products_missing_core_field_degrades`: metadata omits `free_qty`; assert `search_read` fields do not contain `"free_qty"` and returned item `free_qty is None`.
- `test_get_product_returns_detail_and_extra`: handler `read` returns row with `id=21,name="Laptop",default_code="LAP-1",type="consu",is_storable=True,tracking="serial",list_price=100.0,qty_available=3.0,free_qty=2.0,uom_id=[1,"Units"],description="<p>d</p>",barcode="123",active=True,x_warranty_months=24`; call `get_product(21, extra_fields=["x_warranty_months"])`; assert read call `ids=[21]`, fields contain core + extra, result `ProductDetail` fields and `extra == {"x_warranty_months": 24}`. `read` returning `[]` → `OdooNotFoundError`.
- `test_search_lots_filters_and_maps`: handler metadata stock.lot core + `expiration_date` datetime; `search_count` → 1; `search_read` row `{"id":9,"name":"LOT-INK-2601","product_id":[4,"[INK-HP-85A] Mực in HP 85A"],"product_qty":28.0,"ref":"HĐ-2026-0015","expiration_date":"2028-06-30 00:00:00"}`. Call `search_lots(product_id=4, query="INK", extra_fields=["expiration_date"])`; assert domain `[("product_id","=",4), "|", ("name","ilike","INK"), ("ref","ilike","INK")]`, order `"name, id"`; result `LotSummary` product `RecordRef(4, ...)`, `ref`, `extra == {"expiration_date": "2028-06-30 00:00:00"}`.

- [ ] **Step 2: Run tests to verify failure**

Run: `uv run pytest tests/unit/test_inventory_products_lots.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'odoo_mcp.domains'`.

- [ ] **Step 3: Implement models + read service methods**

Rules:
- `_ref`: `[id, name]` → `RecordRef(id=int(id), name=str(name))`; `False`/`None`/other → `None`. `_ref_id` returns int id or `None`. `_first_id`: accept `int` or non-empty list first item; otherwise raise `OperationError("Odoo returned no id")`.
- `_fields_get`: call `client.call(model, "fields_get", attributes=["string","type","relation","readonly","required","store","selection"])`, cache result.
- Extra value normalization for read models: for each extra field, if metadata type is `many2one`, return `ref.model_dump()` when ref exists else `None`; otherwise return raw value. Build `extra` dict only for requested fields.
- `search_products`: core fields `id,name,default_code,type,is_storable,tracking,list_price,qty_available,free_qty,uom_id`; domain order: optional `("active","=",True)` when not include_archived, optional query group `"|",("name","ilike",query),("default_code","ilike",query)`, optional `("tracking","=",tracking)`; when `include_archived=True` pass `context={"active_test": False}` to both calls, otherwise omit context; call `search_count` then `search_read` with `fields`, `limit`, `offset`, `order="name, id"`. Map `sku` from `default_code` or None, `uom` from `uom_id`.
- `get_product`: core adds `description,barcode,active`; use `_present_fields`; call `read` with `ids=[product_id], fields=...`; if not rows raise `OdooNotFoundError(f"product.product {product_id} not found")`.
- `search_lots`: core `id,name,product_id,product_qty,ref`; domain product filter then query group on `name`/`ref`; order `"name, id"`; total via `search_count`; map `product` ref, `product_qty` float or None, `ref` or None.
- `describe_model`: reject model not in `ALLOWED_MODELS` with `OperationError` naming allowed models; filter metadata by case-insensitive substring of `query` against field `name`/`string`; sort fields by name; normalize selection to list of tuples when present.

- [ ] **Step 4: Run tests + lint/type**

Run: `uv run pytest tests/unit/test_inventory_products_lots.py -v`; `uv run ruff check src tests`; `uv run mypy src`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/odoo_mcp/domains tests/unit/conftest.py tests/unit/test_inventory_products_lots.py
git commit -m "feat: add inventory models and product/lot read service"
```

---

### Task 4: Read service for stock levels, warehouses, locations, transfers

**Files:**
- Modify: `src/odoo_mcp/domains/inventory/service.py`
- Test: `tests/unit/test_inventory_stock_read.py`

**Interfaces:**
- Add to `InventoryService`:
  - `async def get_stock_levels(self, *, product_id: int | None = None, warehouse_id: int | None = None, location_id: int | None = None, lot_id: int | None = None, include_zero: bool = False, limit: int = 20, offset: int = 0, extra_fields: list[str] | None = None) -> Page[StockLevel]`
  - `async def list_warehouses(self) -> list[Warehouse]`
  - `async def search_locations(self, *, warehouse_id: int | None = None, usage: str | None = None, query: str | None = None, limit: int = 20, offset: int = 0, extra_fields: list[str] | None = None) -> Page[Location]`
  - `async def search_transfers(self, *, state: str | None = None, query: str | None = None, limit: int = 20, offset: int = 0, extra_fields: list[str] | None = None) -> Page[TransferSummary]`
  - `async def get_transfer(self, picking_id: int) -> TransferDetail`

- [ ] **Step 1: Write failing tests (`tests/unit/test_inventory_stock_read.py`)**

Exact expectations:
- `test_get_stock_levels_groups_by_product_location_lot`: metadata stock.quant core fields; search_read rows: two rows same product 1/location 5/no lot (`quantity` 10/reserved 2 and quantity 5/reserved 1), row product 1/location 5/lot [9,"LOT-1"] quantity 4/reserved 0, row product 1/location 6/no lot quantity 1/reserved 0, row zero (quantity 0/reserved 0). Call `get_stock_levels(limit=2, offset=0)`; assert domain `[("location_id.usage","=","internal")]`; fields include core (`product_id,location_id,lot_id,quantity,reserved_quantity`); no `limit`/`offset` params sent to Odoo `search_read`; result `total == 3`, `len(items) == 2`, first group quantity 15, reserved 3, available 12, `lot is None`; second group lot `RecordRef(9,"LOT-1")`, quantity 4. With `include_zero=True` zero group appears and total 4.
- `test_get_stock_levels_filters_and_explicit_location`: call with `product_id=1, lot_id=9, location_id=8` → domain `[("product_id","=",1),("lot_id","=",9),("location_id","child_of",8)]` (no usage filter). Call with `warehouse_id=7` (warehouse `read` returns `[{"id":7,"lot_stock_id":[5,"WH/Stock"]}]`) → domain `[("location_id","child_of",5),("location_id.usage","=","internal")]`. Missing warehouse read `[]` → `OdooNotFoundError`. Extra fields on quant included from first raw row.
- `test_list_warehouses`: `search_read` fields `["id","name","code","lot_stock_id"]`, order `"id"`, returns `Warehouse` with `stock_location=RecordRef`.
- `test_search_locations_filters`: metadata stock.location core + `barcode` extra; call `warehouse_id=7, usage="internal", query="Kệ", limit=10, offset=0, extra_fields=["barcode"]`; assert domain `[("warehouse_id","=",7),("usage","=","internal"), "|", ("name","ilike","Kệ"), ("complete_name","ilike","Kệ")]`, order `"complete_name, id"`, limit/offset passed, `search_count` used; result `Location` maps parent `location_id` to `location`, `warehouse_id` to `warehouse`, extra barcode.
- `test_search_transfers_filters`: metadata stock.picking core + extra; call `state="assigned", query="SO-2026", limit=20, offset=0, extra_fields=["x_priority"]`; assert domain `[("state","=","assigned"), "|", ("name","ilike","SO-2026"), ("origin","ilike","SO-2026")]`, order `"id desc"`; result maps partner, picking_type, source_location, destination_location; `False` dates become `None`.
- `test_get_transfer_detail_with_lots`: handler metadata for stock.picking/stock.move/stock.move.line; `read` picking returns rows with `id=55,name="WH/OUT/00002",state="assigned",origin="SO-2026-0051",partner_id=[7,"Sao Mai"],picking_type_id=[11,"Deliveries"],location_id=[5,"WH/Stock"],location_dest_id=[6,"Customers"],scheduled_date="2026-12-28 08:00:00",date_done=False,note="<p>wait</p>"`; `search_read` stock.move returns one move (demand 5, quantity 5, state assigned, picked true); `search_read` stock.move.line returns lines: one with `lot_id=[9,"LOT-INK-2601"]`, `lot_name=False`, quantity 2, picked True, and one with `lot_id=False`, `lot_name="LOT-NEW"`, quantity 3. Assert `TransferDetail.moves`/`move_lines` map all refs, `lot` ref for first, `lot_name` for second, `note`; missing picking `read` returns `[]` → `OdooNotFoundError`. Also metadata omitting a move core field (e.g. `picked`) excludes it from fields and returns `picked=False`.

- [ ] **Step 2: Run tests to verify failure**

Run: `uv run pytest tests/unit/test_inventory_stock_read.py -v`
Expected: FAIL with `AttributeError`/missing methods.

- [ ] **Step 3: Implement methods**

Rules:
- `get_stock_levels`: metadata stock.quant; core `id,product_id,location_id,lot_id,quantity,reserved_quantity`; domain build in this order: product, lot, location `child_of`, warehouse `child_of` (warehouse read `ids=[warehouse_id], fields=["id","lot_stock_id"]`, missing → `OdooNotFoundError`), then if `location_id is None` add `("location_id.usage","=","internal")`. Fetch all matching quants (`search_read` with `fields`, `order="id"`; no limit/offset). Group by `(product_id, location_id, lot_id or 0)` summing `quantity` and `reserved_quantity`; `available_quantity = quantity - reserved_quantity`; extra from first row. Drop groups with `quantity == 0 and reserved_quantity == 0` when `include_zero=False`. Sort groups by `(product.id, location.id, lot.id if lot else 0)`; `total = len(groups)`; slice `[offset:offset+limit]`.
- `list_warehouses`: `search_read` stock.warehouse fields `["id","name","code","lot_stock_id"]` order `"id"`.
- `search_locations`: metadata stock.location; core `id,name,complete_name,usage,location_id,warehouse_id`; domain order: warehouse `("warehouse_id","=",...)`, usage, query group on `name`/`complete_name`; order `"complete_name, id"`; count/read with limit/offset; map `location`/`warehouse` refs.
- `search_transfers`: metadata stock.picking; core `id,name,state,origin,partner_id,picking_type_id,location_id,location_dest_id,scheduled_date,date_done`; domain order: state, query group on `name`/`origin`; order `"id desc"`; map refs; date values `False` → `None`, otherwise `str`.
- `get_transfer`: for each of stock.picking/stock.move/stock.move.line get metadata and `_present_fields`; reading picking uses `read(ids=[picking_id], fields=present_picking_fields)` (picking core adds `note`); empty list → `OdooNotFoundError`. `search_read` stock.move domain `[("picking_id","=",picking_id)]` fields present move core order `"id"`; stock.move.line same with line core (`id,product_id,lot_id,lot_name,quantity,picked,location_id,location_dest_id`). Map nested models; default numeric fields `0.0`, bool fields `False` when absent.

- [ ] **Step 4: Run tests + lint/type** (`uv run pytest tests/unit/test_inventory_stock_read.py -v`, `uv run ruff check src tests`, `uv run mypy src`) → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/odoo_mcp/domains/inventory/service.py tests/unit/test_inventory_stock_read.py
git commit -m "feat: add stock level, warehouse, location and transfer read service"
```

---

### Task 5: Product write service (`create_product`, `update_product`)

**Files:**
- Modify: `src/odoo_mcp/domains/inventory/service.py`
- Test: `tests/unit/test_inventory_product_write.py`

**Interfaces:**
- Add to `InventoryService`:
  - `async def create_product(self, *, name: str, sku: str | None = None, product_type: str = "consu", is_storable: bool = True, tracking: str = "none", list_price: float = 0.0, uom_id: int | None = None, extra_values: Mapping[str, Any] | None = None) -> ProductDetail`
  - `async def update_product(self, *, product_id: int, name: str | None = None, sku: str | None = None, list_price: float | None = None, description: str | None = None, extra_values: Mapping[str, Any] | None = None) -> ProductDetail`
  - Private `async def _validate_extra_values(self, model: str, extra_values: Mapping[str, Any] | None) -> dict[str, Any]` and `async def _resolve_default_uom_id(self) -> int`.

- [ ] **Step 1: Write failing tests (`tests/unit/test_inventory_product_write.py`)**

Use `monkeypatch.setattr(service, "get_product", AsyncMock(return_value=sentinel_detail))` so tests focus on writes (get_product itself is tested in Task 3). Handler tests (fake `Call` list) assert:
- `test_create_product_untracked_creates_template_and_returns_detail`: `ir.model.data.search_read` (domain `[("module","=","uom"),("name","=","product_uom_unit"),("model","=","uom.uom")]`, fields `["res_id"]`, limit 1) returns `[{"res_id": 1}]`; `product.template.create` with `vals_list=[{"name":"Laptop","type":"consu","is_storable":True,"tracking":"none","uom_id":1,"list_price":0.0}]` returns `[11]`; `product.template.read(ids=[11], fields=["product_variant_id"])` returns `[{"product_variant_id":[21,"Laptop"]}]`. Assert result is sentinel; get_product awaited with `(21,)`. No variant write call when no extras.
- `test_create_product_service_and_tracking_rules`: `product_type="service", is_storable=True, tracking="none"` → template vals `type:"service", is_storable:False`; `product_type="service", tracking="lot"` → `OperationError`; `product_type="consu", is_storable=False, tracking="lot"` → `OperationError`; no create call for errors.
- `test_create_product_sku_uom_and_extra_values`: with `uom_id=3`, `sku="LAP-9"`, `extra_values={"x_warranty_months": 24}`: no `ir.model.data` call; fields_get `product.product` metadata declares `x_warranty_months` integer writable stored; template vals include `"default_code":"LAP-9","uom_id":3`; after template create result `[11]` and read variant `[21]`; `product.product.write(ids=[21], vals={"x_warranty_months":24})`; `get_product` awaited with `extra_fields=["x_warranty_months"]`. Returns sentinel.
- `test_create_product_extra_values_validation`: handler metadata for product.product has `x_warranty_months` (integer, writable, stored), `x_readonly` (char, readonly true), `x_unstored` (char, store false), `x_lines` (one2many), `x_partner` (many2one), `x_tag` (selection `[["a","A"],["b","B"]]`), `x_flag` (boolean), `x_note` (char). Assert accepted: `{"x_warranty_months":24,"x_partner":5,"x_tag":"a","x_flag":True,"x_note":"hi"}` passed unchanged to variant write; `{"x_partner": None}` normalized to `{"x_partner": False}`. Assert `OperationError` (and no template create) for each: `{"type":"service"}` (managed), `{"name":"X"}` (managed), `{"nope":1}` (unknown), `{"x_readonly":"x"}`, `{"x_unstored":"x"}`, `{"x_lines":[1]}`, `{"x_partner":"5"}` (non-int many2one), `{"x_tag":"c"}` (invalid selection value).
- `test_resolve_default_uom_missing`: ir.model.data returns `[]` → `OperationError` mentioning `uom.product_uom_unit`, no template create.
- `test_update_product_updates_template_and_variant`: `product.product.read(ids=[21], fields=["id","product_tmpl_id"])` returns `[{"id":21,"product_tmpl_id":[11,"Laptop"]}]`; call `update_product(product_id=21, name="New", sku="SKU-2", list_price=12.5, description="<p>x</p>", extra_values={"x_warranty_months":36})`; assert `product.template.write(ids=[11], vals={"name":"New","list_price":12.5,"description":"<p>x</p>"})` and `product.product.write(ids=[21], vals={"default_code":"SKU-2","x_warranty_months":36})`; get_product awaited with `(21,)`.
- `test_update_product_partial_update`: only `sku="ONLY"` writes variant only; only `name="Only name"` writes template only; no extra call for untouched level. Missing product read `[]` → `OdooNotFoundError`; invalid extra_values → `OperationError` before any write.

- [ ] **Step 2: Run tests to verify failure** → `uv run pytest tests/unit/test_inventory_product_write.py -v` FAIL (missing methods).

- [ ] **Step 3: Implement**

Rules:
- `_validate_extra_values`: `None`/empty → `{}`. Get metadata via `_fields_get(model)`; for each key: unknown → `OperationError`; key in managed set `{"id","type","is_storable","tracking","uom_id","active","state","company_id","name","default_code","list_price","description"}` → `OperationError`; `readonly` true or `store` not true → error; allowed types `{"char","text","integer","float","boolean","date","datetime","selection","many2one"}` else error. For `many2one`: value `None` → `False`; value must be `int` (not bool) else error. For `selection`: metadata `selection` is list of `[key,label]`; value must equal one key else error. Other scalar values passed through unchanged.
- `create_product`: validate `product_type in {"consu","service"}` and `tracking in {"none","lot","serial"}`; if `product_type == "service"`: if tracking != "none" → `OperationError`; set `is_storable=False`. If tracking != "none" and not is_storable → `OperationError("Tracking requires a storable product")`. Resolve UoM: supplied id or `_resolve_default_uom_id()` (ir.model.data search_read as specified; none → `OperationError`). Validate extras against `product.product`. Template vals: `name`, `type`, `is_storable`, `tracking`, `uom_id`, `list_price`, plus `default_code` when `sku is not None`; call `product.template.create(vals_list=[vals])`, `template_id = _first_id(result)`, read `product.template` `ids=[template_id], fields=["product_variant_id"]`; if no variant → `OperationError`; if extras: `product.product.write(ids=[variant_id], vals=extras)`. Return `await self.get_product(variant_id, extra_fields=list(extras) if extras else None)`.
- `update_product`: read `product.product` `ids=[product_id], fields=["id","product_tmpl_id"]`; empty → `OdooNotFoundError`; `tmpl_id = _ref_id(row["product_tmpl_id"])` (missing → `OperationError`). Validate extras first. Template vals for provided `name`/`list_price`/`description`; variant vals for provided `sku` under `default_code` + extras. Call `product.template.write` if template vals non-empty, `product.product.write` if variant vals non-empty. Return `await self.get_product(product_id, extra_fields=list(extras) if extras else None)`.

- [ ] **Step 4: Run tests + lint/type** → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/odoo_mcp/domains/inventory/service.py tests/unit/test_inventory_product_write.py
git commit -m "feat: add product create and update service"
```

---

### Task 6: `adjust_stock` service (stock quantities + lots/serials)

**Files:**
- Modify: `src/odoo_mcp/domains/inventory/service.py`
- Test: `tests/unit/test_inventory_adjust_stock.py`

**Interfaces:**
- Add `async def adjust_stock(self, *, product_id: int, location_id: int, quantity: float, lot_id: int | None = None, lot_name: str | None = None, reason: str | None = None) -> StockLevel` (`reason` accepted and ignored by service; recorded by tools audit).

- [ ] **Step 1: Write failing tests (`tests/unit/test_inventory_adjust_stock.py`)**

Standard fake responses: `product.product.read` row; `stock.location.read` row; `stock.quant.search_read` domain `[("product_id","=",...),("location_id","=",...),("lot_id","=",lot_or_False)]` fields `["id","product_id","location_id","lot_id","owner_id","package_id"]`; `stock.lot` read/search; `stock.quant` create/write/action/read. Tests:
- `test_adjust_untracked_creates_quant_and_applies`: product `{id:1,name:"Paper",type:"consu",is_storable:True,tracking:"none"}`, location `{id:5,name:"WH/Stock",complete_name:"WH/Stock",usage:"internal",company_id:[1,"Co"]}`, quant search `[]`, create returns `[100]`, action_apply_inventory returns `None`, read quant returns row quantity 7 reserved 0 available 7. Call `adjust_stock(product_id=1, location_id=5, quantity=7, reason="count")`. Assert quant create vals include `{"product_id":1,"location_id":5,"inventory_quantity":7.0,"inventory_quantity_set":True}` and no `lot_id`/`lot_name`/`reason` keys; `action_apply_inventory` called `ids=[100]`; result `StockLevel(product=RecordRef(1,"Paper"), location=RecordRef(5,"WH/Stock"), lot=None, quantity=7.0, reserved_quantity=0.0, available_quantity=7.0)`.
- `test_adjust_untracked_existing_quant_writes`: search returns one quant id 100 no owner/package → `stock.quant.write(ids=[100], vals={"inventory_quantity":7.0,"inventory_quantity_set":True})`; no create.
- `test_adjust_rejects_non_storable`: product type service or is_storable False → `OperationError`; no location/quant calls.
- `test_adjust_untracked_rejects_lot_fields_and_multiple_or_owned_quants`: tracking none + `lot_name="L"` → `OperationError`; search returns 2 quants → `OperationError`; 1 quant with `owner_id:[9,"Owner"]` → `OperationError`; 1 quant with `package_id:[3,"PACK"]` → `OperationError`.
- `test_adjust_tracked_requires_exactly_one_lot_ref`: parametrize tracking lot/serial with neither, or both `lot_id=9, lot_name="L"` → `OperationError`; no quant calls.
- `test_adjust_lot_id_must_belong_to_product`: tracking lot, `lot_id=9`; `stock.lot.read(ids=[9], fields=["id","name","product_id"])` returns `[{"id":9,"name":"LOT-1","product_id":[2,"Other"]}]` → `OperationError` matching `does not belong`; no quant calls. Matching product proceeds; quant create/write vals include `lot_id=9` and result lot `RecordRef(9,"LOT-1")`.
- `test_adjust_lot_name_resolves_existing_or_creates`: tracking lot `lot_name="LOT-NEW"`; `stock.lot.search_read` domain `[("name","=","LOT-NEW"),("product_id","=",1)]` fields `["id","name","product_id"]` limit 1: empty → `stock.lot.create(vals_list=[{"name":"LOT-NEW","product_id":1,"company_id":1}])` returns `[9]`; existing → no create. Note: include `company_id` from location `company_id` when present; omit when absent.
- `test_adjust_serial_quantity_rules`: tracking serial quantity 2 → `OperationError`; quantity 0.5 → `OperationError`; quantity 0 accepted (quant vals `inventory_quantity: 0.0`); quantity 1 accepted.
- `test_adjust_returns_wizard_error`: `action_apply_inventory` returns `{"res_model":"stock.inventory.conflict","type":"ir.actions.act_window"}` → `OperationError` message contains `stock.inventory.conflict`; no read-back call.
- `test_adjust_location_missing_raises`: `stock.location.read` returns `[]` → `OdooNotFoundError`. Gold check: `reason` never appears in any Odoo call params.

- [ ] **Step 2: Run tests to verify failure** → `uv run pytest tests/unit/test_inventory_adjust_stock.py -v` FAIL.

- [ ] **Step 3: Implement**

Flow:
1. Read product `ids=[product_id], fields=["id","name","type","is_storable","tracking"]`; empty → `OdooNotFoundError`. If `type != "consu"` or not `is_storable` → `OperationError("Product ... is not storable")`. Read location `ids=[location_id], fields=["id","name","complete_name","usage","company_id"]`; empty → `OdooNotFoundError`.
2. Tracking rules as spec: none rejects lot fields; lot/serial require exactly one of lot_id/lot_name; serial quantity not in `(0, 1)` → error. Quantity already >= 0 from schema; also reject `< 0` defensively.
3. Resolve lot: `lot_id`: `stock.lot.read(ids=[lot_id], fields=["id","name","product_id"])`, verify product id matches else error; `lot_name`: strip, reject empty; search existing by exact name+product; if none create `stock.lot` with `name`, `product_id`, and `company_id` from location's company ref when present; use new/existing lot.
4. Quant lookup domain product+location+`lot_id = lot_ref.id if lot else False`; fields include owner_id/package_id. `len > 1` or (`len == 1` and (owner or package)) → `OperationError`. If none: `stock.quant.create(vals_list=[{"product_id":pid,"location_id":loc,"inventory_quantity":quantity,"inventory_quantity_set":True} + ({"lot_id": lot.id} if lot else {})])`, `quant_id=_first_id`. Else `stock.quant.write(ids=[quant_id], vals={"inventory_quantity":quantity,"inventory_quantity_set":True})`.
5. `result = client.call("stock.quant","action_apply_inventory", ids=[quant_id])`; if `isinstance(result, dict)` → `OperationError` naming `result.get("res_model")` (e.g. wizard conflict). Read quant back `ids=[quant_id], fields=["id","product_id","location_id","lot_id","quantity","reserved_quantity","available_quantity"]`; build `StockLevel` (available = row field if present else quantity-reserved).

- [ ] **Step 4: Run tests + lint/type** → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/odoo_mcp/domains/inventory/service.py tests/unit/test_inventory_adjust_stock.py
git commit -m "feat: add lot-aware stock adjustment service"
```

---

### Task 7: `create_transfer` service (lot/serial lines + allocation)

**Files:**
- Modify: `src/odoo_mcp/domains/inventory/service.py`
- Test: `tests/unit/test_inventory_create_transfer.py`

**Interfaces:**
- Add `async def create_transfer(self, *, transfer_type: str, warehouse_id: int, lines: Sequence[TransferLineInput], source_location_id: int | None = None, destination_location_id: int | None = None, origin: str | None = None, note: str | None = None) -> TransferDetail`.

- [ ] **Step 1: Write failing tests (`tests/unit/test_inventory_create_transfer.py`)**

Use `monkeypatch.setattr(service, "get_transfer", AsyncMock(return_value=sentinel_detail))`. Shared warehouse read response: `[{"id":1,"name":"Kho Hà Nội","code":"WH","lot_stock_id":[5,"WH/Stock"],"in_type_id":[10,"Receipts"],"out_type_id":[11,"Deliveries"],"int_type_id":[12,"Internal"],"company_id":[1,"Co"]}]`; warehouse read fields include `company_id`; picking type read `ids=[<pt_id>], fields=["id","name","code","default_location_src_id","default_location_dest_id"]`. Location read for source+dest `ids=sorted([...]), fields=["id","name","complete_name","usage","company_id"]`.

Tests (assert exact `stock.picking.create` `vals_list`, action calls, move lines, errors):
- `test_untracked_incoming_sums_duplicate_product_lines`: warehouse, type 10 (src [4,"Vendors"], dest [5,"WH/Stock"]), product read `ids=[1]` → `{id:1,name:"Paper",type:"consu",is_storable:True,tracking:"none",active:True,uom_id:[1,"Units"]}`; lines `[TransferLineInput(product_id=1, quantity=2), TransferLineInput(product_id=1, quantity=3)]`; `origin="PO-X"`. Assert picking create vals `{"picking_type_id":10,"location_id":4,"location_dest_id":5,"origin":"PO-X","note":False,"move_ids":[(0,0,{"product_id":1,"product_uom_qty":5.0,"location_id":4,"location_dest_id":5})]}`; returns `[55]`; `action_confirm` called `ids=[55]`; state read returns `"assigned"` → no `action_assign`; no `stock.move`/`stock.move.line` calls; result sentinel and `get_transfer` awaited with `(55,)`.
- `test_incoming_new_lot_name_uses_lot_name_on_move_line`: product tracking `lot`; line `lot_name="LOT-NEW"`; `stock.lot.search_read` name/product returns `[]`; confirm, state assigned; `stock.move.search_read` domain `[("picking_id","=",55)]` returns `[{"id":77,"product_id":[1,"Ink"]}]`; auto lines search `stock.move.line` domain `[("move_id","in",[77])]` fields `["id"]` returns `[{"id":201}]`; `unlink` ids `[201]`. Assert `stock.move.line.create` `vals_list` has one dict `{"move_id":77,"picking_id":55,"product_id":1,"product_uom_id":1,"quantity":5.0,"lot_name":"LOT-NEW","location_id":4,"location_dest_id":5,"company_id":1}` (no `lot_id`).
- `test_incoming_existing_lot_name_resolves_lot_id`: `stock.lot.search_read` returns `[{"id":9,"name":"LOT-OLD","product_id":[1,"Ink"]}]`; move line vals use `"lot_id":9` and no `lot_name`.
- `test_incoming_serial_two_lines_one_move_two_move_lines`: tracking serial; lines distinct `lot_name="SN-1"` and `"SN-2"`, quantity 1 each; search lots for both empty; picking create has one move `product_uom_qty:2.0`; move line create has 2 dicts each quantity 1 with respective `lot_name`; duplicate `(product, lot_name="SN-1")` twice → `OperationError` before any picking create; duplicate existing `(product, lot_id=9)` lines → `OperationError`.
- `test_outgoing_allocates_child_location_quants`: product tracking `lot`, line lot_id=9 qty 5; outgoing type 11 src 5 dest 6; `stock.lot.read(ids=[9], fields=["id","name","product_id"])` returns product match; `stock.quant.search_read` domain `[("product_id","=",1),("lot_id","=",9),("location_id","child_of",5)]` fields `["location_id","quantity","reserved_quantity"]` returns `[{"location_id":[8,"WH/Stock/Kệ A1"],"quantity":10,"reserved_quantity":4}]`; picking/move/confirm; move search returns `[{"id":80,"product_id":[1,"Ink"]}]`; auto line id 301 unlinked; new line dict has `"location_id":8` (child), `"location_dest_id":6`, `"lot_id":9` and qty 5 (not parent 5).
- `test_outgoing_splits_across_child_locations`: rows loc 8 avail 5 and loc 9 avail 4, required 7 → two move line dicts: loc 8 qty 5, loc 9 qty 2 (sorted location id ascending).
- `test_outgoing_insufficient_available_rejected_before_create`: rows qty 5 reserved 1, required 5 → `OperationError` message contains product id/name, lot name/id, `5` and `4`; no `stock.picking.create` call.
- `test_validates_lines_and_locations_before_writing` (parametrize; assert `OperationError` and no picking create): untracked with `lot_name`; tracked lot with no lot ref; tracked lot with both; serial quantity 2; outgoing lot_name unknown (`search_read` returns `[]`); lot_id belongs other product; archived product (`active` False); service product (`type="service", is_storable=False`); source == destination (internal default src/dest both `[5,"WH/Stock"]`); line quantity <= 0 rejected by Pydantic schema (`TransferLineInput`). Override test: explicit `source_location_id=40`, `destination_location_id=50` sends those in picking vals.
- `test_assign_called_when_confirm_leaves_confirmed`: untracked incoming; after confirm, state read `"confirmed"` → `action_assign` called `ids=[55]`. (Implement state read via `stock.picking.read(ids=[55], fields=["state"])`; if state `"confirmed"` call `action_assign`.)

- [ ] **Step 2: Run tests to verify failure** → `uv run pytest tests/unit/test_inventory_create_transfer.py -v` FAIL.

- [ ] **Step 3: Implement**

1. Validate `transfer_type` in incoming/outgoing/internal. Read warehouse `ids=[warehouse_id], fields=["id","name","code","lot_stock_id","in_type_id","out_type_id","int_type_id","company_id"]`; empty → `OdooNotFoundError`. Pick type id field (`in_type_id`/`out_type_id`/`int_type_id`); missing → `OperationError`. Read picking type `ids=[pt_id], fields=["id","name","code","default_location_src_id","default_location_dest_id"]`. Resolve source/dest: explicit id else default ref; missing → `OperationError`; equal → `OperationError`; read both locations `ids=sorted({source,dest}), fields=["id","name","complete_name","usage","company_id"]`; missing rows → `OdooNotFoundError`.
2. Read all products in one `product.product.read(ids=sorted(unique product_ids), fields=["id","name","type","is_storable","tracking","active","uom_id"])`; missing product id or row missing required key → `OperationError`/`OdooNotFoundError`. Validate each line: active and storable (`type == "consu"` and `is_storable`), required exact one lot ref for tracking, none rejects lot refs, serial quantity == 1 (exact float 1.0). Resolve lot refs per rules: incoming lot_id read/verify product; incoming lot_name search existing by name/product (existing → lot_id; none → pending new name); outgoing/internal lot_id read/verify or lot_name search existing (none → `OperationError("Lot ... not found for product ...")`). Build line plan entries with product, quantity, `lot_id: int | None`, `lot_name: str | None`, normalized duplicate key `(product_id, ("id", lot_id) or ("name", lot_name))`; duplicate → `OperationError`.
3. Pre-check/allocate tracked lines for outgoing/internal: group required qty by `(product_id, lot_id)`. For each pair query `stock.quant.search_read(domain=[("product_id","=",pid),("lot_id","=",lid),("location_id","child_of",source_id)], fields=["location_id","quantity","reserved_quantity"])`; aggregate available per location id (`quantity - reserved_quantity`), keep positive buckets sorted by location id; total available < required → `OperationError` listing product id/name, lot name/id, required, available. Allocate per line FIFO across sorted buckets producing move-line specs `(line, location_id, qty)`. Note: a tracked product may have multiple input lines with different lots; demand is sum of all its lines.
4. Create picking with nested `move_ids`: one move per unique product (sum quantities) preserving first-seen product order; `{"picking_type_id":pt_id,"location_id":source_id,"location_dest_id":dest_id,"origin":origin or False,"note":note or False,"move_ids":[(0,0,{"product_id":pid,"product_uom_qty":total,"location_id":source_id,"location_dest_id":dest_id}) ...]}`; call `stock.picking.create(vals_list=[vals])`; `picking_id=_first_id`. Call `action_confirm(ids=[picking_id])`. Read state `ids=[picking_id], fields=["state"]`; if `"confirmed"` call `action_assign(ids=[picking_id])`.
5. For tracked products only: read moves `stock.move.search_read(domain=[("picking_id","=",picking_id),("product_id","in",tracked_product_ids)], fields=["id","product_id"], order="id")`; map product id → move id (missing → `OperationError`). Auto lines `stock.move.line.search_read(domain=[("move_id","in",move_ids)], fields=["id"])`; if any call `unlink(ids=[...])`. Build all explicit line vals (one per allocation spec): `move_id`, `picking_id`, `product_id`, `product_uom_id` (product's `uom_id` id), `quantity` (float), `location_id` (incoming source; outgoing/internal allocated location), `location_dest_id` (destination), `company_id` (warehouse company ref id); plus `lot_name` when pending new incoming lot else `lot_id`. Call `stock.move.line.create(vals_list=vals_list)` once if non-empty. Untracked products keep Odoo auto move lines.
6. Return `await self.get_transfer(picking_id)`.

- [ ] **Step 4: Run tests + lint/type** → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/odoo_mcp/domains/inventory/service.py tests/unit/test_inventory_create_transfer.py
git commit -m "feat: add lot-aware transfer creation service"
```

---

### Task 8: `validate_transfer` service

**Files:**
- Modify: `src/odoo_mcp/domains/inventory/service.py`
- Test: `tests/unit/test_inventory_validate_transfer.py`

**Interfaces:**
- Add `async def validate_transfer(self, picking_id: int) -> TransferDetail`.

- [ ] **Step 1: Write failing tests (`tests/unit/test_inventory_validate_transfer.py`)**

Monkeypatch `service.get_transfer` with `AsyncMock(return_value=sentinel_detail)`. Handler provides picking read (`ids=[55], fields=["id","name","state"]`), moves `search_read(domain=[("picking_id","=",55)], fields=[...], order="id")`, products `read(ids=[...], fields=["id","name","tracking"])`, lines `search_read(domain=[("picking_id","=",55)], fields=[...], order="id")`, `button_validate(ids=[55])`, and a second picking read for final state. Tests:
- `test_validate_transfer_success`: first picking read `"assigned"`; moves: product 1 demand 5 qty 5; product 2 demand 2 qty 2; products tracking none / lot; lines: product 2 lot `[9,"LOT-1"]` qty 2, product 1 no lot qty 5; `button_validate` returns `True`; second picking read `"done"`; result is sentinel; get_transfer awaited with `(55,)`.
- `test_validate_transfer_accepts_pending_lot_name`: tracked line with `lot_id=False`, `lot_name="LOT-NEW"` qty 1 → success path.
- `test_validate_transfer_rejects_non_assigned`: parametrize state `draft`, `confirmed`, `done`, `cancel` → `OperationError` mentioning state; `button_validate` never called.
- `test_validate_transfer_rejects_shortage`: state assigned; move demand 5 qty 4 → `OperationError` message contains product, demand `5`, actual `4`; no button_validate. Zero moves → `OperationError`.
- `test_validate_transfer_rejects_tracked_line_missing_lot`: state assigned; move product tracking lot demand 1 qty 1; line qty 1 with lot_id False and lot_name False → `OperationError` mentioning lot/serial; no button_validate.
- `test_validate_transfer_wizard_dict_raises`: `button_validate` returns `{"type":"ir.actions.act_window","res_model":"stock.backorder.confirmation"}` → `OperationError` message contains `stock.backorder.confirmation` (and "wizard"); get_transfer not awaited.
- `test_validate_transfer_state_not_done_after_validate`: `button_validate` returns `True`; second picking read `"assigned"` → `OperationError` mentioning state; get_transfer not awaited.

- [ ] **Step 2: Run tests to verify failure** → `uv run pytest tests/unit/test_inventory_validate_transfer.py -v` FAIL.

- [ ] **Step 3: Implement**

1. Read picking `ids=[picking_id], fields=["id","name","state"]`; empty → `OdooNotFoundError`; state != `"assigned"` → `OperationError(f"Transfer {picking_id} is in state '{state}'; only assigned transfers can be validated")`.
2. Read moves `stock.move.search_read(domain=[("picking_id","=",picking_id)], fields=["id","product_id","product_uom_qty","quantity"], order="id")`; empty → `OperationError`. For each move: demand float > 0 and `abs(actual - demand) <= 1e-6` else `OperationError` mentioning product id/name (resolve names from product read if helpful), demand, actual, and hint to check stock/lots. Read products for move product ids `product.product.read(ids=sorted(...), fields=["id","name","tracking"])`; map tracking.
3. Read lines `stock.move.line.search_read(domain=[("picking_id","=",picking_id)], fields=["id","product_id","lot_id","lot_name","quantity"], order="id")`; for every line with quantity > 0 whose product tracking != `"none"`: require `lot_id` truthy or non-empty `lot_name` else `OperationError` mentioning product/lot/serial.
4. `result = client.call("stock.picking","button_validate", ids=[picking_id])`; if `isinstance(result, dict)` → `OperationError` including `result.get("res_model")` and word "wizard" (do not validate). Read picking state again `ids=[picking_id], fields=["state"]`; if state != `"done"` → `OperationError(f"Transfer {picking_id} did not complete validation (state: {state})")`. Return `await self.get_transfer(picking_id)`.

- [ ] **Step 4: Run tests + lint/type** → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/odoo_mcp/domains/inventory/service.py tests/unit/test_inventory_validate_transfer.py
git commit -m "feat: add transfer validation service"
```

---

### Task 9: Tool registration, schemas, annotations and audit hooks

**Files:**
- Create: `src/odoo_mcp/runtime.py`, `src/odoo_mcp/domains/inventory/tools.py`
- Test: `tests/unit/test_inventory_tools.py`

**Interfaces:**
- `runtime.py`: `@dataclass(frozen=True, slots=True) class AppState: service: InventoryService`.
- `tools.py`: `def register_tools(mcp: MCPServer, *, read_only: bool = True) -> None`.
- Always registered (9 read tools): `search_products`, `get_product`, `search_lots`, `get_stock_levels`, `list_warehouses`, `search_locations`, `search_transfers`, `get_transfer`, `describe_model`.
- Registered only when `read_only is False` (5 write tools): `create_product`, `update_product`, `adjust_stock`, `create_transfer`, `validate_transfer`.
- Tool annotations (module-level constants):
  - `_READ = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)` for all read tools.
  - `_CREATE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False)` for `create_product`, `create_transfer`.
  - `_UPDATE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False)` for `update_product`.
  - `_DESTRUCTIVE = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False)` for `adjust_stock`, `validate_transfer`.
- Each tool function is defined inside `register_tools` and decorated with `@mcp.tool(annotations=...)`. Its first parameter is `ctx: Context[AppState]` (hidden from the JSON schema by the SDK); service lookup is `ctx.request_context.lifespan_context.service`.
- Tool input shapes (all optional fields default as shown; use `Annotated[..., Field(description=..., ge=..., le=...)]` for bounds/descriptions):
  - `search_products(ctx, query=None, tracking: Literal["none","lot","serial"] | None = None, include_archived=False, limit=20 [1..100], offset=0 [>=0], extra_fields=None) -> Page[ProductSummary]`
  - `get_product(ctx, product_id >0, extra_fields=None) -> ProductDetail`
  - `search_lots(ctx, product_id: int | None >0 = None, query=None, limit=20 [1..100], offset=0 [>=0], extra_fields=None) -> Page[LotSummary]`
  - `get_stock_levels(ctx, product_id=None, warehouse_id=None, location_id=None, lot_id=None, include_zero=False, limit=20 [1..100], offset=0 [>=0], extra_fields=None) -> Page[StockLevel]`
  - `list_warehouses(ctx) -> list[Warehouse]`
  - `search_locations(ctx, warehouse_id=None, usage: str | None = None, query=None, limit=20 [1..100], offset=0 [>=0], extra_fields=None) -> Page[Location]`
  - `search_transfers(ctx, state=None, query=None, limit=20 [1..100], offset=0 [>=0], extra_fields=None) -> Page[TransferSummary]`
  - `get_transfer(ctx, picking_id >0) -> TransferDetail`
  - `describe_model(ctx, model: str, query=None) -> ModelDescription`
  - `create_product(ctx, name: str, sku=None, product_type: Literal["consu","service"]="consu", is_storable=True, tracking: Literal["none","lot","serial"]="none", list_price=0.0, uom_id: int | None >0 = None, extra_values=None) -> ProductDetail`
  - `update_product(ctx, product_id >0, name=None, sku=None, list_price=None, description=None, extra_values=None) -> ProductDetail`
  - `adjust_stock(ctx, product_id >0, location_id >0, quantity: float [>=0, finite], lot_id: int | None >0 = None, lot_name=None, reason=None) -> StockLevel`
  - `create_transfer(ctx, transfer_type: Literal["incoming","outgoing","internal"], warehouse_id >0, lines: list[TransferLineInput] [min_length=1], source_location_id: int | None >0 = None, destination_location_id: int | None >0 = None, origin=None, note=None) -> TransferDetail`
  - `validate_transfer(ctx, picking_id >0) -> TransferDetail`
- All `extra_fields` tool parameters are `list[str] | None = None`; all `extra_values` parameters are `dict[str, Any] | None = None`. Parameter descriptions must state that `reason` is only written to the local audit log and not stored in Odoo, and that `product_id` is a `product.product` variant id.
- Error mapping in every tool: catch `(OdooError, OperationError) as exc` and `raise ToolError(str(exc)) from exc`. Never include `debug`, API keys, or tracebacks in messages.
- Write audit (all write tools call `audit_write` from `core.safety`):
  - `create_product`: failure target `product:new`; success target `product:{result.id}`, details `{"name": name, "sku": sku, "tracking": tracking}`.
  - `update_product`: target `product:{product_id}`; details include keys supplied (excluding None) plus `extra_value_fields` sorted list when extras present.
  - `adjust_stock`: target `product:{product_id} location:{location_id}`; details `{"quantity": quantity, "lot_id": lot_id, "lot_name": lot_name, "reason": reason}`. Audit success after the service call; record `reason` only in audit details, never in Odoo payloads.
  - `create_transfer`: failure target `warehouse:{warehouse_id}`; success target `picking:{result.id}`, details `{"transfer_type": transfer_type, "warehouse_id": warehouse_id, "line_count": len(lines), "origin": origin}`.
  - `validate_transfer`: target `picking:{picking_id}`; details `{"picking_id": picking_id}`.
  - On `(OdooError, OperationError)`: log `success=False` with `error=str(exc)`, then map to `ToolError`. On any other `Exception`: log `success=False` with `error=type(exc).__name__`, then re-raise (SDK handles unexpected errors).
- Tool docstrings (Google style, English) are the model-facing descriptions. Each must have a concise summary, `Args`, `Returns`, and `Raises` (mentioning `ToolError` and `OdooError`), and state key caveats (IDs first, read-only tool absence, `adjust_stock` multi-call/non-atomic, lot/serial rules and duplicate restrictions, `validate_transfer` only accepts `assigned`).
- `register_tools` emits no logging and performs no Odoo calls during registration.

- [ ] **Step 1: Write failing tool tests (`tests/unit/test_inventory_tools.py`)**

Use a `StubService` with `AsyncMock` methods and a small factory:
```python
from contextlib import asynccontextmanager
from mcp import Client
from mcp.server import MCPServer
from odoo_mcp.core.schemas import Page
from odoo_mcp.domains.inventory.models import ProductSummary
from odoo_mcp.domains.inventory.tools import register_tools
from odoo_mcp.runtime import AppState

def make_server(service, *, read_only=True):
    @asynccontextmanager
    async def lifespan(_server):
        yield AppState(service=service)
    mcp = MCPServer("test", lifespan=lifespan)
    register_tools(mcp, read_only=read_only)
    return mcp
```
Tests and exact expectations:
- `test_read_only_mode_hides_write_tools_and_sets_annotations`: with `read_only=True`, `Client(mcp).list_tools()` names equal exactly the 9 read tool names; every tool has `annotations.read_only_hint is True`, `destructive_hint is False`, `open_world_hint is False`, non-empty `description`, and `"ctx"` not in `input_schema["properties"]`. With `read_only=False`, names equal all 14 tools; write annotations: `adjust_stock` and `validate_transfer` have `read_only_hint is False` and `destructive_hint is True`; `create_product` and `create_transfer` have `read_only_hint is False` and `destructive_hint is False`; `update_product` has `read_only_hint is False`; all write tools have `open_world_hint is False`.
- `test_read_tool_returns_structured_content_and_forwards_arguments`: stub `search_products` returns `Page[ProductSummary](items=[ProductSummary(id=1, name="Paper")], total=25, limit=2, offset=4)`. Call tool via `Client` with `{"query":"Paper","tracking":"none","include_archived":False,"limit":2,"offset":4,"extra_fields":["x_warranty_months"]}`; assert `is_error is False`, `structured_content` equals `{"items":[{"id":1,"name":"Paper",...,"extra":{}}],"total":25,"limit":2,"offset":4}` (assert relevant keys/subset instead of exhaustive formatting), stub awaited once with the same keyword arguments, and `list_warehouses` structured content for a list result is accessible (`structured_content["result"]`).
- `test_domain_errors_become_tool_errors`: stub `get_product` raises `OperationError("Unknown field 'nope' on model 'product.product'")`; result `is_error is True`, text contains `Unknown field 'nope'`; stub `search_products` raises `OdooAuthError("Invalid API key")`; result `is_error is True`, text contains `Invalid API key`, and does not contain `Traceback` or `debug`.
- `test_tool_input_bounds_are_enforced`: call `search_products` with `limit=101`; `search_products` with `offset=-1`; `get_product` with `product_id=0`; `get_stock_levels` with `lot_id=0`; `create_transfer` (read_only=False) with `lines=[]`; `adjust_stock` with `quantity=-1`. Every result has `is_error is True`, text mentions the offending field, and the corresponding stub was not called.
- `test_all_write_tools_forward_args_and_audit_success` (use `caplog` at INFO for `odoo_mcp.audit`, `read_only=False`; stub returns real `ProductDetail`/`StockLevel`/`TransferDetail` models with ids): call each write tool once through `Client` with minimal valid arguments (`create_transfer` lines as JSON dicts include `product_id`, `quantity`, `lot_id` or `lot_name`; assert stub received `TransferLineInput` instances). Assert stub calls forward all parameters, including `reason="integration reason"` to `adjust_stock`, and every call has a success audit record with the expected `tool` and `target` (`product:<id>`, `product:21`, `product:1 location:5`, `picking:55`, `picking:55`) and `success: true`. Assert the `adjust_stock` audit JSON contains `"reason": "integration reason"`.
- `test_write_tool_failure_is_audited_and_mapped`: stub `adjust_stock` raises `OperationError("Insufficient available quantity")`; call through `Client`; assert `is_error is True`, text contains `Insufficient available quantity`, and audit log has `tool="adjust_stock"`, `target="product:1 location:5"`, `success=false`, `error="Insufficient available quantity"`. Stub `create_product` raises `OdooServerError("Boom")`; assert `is_error is True` and audit has `tool="create_product"`, `target="product:new"`, `success=false`.
- `test_adjust_stock_never_sends_reason_to_odoo`: covered by Task 6 gold check with the real service; add a tool-layer check that with a real `InventoryService(FakeOdooClient(handler))` in the lifespan, `reason` appears only in the audit record and never in any fake client `Call` params. Use the minimal handler from Task 6's untracked success case.

- [ ] **Step 2: Run tests to verify failure**

Run: `uv run pytest tests/unit/test_inventory_tools.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'odoo_mcp.domains.inventory.tools'` (and `odoo_mcp.runtime`).

- [ ] **Step 3: Implement `runtime.py` and `tools.py`**

Create `runtime.py` with the frozen dataclass (`AppState`). Create `tools.py` with the four annotation constants, `register_tools`, and nested tool functions as specified. Keep module imports clean: `tools.py` imports `mcp.server.MCPServer`, `mcp.server.mcpserver.Context`, `mcp.server.mcpserver.exceptions.ToolError`, `mcp.types.ToolAnnotations`, `odoo_mcp.core.errors.{OdooError, OperationError}`, `odoo_mcp.core.safety.audit_write`, `odoo_mcp.domains.inventory.models`, `odoo_mcp.domains.inventory.service.InventoryService`, and `odoo_mcp.runtime.AppState`. Do not import `mcp` in `core/`, `runtime.py`, or `service.py`/`models.py`.

- [ ] **Step 4: Run tests + lint/type**

Run: `uv run pytest tests/unit/test_inventory_tools.py -v`; `uv run ruff check src tests`; `uv run ruff format --check .`; `uv run mypy src`
Expected: PASS; all tool docstrings pass Google pydocstyle rules.

- [ ] **Step 5: Commit**

```bash
git add src/odoo_mcp/runtime.py src/odoo_mcp/domains/inventory/tools.py tests/unit/test_inventory_tools.py
git commit -m "feat: add inventory MCP tool registration with read-only gating"
```

---

### Task 10: Server factory, lifespan, CLI entrypoint and logging

**Files:**
- Create: `src/odoo_mcp/server.py`, `src/odoo_mcp/__main__.py`
- Modify: `pyproject.toml` (add `[project.scripts]`)
- Test: `tests/unit/test_server.py`

**Interfaces:**
- `server.py`:
  - `def create_server(settings: Settings, *, client: OdooClient | None = None) -> MCPServer`.
  - Lifespan: `@asynccontextmanager async def lifespan(_: MCPServer) -> AsyncIterator[AppState]`. If `client is None`, create `Json2Client(str(settings.odoo_url), settings.odoo_api_key, database=settings.odoo_database, timeout=settings.odoo_timeout)` inside the lifespan and remember it is owned; build `InventoryService(active_client)`; `try: yield AppState(service=service)` / `finally: if owned is not None: await owned.aclose()`. An injected client is used as-is and never closed by the server.
  - `mcp = MCPServer("odoo-mcp", instructions=_instructions(settings.odoo_mcp_read_only), lifespan=lifespan)`; call `register_tools(mcp, read_only=settings.odoo_mcp_read_only)`; return `mcp`.
  - `_instructions(read_only: bool) -> str`: short English instructions saying to use `search_*`/`list_*` tools to get IDs before `get_*`/write calls, to use `describe_model` to discover custom fields, to confirm with the user before stock/data changes, and to state that write tools are not registered in read-only mode (otherwise that write tools are enabled and Odoo permissions still apply).
- `__main__.py`:
  - `def main() -> None` (sync; registered as console script `odoo-mcp = "odoo_mcp.__main__:main"`). Load `settings = Settings()` inside `try/except ValidationError`. On validation error, print a safe one-line configuration summary to `sys.stderr` built only from `exc.errors()` field locations (`'.'.join(str(part) for part in err['loc'])`) and messages (`err['msg']`) — never print input values or the API key — then `raise SystemExit(2) from None`. Stdout stays empty.
  - Configure logging with `logging.basicConfig(stream=sys.stderr, level=settings.odoo_mcp_log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s", force=True)`; never configure a stdout handler.
  - Build `server = create_server(settings)`; for `"stdio"` call `server.run(transport="stdio")`; for `"streamable-http"` call `server.run(transport="streamable-http", host=settings.odoo_mcp_host, port=settings.odoo_mcp_port)`.
  - Add `if __name__ == "__main__": main()` for `python -m odoo_mcp` (guard so imports have no side effects).
- `pyproject.toml`: add
  ```toml
  [project.scripts]
  odoo-mcp = "odoo_mcp.__main__:main"
  ```

- [ ] **Step 1: Write failing server/CLI tests (`tests/unit/test_server.py`)**

Use an autouse fixture that clears all 9 config env vars with `monkeypatch.delenv(..., raising=False)`, then build `Settings` explicitly. Tests (use `pytest.mark.asyncio` only if needed; `asyncio_mode = "auto"` is configured):
- `test_create_server_registers_tools_by_mode`: build `Settings(_env_file=None, odoo_url="http://localhost:8069", odoo_api_key=SecretStr("test-key"), odoo_mcp_read_only=True)`; `server = create_server(settings)`; assert `"search"` in `server.instructions` and `"read-only"` in `server.instructions.lower()`; `async with Client(server) as client:` list tools; assert 9 read tools and no write tools. Repeat with `odoo_mcp_read_only=False`; assert 14 tools including all 5 write tools and `server.instructions` says write tools are enabled.
- `test_create_server_uses_injected_client_for_tool_calls`: create `FakeOdooClient` handling `product.product/fields_get`, `search_count` (return 1), and `search_read` (return one Paper product row); call `search_products` through `Client(create_server(settings, client=fake))`; assert `is_error is False`, `structured_content["total"] == 1`, and fake calls use `InventoryService` models; assert fake client is not closed (if fake has `aclose = AsyncMock()`, assert not called).
- `test_create_server_constructs_and_closes_owned_json2_client`: monkeypatch `odoo_mcp.server.Json2Client` with a fake class storing constructor args and an `AsyncMock` `aclose`; create server without `client`, then `async with Client(mcp): pass`; assert constructor called with base URL (`.rstrip("/") == "http://localhost:8069"`), `SecretStr` API key, database `"prod"` when configured, timeout; `aclose` awaited once after lifespan exits.
- `test_main_configuration_error_exits_nonzero_on_stderr`: `monkeypatch.chdir(tmp_path)`, delete all config env vars (`ODOO_URL`, `ODOO_API_KEY`, `ODOO_DATABASE`, `ODOO_MCP_READ_ONLY`, `ODOO_MCP_TRANSPORT`, `ODOO_MCP_HOST`, `ODOO_MCP_PORT`, `ODOO_TIMEOUT`, `ODOO_MCP_LOG_LEVEL`), `with pytest.raises(SystemExit) as info: main()`; assert `info.value.code == 2`; `captured = capsys.readouterr()`; assert `captured.out == ""`; assert `"odoo_url"` and `"odoo_api_key"` in `captured.err`; assert no secret placeholder appears.
- `test_main_configures_stderr_logging_and_dispatches_transport`: monkeypatch `odoo_mcp.__main__.Settings` to return a `SimpleNamespace` for stdio (all fields plus read_only=False), monkeypatch `odoo_mcp.__main__.create_server` to return a fake server with `run = Mock()`, and monkeypatch `odoo_mcp.__main__.logging.basicConfig` with a `Mock`; call `main()`; assert `basicConfig` called with `stream=sys.stderr`, expected level, and a format string; assert `fake_server.run` called once with `transport="stdio"` and no host/port kwargs. Repeat with `odoo_mcp_transport="streamable-http"`, host `"127.0.0.1"`, port `9123`; assert `run` called with `transport="streamable-http", host="127.0.0.1", port=9123`.

- [ ] **Step 2: Run tests to verify failure**

Run: `uv run pytest tests/unit/test_server.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'odoo_mcp.server'`.

- [ ] **Step 3: Implement `server.py`, `__main__.py` and script entry**

Implement exactly as in Interfaces. `server.py` must not call `Settings()` itself or log the settings/API key. Import `ValidationError` from `pydantic` in `__main__.py`. Ensure logging setup is only in `__main__.py` (library/tests do not reconfigure logging on import). `runtime.py` stays MCP-free.

- [ ] **Step 4: Run tests + lint/type**

Run: `uv run pytest tests/unit/test_server.py -v`; `uv run ruff check src tests`; `uv run ruff format --check .`; `uv run mypy src`; `uv run python -m odoo_mcp` with no env and assert non-zero exit / stderr-only error (manual smoke, not a committed test).
Expected: PASS; CLI prints configuration error to stderr and exits non-zero without connecting to Odoo.

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml uv.lock src/odoo_mcp/server.py src/odoo_mcp/__main__.py tests/unit/test_server.py
git commit -m "feat: add MCP server factory, lifespan and CLI entrypoint"
```

---

### Task 11: Opt-in integration tests and complete English README

**Files:**
- Create: `tests/integration/conftest.py`, `tests/integration/test_inventory_integration.py`
- Update: `README.md`
- Do not commit any `ODOO_TEST_*` values or API keys.

**Interfaces:**
- Integration tests are opt-in and skip with a clear reason unless all of `ODOO_TEST_URL`, `ODOO_TEST_API_KEY`, `ODOO_TEST_DATABASE` are set.
- `tests/integration/conftest.py`:
  - `REQUIRED_ENV = ("ODOO_TEST_URL", "ODOO_TEST_API_KEY", "ODOO_TEST_DATABASE")`.
  - `@pytest.fixture(scope="session") def live_settings() -> Settings`: skip if any env missing (message names missing variables); return `Settings(_env_file=None, odoo_url=os.environ["ODOO_TEST_URL"], odoo_api_key=SecretStr(os.environ["ODOO_TEST_API_KEY"]), odoo_database=os.environ["ODOO_TEST_DATABASE"], odoo_mcp_read_only=False)`.
  - `@pytest_asyncio.fixture async def live_client(live_settings)`: `server = create_server(live_settings)`; `async with Client(server) as client: yield client` (use `pytest_asyncio.fixture`; auto mode is configured).
- Test helpers in `test_inventory_integration.py`:
  ```python
  RUN = uuid.uuid4().hex[:8]

  def ok(result) -> Any:
      assert not result.is_error, "".join(c.text for c in result.content if c.type == "text")
      payload = result.structured_content
      assert payload is not None
      return payload["result"] if set(payload) == {"result"} else payload

  def err(result) -> str:
      assert result.is_error
      return "\n".join(c.text for c in result.content if c.type == "text")
  ```
  All generated names/SKUs/lot/serial/origin strings include `RUN` so tests can rerun against the dev DB. Tests mutate the dev DB; do not run them against production; top-of-file docstring must say so.

- [ ] **Step 1: Write integration tests (marked `@pytest.mark.integration`, each taking `live_client`)**

Exact flows and assertions:
1. `test_read_smoke_against_seeded_data`:
   - `list_warehouses`: payload is a list containing warehouse codes `WH` and `DN`; `WH` has a non-None `stock_location`.
   - `search_products` with `query="Latitude"`, `tracking="serial"`, `extra_fields=["x_warranty_months"]`: payload has total >= 1 and an item whose `extra["x_warranty_months"] == 24`; `get_product` for that id with `extra_fields=["x_warranty_months"]` returns name containing `Latitude` and same extra value.
   - `search_lots` with `query="LOT-INK"`, `extra_fields=["expiration_date"]`: items include a lot with name `LOT-INK-2601`, non-null `product`, and non-empty `expiration_date`; `describe_model("product.product", query="warranty")` returns a field named `x_warranty_months` with type `integer`.
   - `get_stock_levels(limit=100)` returns non-empty items with product/location refs and numeric quantities; `search_locations(warehouse_id=WH_id, usage="internal", limit=100)` includes shelf names `Kệ A1` and `Kệ A2`.
   - `search_transfers(query="SO-2026-0051", state="assigned")` returns exactly the assigned transfer; `get_transfer` on it returns `moves` non-empty and `move_lines` with RecordRef product/location data; `search_transfers(query="PO-2026-0018", state="draft")` finds the draft receipt.
   - Error checks: `search_products(query="Paper", extra_fields=["nope"])` → error contains `Unknown field 'nope'`; `describe_model("res.partner")` → error mentions model not allowed; `get_transfer(999999999)` → error (not found).
2. `test_untracked_product_write_flow_and_extra_values`:
   - Resolve WH warehouse and its stock location id from `list_warehouses`.
   - `create_product(name=f"Integration Paper {RUN}", sku=f"INT-PAPER-{RUN}", product_type="consu", is_storable=True, tracking="none", list_price=1.5, extra_values={"x_warranty_months": 12})`: payload id is a `product.product` id, sku matches, tracking `none`, extra `x_warranty_months == 12`; `get_product(id, extra_fields=["x_warranty_months"])` returns `extra["x_warranty_months"] == 12`.
   - `adjust_stock(product_id=id, location_id=wh_stock_id, quantity=10, reason="integration count")`: payload quantity 10, available 10; `get_stock_levels(product_id=id, include_zero=True)` has one group at `wh_stock_id` with quantity 10.
   - `update_product(product_id=id, sku=f"INT-PAPER-{RUN}-B", list_price=2.0, extra_values={"x_warranty_months": 24})`: `get_product` shows updated sku, list_price, and extra 24.
   - `create_transfer(transfer_type="outgoing", warehouse_id=wh_id, lines=[{"product_id": id, "quantity": 2}], origin=f"INT-{RUN}")` → state `assigned`; `validate_transfer` → state `done`; `get_stock_levels(product_id=id, include_zero=True)` sum of group quantities is 8.
   - Validation errors: `create_product(name=f"Bad {RUN}", extra_values={"type": "service"})` → error; `extra_values={"nope": 1}` → error contains unknown; `create_product(name=f"Bad2 {RUN}", product_type="service", tracking="lot")` → error.
3. `test_lot_lifecycle_internal_outgoing_and_adjust_stock`:
   - Resolve WH id/stock location and shelf ids for `Kệ A1` and `Kệ A2` via `search_locations(warehouse_id=WH_id, usage="internal", query=..., limit=100)`.
   - `create_product(name=f"Integration Ink {RUN}", sku=f"INT-INK-{RUN}", product_type="consu", is_storable=True, tracking="lot")` → id.
   - `lot_name = f"INT-LOT-{RUN}"`; `create_transfer(transfer_type="incoming", warehouse_id=WH_id, lines=[{"product_id": id, "quantity": 7, "lot_name": lot_name}], origin=f"IN-{RUN}")` → state `assigned`; `validate_transfer` → `done`.
   - `search_lots(product_id=id, query=lot_name)` returns exactly the lot with name `lot_name`, `product.id == id`, and `product_qty == 7`; capture `lot_id`.
   - Internal transfer to shelf A1: `create_transfer(transfer_type="internal", warehouse_id=WH_id, source_location_id=WH_stock_id, destination_location_id=shelf_a1_id, lines=[{"product_id": id, "quantity": 7, "lot_id": lot_id}], origin=f"INT-{RUN}")`; validate → `done`; `get_stock_levels(product_id=id, lot_id=lot_id)` returns one group with location id `shelf_a1_id` and quantity 7.
   - Outgoing from parent stock location must allocate the child shelf: `create_transfer(transfer_type="outgoing", warehouse_id=WH_id, lines=[{"product_id": id, "quantity": 3, "lot_id": lot_id}], origin=f"OUT-{RUN}")`; assert state `assigned` and `get_transfer` `move_lines` include a line with `lot.id == lot_id`, `location.id == shelf_a1_id`, quantity 3; `validate_transfer` → `done`; `get_stock_levels(product_id=id, lot_id=lot_id)` shows shelf A1 quantity 4.
   - `adjust_stock(product_id=id, location_id=shelf_a1_id, quantity=2, lot_id=lot_id, reason=f"lot count {RUN}")` → payload quantity 2, lot id matches; `search_lots(product_id=id, query=lot_name)[0]["product_qty"] == 2`.
4. `test_serial_lifecycle_and_quantity_guards`:
   - Resolve WH id/stock location. `create_product(name=f"Integration Router {RUN}", sku=f"INT-SN-{RUN}", product_type="consu", is_storable=True, tracking="serial")`.
   - `serial = f"INT-SN-{RUN}-1"`; incoming transfer with line `{"product_id": id, "quantity": 1, "lot_name": serial}` → `assigned`; validate → `done`; `search_lots(product_id=id, query=serial)` returns one lot with `product_qty == 1`; capture `lot_id`.
   - `adjust_stock(product_id=id, location_id=wh_stock_id, quantity=2, lot_id=lot_id)` → error (serial quantity must be 0 or 1); `create_transfer(transfer_type="incoming", warehouse_id=WH_id, lines=[{"product_id": id, "quantity": 2, "lot_name": f"{serial}-BAD"}])` → error (serial line quantity must be 1).
   - `adjust_stock(product_id=id, location_id=wh_stock_id, quantity=0, lot_id=lot_id)` succeeds and `get_stock_levels(product_id=id, lot_id=lot_id)` has no positive group; `adjust_stock(..., quantity=1, lot_id=lot_id)` succeeds and shows quantity 1.
   - Outgoing transfer with line `{"product_id": id, "quantity": 1, "lot_id": lot_id}` → `assigned`; validate → `done`; `get_stock_levels(product_id=id, lot_id=lot_id)` sum of internal quantities is 0.
5. `test_validate_transfer_rejections`:
   - Find draft transfer with `search_transfers(query="PO-2026-0018", state="draft")`; `validate_transfer(id)` is error mentioning `draft` and `assigned`.
   - Find a done transfer with `search_transfers(state="done", limit=1)`; `validate_transfer(id)` is error mentioning `done`.
   - Create a unique untracked product with no stock; `create_transfer(transfer_type="outgoing", warehouse_id=WH_id, lines=[{"product_id": id, "quantity": 50}], origin=f"SHORT-{RUN}")` should return a transfer in a non-`assigned` state (or `assigned` only if Odoo could reserve, which it cannot with no stock); call `validate_transfer` and assert `is_error is True` with non-empty text (state/shortage rejection; never a raw wizard dict).
   - Use `try/finally`-free unique names; test does not delete records.

- [ ] **Step 2: Complete `README.md` in English**

Replace the Task 1 skeleton with complete documentation. Required sections/content:
- Project overview: Python MCP server for Odoo 19+ Inventory using the JSON-2 API and official MCP Python SDK v2; read tools available by default, write tools opt-in.
- Requirements: Python 3.12+, `uv`, Odoo 19+ with `stock` (and optional `product_expiry` for `expiration_date` discovery), an Odoo API key.
- Quickstart: `uv sync`; `Copy-Item .env.example .env`; fill `ODOO_URL`, `ODOO_API_KEY`, optional `ODOO_DATABASE`; run `uv run odoo-mcp` (stdio) or `uv run python -m odoo_mcp`; show a generic MCP client JSON snippet with `command`/`env` (no real secrets). Include `streamable-http` example (`ODOO_MCP_TRANSPORT=streamable-http`, host/port; endpoint note as provided by SDK).
- Configuration table with all 9 variables, defaults and meanings; emphasize `ODOO_MCP_READ_ONLY=true` default hides write tools from `tools/list`; sensitive values stay in `.env` (ignored).
- Tool catalog tables matching spec 5.8: 9 read tools, 5 write tools; state `product_id` = `product.product` variant id; `create_product` returns variant id; `update_product` template-level `name`/`list_price`/`description` + variant `sku`; pagination default 20/max 100; `Page[T]` fields.
- Lot/serial behavior: `search_lots`, `lot_id`/`lot_name` exclusivity, lot vs serial quantity rules, duplicate `(product, lot)` rejection, incoming new lot creation on validate, outgoing/internal allocation against child locations, `validate_transfer` only `assigned` and no wizard/backorder handling.
- Customization: `describe_model` allowlisted Inventory models, `extra_fields` read extra fields into `extra` with normalized many2one, `extra_values` allowed scalar write fields and rejected readonly/non-stored/managed/relational types; example `x_warranty_months` and `expiration_date`.
- Safety/limits: read-only default, annotations, audit log (`odoo_mcp.audit`) to stderr, no API key logging, `adjust_stock.reason` audit-only, `adjust_stock` multi-call non-atomic, no delete tools/arbitrary ORM/wizards, Odoo user permissions are authoritative, no retries.
- Development: link/reference `dev/odoo19/README.md` for local Odoo 19 + PostgreSQL (Postgres no host port; `.env` not committed); unit tests `uv run pytest`, quality `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`; integration tests opt-in with `ODOO_TEST_URL`, `ODOO_TEST_API_KEY`, `ODOO_TEST_DATABASE` and `uv run pytest -m integration` against seeded dev stack (mutates data).
- Ensure all docs/comments are English, no legacy experiment jargon anywhere, and no secrets in examples.

- [ ] **Step 3: Run unit/lint/type gates**

Run:
```bash
uv run pytest -v
uv run ruff check .
uv run ruff format --check .
uv run mypy src
```
Expected: all unit tests pass; integration tests are skipped with a clear missing-env reason; ruff and mypy clean.

- [ ] **Step 4: Run integration tests only if a seeded dev stack is available**

If the developer has filled `dev/odoo19/.env`, bootstrapped + seeded the stack, and set `ODOO_TEST_URL`, `ODOO_TEST_API_KEY`, `ODOO_TEST_DATABASE` (do not commit them), run:
```bash
uv run pytest -m integration -v
```
Expected: all 5 integration tests pass. If the dev stack is not available yet, report this step as not run and do not mark integration verified. Never run integration tests against production; they create products, lots, stock adjustments, and transfers.

- [ ] **Step 5: Commit**

```bash
git add tests/integration README.md
git commit -m "test: add opt-in Odoo 19 integration tests and complete README"
```

---

## Plan Self-Review

- **Spec coverage:** Config/secret handling (Task 1), JSON-2 transport/error stripping/audit (Task 2), read service + extra_fields/describe_model (Tasks 3–4), product writes + extra_values (Task 5), adjust_stock with lots/serials (Task 6), create_transfer with allocation/lot/serial rules (Task 7), validate_transfer (Task 8), all 14 tools + read-only gating/annotations/audit (Task 9), server lifespan/CLI/http (Task 10), integration flows + docs (Task 11).
- **Type/interface consistency:** `product_id` is always a `product.product` id; `InventoryService` methods match tool kwargs; `AppState` wraps the service in lifespan and tools read it via `Context[AppState]`; `OdooClient` Protocol is the only client dependency of `InventoryService`; `core/`, `runtime.py`, `models.py`, `service.py` do not import `mcp`.
- **Tool registration/lifespan wiring:** Because the shared `Json2Client` and `InventoryService` exist only inside the server lifespan, `register_tools` takes `(mcp, *, read_only=True)` and every tool resolves the service from `ctx.request_context.lifespan_context.service`. This refines the spec's shorthand `register_tools(mcp, service, read_only)`: the service cannot be captured at registration time without constructing the HTTP client outside the lifespan, and this wiring keeps exactly one client per server lifetime and closes it on shutdown.
- **Safety invariants:** write tools are not even decorated/registered when `read_only=True`; every write tool logs success/failure via `audit_write`; `reason` never reaches Odoo; Odoo `debug` is never surfaced or logged unredacted; API keys are `SecretStr` and CLI config errors print only field loc/msg; no delete/arbitrary ORM/wizard tools.
- **Known deliberate compromises:** `adjust_stock` and `create_transfer` are multi-call/non-atomic over JSON-2 (documented in docstrings/README); integration tests leave records in the dev database by design and are opt-in.



