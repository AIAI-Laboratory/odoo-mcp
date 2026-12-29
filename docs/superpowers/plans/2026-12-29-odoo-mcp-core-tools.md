# Core Tools + Policy Middleware Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the 14 Inventory-specific MCP tools with 11 generic Odoo core tools guarded by a local policy middleware and fixed denylist.

**Architecture:** `core/policy.py` holds canonical validation, the fixed model/method denylist and a `MethodMiddleware` hook that vets every `tools/call`. `core/service.py` (`OdooService`) wraps `OdooClient.call` with policy re-checks, input bounds and result normalization. `core/tools.py` registers 7 read tools always and 4 write/operation tools only when `ODOO_MCP_READ_ONLY=false`, with metadata-only audit for writes. `server.py` wires the middleware and core tools; `domains/inventory/` and its tests are removed.

**Tech Stack:** Python 3.12+, `uv`, MCP Python SDK v2 (`mcp>=2,<3`), Pydantic v2, httpx, pytest/pytest-asyncio, ruff, mypy strict.

**Spec:** `docs/superpowers/specs/2026-12-29-odoo-mcp-generic-tools-design.md`

## Global Constraints

- Python 3.12+, `mcp>=2,<3`, Odoo 19+ JSON-2 API only; no new runtime dependencies.
- Read-only default: `ODOO_MCP_READ_ONLY=true`; write/operation tools are **not registered** unless false.
- No allowlist env vars and no new env vars; denylist is fixed in code.
- Denied model prefixes `ir.`, `base.`, `base_import.`; denied exact models `res.users`, `res.users.apikeys`, `res.users.log`, `res.groups`, `res.groups.privilege`, `res.config.settings`.
- Reserved `execute_action` methods: `search_read`, `search`, `search_count`, `read`, `create`, `write`, `unlink`, `fields_get`, `formatted_read_group`, `name_search`; private methods starting with `_` are also denied.
- Canonical parsing: model `^[a-z0-9_]+(\.[a-z0-9_]+)*$`; method `^[A-Za-z][A-Za-z0-9_]*$`; reject non-canonical input (no strip/lowercase).
- Page limit default 20, max 100; offset `>= 0`; batch (`ids`, `vals_list`) 1..100 where required.
- Read tools return raw decoded JSON-2 values except `name_search_records` -> `list[RecordRef]`; `create_records` -> `list[int]`; `list_models` -> `Page[ModelInfo]`; `search_records` -> `Page[dict[str, Any]]`.
- Logs stderr only; never log API keys or write payload values; audit only metadata (`model`, `ids`, `count`, field names, `method`).
- All code comments, docstrings, tool descriptions and README in English; design spec stays Vietnamese.
- Code style: PEP 8, ruff (`E,F,W,I,UP,B,D`, google docstrings, line length 88), mypy strict, pytest.
- `src/odoo_mcp/core/tools.py` omits `ctx:` lines from tool docstrings with a single narrow `per-file-ignores` D417 entry.

## Review Focus

1. Non-string or malformed `model`/`method` values (int, null, uppercase, whitespace, `/`, `..`) must produce a tool error, never crash middleware or reach Odoo; pinned in Tasks 1 and 2.
2. A write tool invoked while the server is read-only must be denied by middleware before its handler runs (defense in depth); pinned in Task 2.
3. `execute_action` must refuse reserved CRUD/name_search methods, private `_` methods, and a `params` dict containing `"ids"`; pinned in Tasks 1, 4 and 6.
4. Odoo responses with unexpected shapes (`create` non-int/list, malformed `name_search` pairs) must fail closed with `OdooServerError`, not fabricate ids; pinned in Tasks 3 and 4.
5. `list_models` must exclude denied models from both `items` and `total` for any query/pagination; pinned in Task 3.

---

### Task 1: Policy primitives and `PolicyError`

**Files:**
- Modify: `src/odoo_mcp/core/errors.py`
- Create: `src/odoo_mcp/core/policy.py`
- Test: `tests/unit/test_policy.py`

**Interfaces:**
- Consumes: nothing new.
- Produces:
  - `PolicyError(Exception)` in `odoo_mcp.core.errors`.
  - `DENIED_MODEL_PREFIXES: tuple[str, ...]`, `DENIED_MODELS: frozenset[str]`, `RESERVED_ACTION_METHODS: frozenset[str]`, `CORE_WRITE_TOOL_NAMES: frozenset[str]`.
  - `is_model_denied(model: str) -> bool`.
  - `check_model(model: Any) -> str` — returns the original validated string or raises `PolicyError`.
  - `check_action_method(method: Any) -> str` — returns the original validated string or raises `PolicyError`.
  - `check_tool_call(tool: str, arguments: Mapping[str, Any] | None, *, read_only: bool, write_tools: AbstractSet[str]) -> None`.
  - Exact denial messages: `"Tool '<tool>' is not available in read-only mode"`, `"Model '<value>' is not allowed"`, `"Method '<value>' is not allowed in execute_action"`, with non-string values rendered via `type(value).__name__` (e.g. `"Model int is not allowed"`).

- [ ] **Step 1: Write failing tests in `tests/unit/test_policy.py`**

```python
import pytest

from odoo_mcp.core.errors import PolicyError
from odoo_mcp.core.policy import (
    CORE_WRITE_TOOL_NAMES,
    check_action_method,
    check_model,
    check_tool_call,
    is_model_denied,
)


@pytest.mark.parametrize(
    "model",
    ["ir.model", "ir.rule", "base.document.layout", "base_import.import",
     "res.users", "res.users.apikeys", "res.users.log", "res.groups",
     "res.groups.privilege", "res.config.settings"],
)
def test_denied_models(model):
    assert is_model_denied(model) is True
    with pytest.raises(PolicyError, match="is not allowed"):
        check_model(model)


@pytest.mark.parametrize("model", ["stock.picking", "res.partner", "product.product", "x_custom.model"])
def test_allowed_models(model):
    assert is_model_denied(model) is False
    assert check_model(model) == model


@pytest.mark.parametrize(
    "bad",
    ["", "Stock.Picking", "stock.picking ", " stock.picking", "stock..picking",
     "stock/picking", "stock.picking/../ir.model", "stock.picking\n", 123, None],
)
def test_non_canonical_model_rejected(bad):
    with pytest.raises(PolicyError):
        check_model(bad)


@pytest.mark.parametrize(
    "method",
    ["search_read", "search", "search_count", "read", "create", "write",
     "unlink", "fields_get", "formatted_read_group", "name_search"],
)
def test_reserved_action_methods_rejected(method):
    with pytest.raises(PolicyError, match="is not allowed in execute_action"):
        check_action_method(method)


@pytest.mark.parametrize("method", ["_private", "__dunder", "1bad", "bad-method", "", None, 3])
def test_invalid_action_methods_rejected(method):
    with pytest.raises(PolicyError, match="is not allowed in execute_action"):
        check_action_method(method)


@pytest.mark.parametrize("method", ["action_confirm", "button_validate", "default_get"])
def test_valid_action_methods_allowed(method):
    assert check_action_method(method) == method


def test_check_tool_call_read_only_denies_write_tools():
    with pytest.raises(PolicyError, match="read-only"):
        check_tool_call(
            "create_records",
            {"model": "product.product"},
            read_only=True,
            write_tools=CORE_WRITE_TOOL_NAMES,
        )


def test_check_tool_call_blocks_denied_model_and_bad_types():
    with pytest.raises(PolicyError, match="is not allowed"):
        check_tool_call(
            "search_records",
            {"model": "ir.model"},
            read_only=False,
            write_tools=CORE_WRITE_TOOL_NAMES,
        )
    with pytest.raises(PolicyError, match="Model int is not allowed"):
        check_tool_call(
            "search_records", {"model": 123}, read_only=False,
            write_tools=CORE_WRITE_TOOL_NAMES,
        )


def test_check_tool_call_blocks_execute_action_methods():
    with pytest.raises(PolicyError, match="execute_action"):
        check_tool_call(
            "execute_action",
            {"model": "product.product", "method": "write"},
            read_only=False,
            write_tools=CORE_WRITE_TOOL_NAMES,
        )
    with pytest.raises(PolicyError, match="execute_action"):
        check_tool_call(
            "execute_action",
            {"model": "product.product", "method": 7},
            read_only=False,
            write_tools=CORE_WRITE_TOOL_NAMES,
        )


def test_check_tool_call_allows_reads_on_domain_mode_and_valid_action():
    check_tool_call("search_records", {"model": "stock.picking"}, read_only=True,
                    write_tools=CORE_WRITE_TOOL_NAMES)
    check_tool_call("list_models", {}, read_only=True,
                    write_tools=CORE_WRITE_TOOL_NAMES)
    check_tool_call("execute_action",
                    {"model": "stock.picking", "method": "action_confirm"},
                    read_only=False, write_tools=CORE_WRITE_TOOL_NAMES)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/unit/test_policy.py -q`
Expected: collection/import errors for missing `PolicyError`/`policy` module.

- [ ] **Step 3: Add `PolicyError` and implement `core/policy.py` primitives**

Add to `core/errors.py`:

```python
class PolicyError(Exception):
    """Request rejected by the local security policy."""
```

Create `core/policy.py` with the constants above, two regexes, `is_model_denied` (exact set or prefix), `check_model`/`check_action_method` (raise `PolicyError` with the exact messages), and:

```python
def check_tool_call(
    tool: str,
    arguments: Mapping[str, Any] | None,
    *,
    read_only: bool,
    write_tools: AbstractSet[str],
) -> None:
    if read_only and tool in write_tools:
        raise PolicyError(f"Tool '{tool}' is not available in read-only mode")
    args = arguments or {}
    if "model" in args:
        check_model(args["model"])
    if tool == "execute_action":
        method = args.get("method")
        check_action_method(method)
```

`check_model` and `check_action_method` must reject non-`str` values before regex matching and render `type(value).__name__` in the message. `CORE_WRITE_TOOL_NAMES = frozenset({"create_records", "update_records", "delete_records", "execute_action"})`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/unit/test_policy.py -q`
Expected: all tests pass.

- [ ] **Step 5: Commit**

```bash
git add src/odoo_mcp/core/errors.py src/odoo_mcp/core/policy.py tests/unit/test_policy.py
git commit -m "feat: add core policy primitives and denylist"
```

---

### Task 2: `ToolPolicyMiddleware`

**Files:**
- Modify: `src/odoo_mcp/core/policy.py`
- Test: `tests/unit/test_policy_middleware.py`

**Interfaces:**
- Consumes: Task 1 functions/constants, `audit_write` from `core/safety.py`.
- Produces: `ToolPolicyMiddleware(read_only: bool, write_tools: AbstractSet[str])` subclassing `mcp.server.MethodMiddleware`, overriding `on_call_tool(ctx: ServerRequestContext[Any], params: CallToolRequestParams, call_next: MethodHandler[CallToolRequestParams, Result]) -> Result`.

Behavior:
- Call `check_tool_call(params.name, params.arguments, read_only=self._read_only, write_tools=self._write_tools)`.
- On `PolicyError as exc`: log warning `policy denied tool %s: %s` (tool name + error only, no arguments); if `params.name in self._write_tools`, call `audit_write(params.name, target, success=False, error=f"policy denied: {exc}")` where `target = arguments.get("model") if isinstance(arguments.get("model"), str) else "unknown"`; return `CallToolResult(content=[TextContent(type="text", text=str(exc))], is_error=True)` without calling `call_next`.
- Otherwise `return await call_next(ctx, params)`.

- [ ] **Step 1: Write failing tests in `tests/unit/test_policy_middleware.py`**

Build a test server with `MCPServer("policy-test", middleware=[ToolPolicyMiddleware(read_only=True, write_tools=frozenset({"create_records"}))])`; register dummy tools `search_records(model: str)` and `create_records(model: str)` and `execute_action(model: str, method: str)` (plain functions with `@server.tool()`, handlers append to a `called` list). Call via `async with Client(server) as client: result = await client.call_tool(...)`.

```python
import logging
from typing import Any

from mcp import Client
from mcp.server import MCPServer

from odoo_mcp.core.policy import ToolPolicyMiddleware


def make_policy_server(called, *, read_only=True):
    server = MCPServer(
        "policy-test",
        middleware=[
            ToolPolicyMiddleware(
                read_only=read_only, write_tools=frozenset({"create_records"})
            )
        ],
    )

    @server.tool()
    async def search_records(model: str) -> str:
        called.append(("search_records", model))
        return "ok"

    @server.tool()
    async def create_records(model: str) -> str:
        called.append(("create_records", model))
        return "created"

    @server.tool()
    async def execute_action(model: str, method: str) -> str:
        called.append(("execute_action", model, method))
        return "done"

    return server


def text(result: Any) -> str:
    return "".join(c.text for c in result.content if c.type == "text")


async def test_read_only_denies_write_before_handler(caplog):
    called = []
    server = make_policy_server(called, read_only=True)
    caplog.set_level(logging.INFO, logger="odoo_mcp.audit")
    async with Client(server) as client:
        result = await client.call_tool("create_records", {"model": "product.product"})
    assert result.is_error is True
    assert "read-only" in text(result)
    assert called == []
    assert any('"tool": "create_records"' in r.getMessage() and '"success": false' in r.getMessage()
               for r in caplog.records)


async def test_allowed_read_passes_through():
    called = []
    server = make_policy_server(called)
    async with Client(server) as client:
        result = await client.call_tool("search_records", {"model": "stock.picking"})
    assert result.is_error is False
    assert called == [("search_records", "stock.picking")]


async def test_denied_model_and_non_string_model_return_tool_error():
    called = []
    server = make_policy_server(called)
    async with Client(server) as client:
        denied = await client.call_tool("search_records", {"model": "ir.model"})
        bad = await client.call_tool("search_records", {"model": 7})
    assert denied.is_error is True and "is not allowed" in text(denied)
    assert bad.is_error is True and "Model int is not allowed" in text(bad)
    assert called == []


async def test_execute_action_policy_checks_method():
    called = []
    server = make_policy_server(called, read_only=False)
    async with Client(server) as client:
        denied = await client.call_tool(
            "execute_action", {"model": "product.product", "method": "write"}
        )
        ok = await client.call_tool(
            "execute_action",
            {"model": "product.product", "method": "action_confirm"},
        )
    assert denied.is_error is True
    assert "execute_action" in text(denied)
    assert ok.is_error is False
    assert called == [("execute_action", "product.product", "action_confirm")]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/unit/test_policy_middleware.py -q`
Expected: `ImportError` for `ToolPolicyMiddleware`.

- [ ] **Step 3: Implement `ToolPolicyMiddleware` in `core/policy.py`**

Use imports:

```python
from mcp.server import MethodHandler, MethodMiddleware
from mcp.server.context import ServerRequestContext
from mcp.types import CallToolRequestParams, CallToolResult, Result, TextContent
```

Implement `__init__` storing `self._read_only`/`self._write_tools` and `on_call_tool` exactly as described in Interfaces. Note `params.arguments` is `dict[str, Any] | None`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/unit/test_policy.py tests/unit/test_policy_middleware.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src/odoo_mcp/core/policy.py tests/unit/test_policy_middleware.py
git commit -m "feat: add MCP policy middleware for tool calls"
```

---

### Task 3: Read service operations and schemas

**Files:**
- Modify: `src/odoo_mcp/core/schemas.py`
- Create: `src/odoo_mcp/core/service.py`
- Test: `tests/unit/test_core_service_read.py`

**Interfaces:**
- Consumes: `PolicyError`, `OperationError`, `OdooServerError`, `RecordRef`, `Page`, `OdooClient`, `check_model`, `is_model_denied`, `DENIED_MODEL_PREFIXES`, `DENIED_MODELS`.
- Produces:
  - `core/schemas.py`: `DEFAULT_PAGE_SIZE = 20`, `MAX_PAGE_SIZE = 100`, `MAX_BATCH_SIZE = 100`, `class ModelInfo(BaseModel): model: str; name: str`.
  - `class OdooService`: `__init__(self, client: OdooClient)`; methods with exact signatures:
    - `async def list_models(self, *, query: str | None = None, offset: int = 0, limit: int = DEFAULT_PAGE_SIZE) -> Page[ModelInfo]`
    - `async def get_model_schema(self, model: str, *, allfields: list[str] | None = None, attributes: list[str] | None = None) -> dict[str, Any]`
    - `async def search_records(self, model: str, *, domain: list[Any] | None = None, fields: list[str] | None = None, offset: int = 0, limit: int = DEFAULT_PAGE_SIZE, order: str | None = None) -> Page[dict[str, Any]]`
    - `async def get_records(self, model: str, ids: list[int], *, fields: list[str] | None = None, load: str | None = None) -> list[dict[str, Any]]`
    - `async def count_records(self, model: str, *, domain: list[Any] | None = None, limit: int | None = None) -> int`
    - `async def aggregate_records(self, model: str, *, domain: list[Any] | None = None, groupby: list[str] | None = None, aggregates: list[str] | None = None, having: list[Any] | None = None, offset: int = 0, limit: int = DEFAULT_PAGE_SIZE, order: str | None = None) -> list[dict[str, Any]]`
    - `async def name_search_records(self, model: str, *, name: str = "", domain: list[Any] | None = None, operator: str = "ilike", limit: int = DEFAULT_PAGE_SIZE) -> list[RecordRef]`
  - Internal helper `_allowed_model_domain(query: str | None) -> list[Any]` used by `list_models`.

Validation rules in service (raise `OperationError` with safe English messages):
- `limit` must be `1..MAX_PAGE_SIZE`; `offset >= 0` (all paged methods).
- `ids` must be a non-empty list of ints with length `<= MAX_BATCH_SIZE` (for `get_records`).
- `count_records.limit` if not `None` must be `>= 1`.
- `list_models` does not call `check_model` for its internal `ir.model` calls; domain is `[...exclusions]` where each denied prefix is `("model", "not =like", f"{prefix}%")` and exact denied models are `("model", "not in", sorted(DENIED_MODELS))`; when `query` is set prepend `"|", ("model", "ilike", query), ("name", "ilike", query)`.
- `list_models` total = `search_count` on the same domain; items = `search_read` with `fields=["model", "name"]`, `offset`, `limit`, mapped to `ModelInfo`.
- `get_model_schema` calls `check_model(model)`, then `fields_get` passing only provided `allfields`/`attributes` kwargs (omit when `None`).
- `search_records` calls `check_model`; calls `search_count(domain=domain_or_empty)` without limit, then `search_read(domain=..., fields=fields or ["display_name"], offset=offset, limit=limit, order=order)`; returns `Page(items=..., total=..., limit=limit, offset=offset)`.
- `get_records` calls `check_model`; `read(ids=ids, fields=fields or ["display_name"])`, adding `load=load` only when not `None`.
- `count_records` calls `check_model`; `search_count(domain=domain_or_empty)` adding `limit=limit` only when not `None`.
- `aggregate_records` calls `check_model`; `formatted_read_group(domain=domain_or_empty, groupby=groupby or [], aggregates=aggregates or [], having=having or [], offset=offset, limit=limit, order=order)`.
- `name_search_records` calls `check_model`; `name_search(name=name, domain=domain_or_empty, operator=operator, limit=limit)` (no `ids`); response must be a list of 2-element `[int, str]` sequences -> `RecordRef(id=..., name=...)`, otherwise raise `OdooServerError("Unexpected name_search response from Odoo")`.

- [ ] **Step 1: Write failing tests in `tests/unit/test_core_service_read.py`**

Use `FakeOdooClient` from `conftest`. Tests (minimum assertions):

```python
import pytest
from conftest import FakeOdooClient, Call

from odoo_mcp.core.errors import OdooServerError, OperationError, PolicyError
from odoo_mcp.core.schemas import ModelInfo, Page, RecordRef
from odoo_mcp.core.service import OdooService


async def test_list_models_filters_denylist_and_paginates():
    fake = FakeOdooClient(lambda c: 3 if c.method == "search_count"
                          else [{"model": "stock.picking", "name": "Transfer"}])
    service = OdooService(fake)
    page = await service.list_models(query="pick", offset=5, limit=10)
    assert page == Page(
        items=[ModelInfo(model="stock.picking", name="Transfer")],
        total=3, limit=10, offset=5,
    )
    count_call, read_call = fake.calls
    for call in (count_call, read_call):
        assert call.model == "ir.model"
        assert ("model", "not =like", "ir.%") in call.params["domain"]
        assert ("model", "not =like", "base.%") in call.params["domain"]
        assert ("model", "not =like", "base_import.%") in call.params["domain"]
        assert ("model", "not in", sorted(
            {"res.users", "res.users.apikeys", "res.users.log", "res.groups",
             "res.groups.privilege", "res.config.settings"})) in call.params["domain"]
        assert call.params["domain"][:3] == [
            "|", ("model", "ilike", "pick"), ("name", "ilike", "pick")]
    assert read_call.params["fields"] == ["model", "name"]
    assert read_call.params["offset"] == 5 and read_call.params["limit"] == 10


async def test_get_model_schema_checks_policy_and_passes_only_given_kwargs():
    fake = FakeOdooClient(lambda c: {"name": {"type": "char"}})
    service = OdooService(fake)
    result = await service.get_model_schema(
        "product.product", allfields=["name"], attributes=["type"])
    assert result == {"name": {"type": "char"}}
    call = fake.calls[0]
    assert (call.model, call.method) == ("product.product", "fields_get")
    assert call.params == {"allfields": ["name"], "attributes": ["type"]}
    await service.get_model_schema("product.product")
    assert fake.calls[-1].params == {}
    for denied in ("ir.model", "bad/model"):
        with pytest.raises(PolicyError):
            await service.get_model_schema(denied)


async def test_search_records_defaults_and_page():
    fake = FakeOdooClient(lambda c: 4 if c.method == "search_count"
                          else [{"id": 1, "display_name": "A"}])
    service = OdooService(fake)
    page = await service.search_records("product.product")
    assert page.total == 4 and page.items == [{"id": 1, "display_name": "A"}]
    count_call, read_call = fake.calls
    assert count_call.method == "search_count" and count_call.params == {"domain": []}
    assert read_call.method == "search_read"
    assert read_call.params == {
        "domain": [], "fields": ["display_name"], "offset": 0, "limit": 20, "order": None}
    await service.search_records(
        "product.product", domain=[("id", "in", [1])], fields=["id"],
        offset=2, limit=5, order="id desc")
    assert fake.calls[-1].params == {
        "domain": [("id", "in", [1])], "fields": ["id"], "offset": 2,
        "limit": 5, "order": "id desc"}


async def test_search_records_rejects_bad_bounds():
    service = OdooService(FakeOdooClient(lambda c: []))
    for kwargs in ({"limit": 0}, {"limit": 101}, {"offset": -1}):
        with pytest.raises(OperationError):
            await service.search_records("product.product", **kwargs)


async def test_get_records_read_load_and_validation():
    fake = FakeOdooClient(lambda c: [{"id": 1, "display_name": "A"}])
    service = OdooService(fake)
    assert await service.get_records("product.product", [1]) == [{"id": 1, "display_name": "A"}]
    call = fake.calls[-1]
    assert (call.method, call.ids) == ("read", [1])
    assert call.params == {"fields": ["display_name"]}
    await service.get_records("product.product", [1, 2], fields=["id"], load="_classic_write")
    assert fake.calls[-1].params == {"fields": ["id"], "load": "_classic_write"}
    with pytest.raises(OperationError):
        await service.get_records("product.product", [])
    with pytest.raises(OperationError):
        await service.get_records("product.product", list(range(1, 102)))


async def test_count_records_and_limit_omission():
    fake = FakeOdooClient(lambda c: 9)
    service = OdooService(fake)
    assert await service.count_records("product.product") == 9
    assert fake.calls[-1].params == {"domain": []}
    await service.count_records("product.product", domain=[("id", "=", 1)], limit=5)
    assert fake.calls[-1].params == {"domain": [("id", "=", 1)], "limit": 5}
    with pytest.raises(OperationError):
        await service.count_records("product.product", limit=0)


async def test_aggregate_records_maps_formatted_read_group():
    fake = FakeOdooClient(lambda c: [{"location_id": [1, "WH"], "quantity": 5.0}])
    service = OdooService(fake)
    result = await service.aggregate_records(
        "stock.quant", domain=[("quantity", ">", 0)], groupby=["location_id"],
        aggregates=["quantity:sum"], having=[("quantity:sum", ">", 0)],
        offset=1, limit=10, order="quantity:sum desc")
    assert result == [{"location_id": [1, "WH"], "quantity": 5.0}]
    call = fake.calls[0]
    assert call.method == "formatted_read_group"
    assert call.params == {
        "domain": [("quantity", ">", 0)], "groupby": ["location_id"],
        "aggregates": ["quantity:sum"], "having": [("quantity:sum", ">", 0)],
        "offset": 1, "limit": 10, "order": "quantity:sum desc"}
    await service.aggregate_records("stock.quant")
    assert fake.calls[-1].params == {
        "domain": [], "groupby": [], "aggregates": [], "having": [],
        "offset": 0, "limit": 20, "order": None}


async def test_name_search_normalizes_and_rejects_bad_shape():
    fake = FakeOdooClient(lambda c: [[1, "A"], [2, "B"]])
    service = OdooService(fake)
    assert await service.name_search_records(
        "product.product", name="A", domain=[("type", "=", "consu")], limit=5
    ) == [RecordRef(id=1, name="A"), RecordRef(id=2, name="B")]
    call = fake.calls[0]
    assert (call.model, call.method, call.ids) == ("product.product", "name_search", None)
    assert call.params == {
        "name": "A", "domain": [("type", "=", "consu")], "operator": "ilike", "limit": 5}
    for bad in ([[1], ["a", "b"], {"id": 1}, "nope", [[1, "A"], None]]):
        with pytest.raises(OdooServerError):
            await OdooService(FakeOdooClient(lambda c, b=bad: b)).name_search_records(
                "product.product")
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/unit/test_core_service_read.py -q`
Expected: import error for `odoo_mcp.core.service`/`ModelInfo`.

- [ ] **Step 3: Implement schemas and read methods in `core/service.py`**

Add constants + `ModelInfo` to `core/schemas.py`. Create `core/service.py` with `OdooService`; implement helpers `_validate_page(limit, offset)`, `_validate_ids(ids)`, `_allowed_model_domain(query)`. Raise `OperationError` for bad bounds/ids; call `check_model` for all methods except `list_models` internal `ir.model` calls. Follow the exact call shapes and defaults in Interfaces.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/unit/test_core_service_read.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src/odoo_mcp/core/schemas.py src/odoo_mcp/core/service.py tests/unit/test_core_service_read.py
git commit -m "feat: add generic Odoo read operations and schemas"
```

---

### Task 4: Write service operations

**Files:**
- Modify: `src/odoo_mcp/core/service.py`
- Test: `tests/unit/test_core_service_write.py`

**Interfaces:**
- Consumes: Task 3 `OdooService` and helpers, `check_action_method`.
- Produces (`OdooService` methods):
  - `async def create_records(self, model: str, vals_list: list[dict[str, Any]]) -> list[int]`
  - `async def update_records(self, model: str, ids: list[int], vals: dict[str, Any]) -> bool`
  - `async def delete_records(self, model: str, ids: list[int]) -> bool`
  - `async def execute_action(self, model: str, method: str, *, ids: list[int] | None = None, params: dict[str, Any] | None = None) -> Any`

Rules:
- All call `check_model`; `execute_action` also calls `check_action_method(method)`.
- `create_records`: `vals_list` length `1..MAX_BATCH_SIZE`, each item a dict -> else `OperationError`; calls `create(vals_list=vals_list)`; response normalization: `int` -> `[value]` if not bool; `list` of ints (not bool) -> list; anything else -> `OdooServerError("Unexpected create response from Odoo")`.
- `update_records`/`delete_records`: validate `ids` non-empty, `<= MAX_BATCH_SIZE`, ints; `vals` must be a dict (else `OperationError`); calls `write(ids=ids, vals=vals)` / `unlink(ids=ids)`; returns `bool(result)`.
- `execute_action`: `ids` if provided validated 1..MAX_BATCH_SIZE ints; `params` default `{}`; if `"ids"` in params raise `OperationError("params must not contain 'ids'")`; call `self._client.call(model, method, ids=ids, **params)` (when `ids is None`, pass `ids=None`; `context` key in params is handled by the client).

- [ ] **Step 1: Write failing tests in `tests/unit/test_core_service_write.py`**

```python
import pytest
from conftest import FakeOdooClient

from odoo_mcp.core.errors import OdooServerError, OperationError, PolicyError
from odoo_mcp.core.service import OdooService


async def test_create_records_normalizes_int_and_list():
    values = [{"name": "A"}, {"name": "B"}]
    fake = FakeOdooClient(lambda c: 42)
    service = OdooService(fake)
    assert await service.create_records("product.product", values) == [42]
    call = fake.calls[-1]
    assert (call.model, call.method, call.ids) == ("product.product", "create", None)
    assert call.params == {"vals_list": values}

    fake_list = FakeOdooClient(lambda c: [1, 2])
    assert await OdooService(fake_list).create_records("product.product", [{"name": "A"}]) == [1, 2]


async def test_create_records_validation_and_fail_closed_shapes():
    service = OdooService(FakeOdooClient(lambda c: 1))
    for bad in ([], [{"name": "A"}] * 101, ["not-a-dict"]):
        with pytest.raises(OperationError):
            await service.create_records("product.product", bad)  # type: ignore[arg-type]
    with pytest.raises(PolicyError):
        await service.create_records("ir.model", [{}])
    for bad in (True, None, "1", [1, "x"], [True]):
        with pytest.raises(OdooServerError):
            await OdooService(FakeOdooClient(lambda c, b=bad: b)).create_records(
                "product.product", [{"name": "A"}])


async def test_update_and_delete_records_call_write_and_unlink():
    fake = FakeOdooClient(lambda c: True)
    service = OdooService(fake)
    assert await service.update_records("product.product", [1, 2], {"name": "X"}) is True
    call = fake.calls[-1]
    assert (call.method, call.ids) == ("write", [1, 2])
    assert call.params == {"vals": {"name": "X"}}
    assert await service.delete_records("product.product", [3]) is True
    call = fake.calls[-1]
    assert (call.method, call.ids) == ("unlink", [3])
    assert call.params == {}
    for ids in ([], list(range(1, 102))):
        with pytest.raises(OperationError):
            await service.update_records("product.product", ids, {"name": "X"})
        with pytest.raises(OperationError):
            await service.delete_records("product.product", ids)
    with pytest.raises(PolicyError):
        await service.delete_records("res.users", [1])


async def test_execute_action_passes_ids_and_params_and_checks_policy():
    fake = FakeOdooClient(lambda c: {"ok": True})
    service = OdooService(fake)
    result = await service.execute_action(
        "stock.picking", "button_validate", ids=[5],
        params={"context": {"active_test": False}, "force": True})
    assert result == {"ok": True}
    call = fake.calls[-1]
    assert (call.model, call.method, call.ids) == ("stock.picking", "button_validate", [5])
    assert call.context == {"active_test": False}
    assert call.params == {"force": True}
    await service.execute_action("product.product", "default_get",
                                 params={"fields_list": ["type"]})
    assert fake.calls[-1].ids is None
    with pytest.raises(OperationError, match="'ids'"):
        await service.execute_action("product.product", "default_get",
                                     params={"ids": [1]})
    with pytest.raises(PolicyError):
        await service.execute_action("product.product", "write", ids=[1], params={"vals": {}})
    with pytest.raises(PolicyError):
        await service.execute_action("product.product", "_private")
    with pytest.raises(OperationError):
        await service.execute_action("product.product", "default_get", ids=[])
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/unit/test_core_service_write.py -q`
Expected: `AttributeError`/missing methods.

- [ ] **Step 3: Implement write methods in `core/service.py`**

Follow Interfaces/Rules exactly; reuse `_validate_ids`. Normalize `create` result with explicit `isinstance(value, bool)` rejection before int checks.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/unit/test_core_service_write.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src/odoo_mcp/core/service.py tests/unit/test_core_service_write.py
git commit -m "feat: add generic Odoo write operations"
```

---

### Task 5: Read core tools registration

**Files:**
- Create: `src/odoo_mcp/core/tools.py`
- Modify: `pyproject.toml` (add `"src/odoo_mcp/core/tools.py" = ["D417"]` alongside existing inventory entry)
- Test: `tests/unit/test_core_tools_read.py`

**Interfaces:**
- Consumes: `OdooService` (Tasks 3-4), `AppState` (currently `InventoryService`-typed until Task 7; for Task 5 tests use a custom lifespan yielding a simple namespace with `.service` stub, and type the tool ctx against `Context[Any]`? **Do not** change `runtime.py` yet. To keep code importable before Task 7, `run_tool_call` accepts `ctx: Context[Any]` and reads `ctx.request_context.lifespan_context.service`; Task 7 tightens typing to `Context[AppState]`).
- Produces:
  - `run_tool_call[T](ctx: Context[Any], call: Callable[[OdooService], Awaitable[T]], *, audit: _ToolAudit | None = None) -> T` mapping `OdooError`, `OperationError`, `PolicyError` to `ToolError(str(exc))`; unknown exceptions re-raise; when audit provided records failure/success via `audit_write`.
  - `register_core_tools(mcp: MCPServer, *, read_only: bool = True) -> None` registering 7 read tools with `_READ` annotations (same as existing inventory `_READ`): `list_models`, `get_model_schema`, `search_records`, `get_records`, `count_records`, `aggregate_records`, `name_search_records`.
  - `READ_TOOL_NAMES = frozenset({...7 names...})` and `WRITE_TOOL_NAMES = CORE_WRITE_TOOL_NAMES` exported for tests/server.
  - Tool signatures (all have hidden `ctx: Context[Any]` first, omitted from docstrings and schema):
    - `list_models(query: Annotated[str | None, Field(description=...)] = None, offset: Annotated[int, Field(ge=0)] = 0, limit: Annotated[int, Field(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE) -> Page[ModelInfo]`
    - `get_model_schema(model: str, allfields: Annotated[list[str] | None, ...] = None, attributes: Annotated[list[str] | None, ...] = None) -> dict[str, Any]`
    - `search_records(model: str, domain: list[Any] | None = None, fields: list[str] | None = None, offset: int = 0 (ge=0), limit: int = 20 (ge=1, le=100), order: str | None = None) -> Page[dict[str, Any]]`
    - `get_records(model: str, ids: Annotated[list[int], Field(min_length=1, max_length=MAX_BATCH_SIZE)], fields: list[str] | None = None, load: str | None = None) -> list[dict[str, Any]]`
    - `count_records(model: str, domain: list[Any] | None = None, limit: Annotated[int | None, Field(ge=1)] = None) -> int`
    - `aggregate_records(model: str, domain: list[Any] | None = None, groupby: list[str] | None = None, aggregates: list[str] | None = None, having: list[Any] | None = None, offset: int = 0 (ge=0), limit: int = 20 (ge=1, le=100), order: str | None = None) -> list[dict[str, Any]]`
    - `name_search_records(model: str, name: str = "", domain: list[Any] | None = None, operator: str = "ilike", limit: int = 20 (ge=1, le=100)) -> list[RecordRef]`
  - Every tool docstring has a summary and Google `Args:` excluding `ctx:` (so D417 per-file ignore is needed). Descriptions must mention `model` is an Odoo ORM model name where applicable; must not contain the text `ctx:`.

- [ ] **Step 1: Write failing tests in `tests/unit/test_core_tools_read.py`**

Use a `StubService` with `AsyncMock` methods named after every `OdooService` method and a lifespan yielding `SimpleNamespace(service=stub)`; `server = MCPServer("core-test", lifespan=lifespan)` + `register_core_tools(server, read_only=True)`. Tests:

```python
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

from conftest import FakeOdooClient
from mcp import Client
from mcp.server import MCPServer

from odoo_mcp.core.errors import OdooServerError, OperationError, PolicyError
from odoo_mcp.core.schemas import Page, RecordRef
from odoo_mcp.core.service import OdooService
from odoo_mcp.core.tools import READ_TOOL_NAMES, register_core_tools

WRITE_TOOL_NAMES = {"create_records", "update_records", "delete_records", "execute_action"}


def make_server(stub, *, read_only=True, middleware=None):
    @asynccontextmanager
    async def lifespan(_server):
        yield SimpleNamespace(service=stub)

    server = MCPServer("core-test", lifespan=lifespan, middleware=middleware)
    register_core_tools(server, read_only=read_only)
    return server


async def test_read_only_registers_exactly_seven_read_tools_without_ctx_leak():
    stub = SimpleNamespace(**{name: AsyncMock() for name in READ_TOOL_NAMES | WRITE_TOOL_NAMES})
    server = make_server(stub)
    async with Client(server) as client:
        listed = await client.list_tools()
    assert {tool.name for tool in listed.tools} == READ_TOOL_NAMES
    assert len(listed.tools) == 7
    for tool in listed.tools:
        assert tool.annotations.read_only_hint is True
        assert tool.annotations.destructive_hint is False
        assert "ctx:" not in (tool.description or "")
        assert "ctx" not in tool.input_schema.get("properties", {})


async def test_schema_bounds_for_read_tools():
    stub = SimpleNamespace(**{name: AsyncMock() for name in READ_TOOL_NAMES})
    server = make_server(stub)
    async with Client(server) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
    limit_schema = tools["search_records"].input_schema["properties"]["limit"]
    assert limit_schema["minimum"] == 1 and limit_schema["maximum"] == 100
    assert tools["search_records"].input_schema["properties"]["limit"]["default"] == 20
    ids_schema = tools["get_records"].input_schema["properties"]["ids"]
    assert ids_schema["minItems"] == 1 and ids_schema["maxItems"] == 100
    assert tools["aggregate_records"].input_schema["required"] == ["model"]
    assert tools["list_models"].input_schema["properties"]["limit"]["maximum"] == 100


async def test_read_tools_forward_arguments_and_return_results():
    stub = SimpleNamespace(**{name: AsyncMock() for name in READ_TOOL_NAMES})
    stub.list_models.return_value = Page(items=[], total=0, limit=20, offset=0)
    stub.search_records.return_value = Page(items=[{"id": 1}], total=1, limit=5, offset=0)
    stub.name_search_records.return_value = [RecordRef(id=1, name="A")]
    server = make_server(stub)
    async with Client(server) as client:
        await client.call_tool("list_models", {"query": "stock", "limit": 5})
        await client.call_tool("search_records", {"model": "product.product",
                                                  "domain": [["id", "=", 1]],
                                                  "fields": ["id"], "limit": 5})
        await client.call_tool("get_model_schema", {"model": "product.product",
                                                    "allfields": ["name"]})
        await client.call_tool("get_records", {"model": "product.product", "ids": [1]})
        await client.call_tool("count_records", {"model": "product.product"})
        await client.call_tool("aggregate_records", {"model": "stock.quant",
                                                     "groupby": ["location_id"]})
        await client.call_tool("name_search_records", {"model": "product.product",
                                                       "name": "A"})
    stub.list_models.assert_awaited_once_with(query="stock", offset=0, limit=5)
    stub.search_records.assert_awaited_once_with(
        model="product.product", domain=[["id", "=", 1]], fields=["id"],
        offset=0, limit=5, order=None)
    stub.get_model_schema.assert_awaited_once_with(
        model="product.product", allfields=["name"], attributes=None)
    stub.get_records.assert_awaited_once_with(
        model="product.product", ids=[1], fields=None, load=None)
    stub.count_records.assert_awaited_once_with(
        model="product.product", domain=None, limit=None)
    stub.aggregate_records.assert_awaited_once_with(
        model="stock.quant", domain=None, groupby=["location_id"],
        aggregates=None, having=None, offset=0, limit=20, order=None)
    stub.name_search_records.assert_awaited_once_with(
        model="product.product", name="A", domain=None, operator="ilike", limit=20)


async def test_read_tool_errors_map_to_tool_error():
    stub = SimpleNamespace(**{name: AsyncMock() for name in READ_TOOL_NAMES})
    stub.search_records.side_effect = PolicyError("Model 'ir.model' is not allowed")
    stub.count_records.side_effect = OdooServerError("boom")
    stub.list_models.side_effect = OperationError("bad")
    server = make_server(stub)
    async with Client(server) as client:
        for name, args, expected in (
            ("search_records", {"model": "ir.model"}, "is not allowed"),
            ("count_records", {"model": "product.product"}, "boom"),
            ("list_models", {}, "bad"),
        ):
            result = await client.call_tool(name, args)
            assert result.is_error is True
            assert expected in "".join(c.text for c in result.content if c.type == "text")
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/unit/test_core_tools_read.py -q`
Expected: import error for `odoo_mcp.core.tools`.

- [ ] **Step 3: Implement `core/tools.py` read tools**

Implement `_READ`, `_ToolAudit` dataclass, `run_tool_call`, `READ_TOOL_NAMES`, `WRITE_TOOL_NAMES`, and `register_core_tools` (read-only branch for now). Tools call `run_tool_call(ctx, lambda service: service.method(...))`. Add `D417` per-file ignore for `src/odoo_mcp/core/tools.py` in `pyproject.toml` (keep existing inventory ignore until Task 7).

- [ ] **Step 4: Run tests and ruff**

Run: `uv run pytest tests/unit/test_core_tools_read.py -q`; `uv run ruff check src/odoo_mcp/core/tools.py tests/unit/test_core_tools_read.py`
Expected: tests pass, ruff clean.

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml src/odoo_mcp/core/tools.py tests/unit/test_core_tools_read.py
git commit -m "feat: register generic read core tools"
```

---

### Task 6: Write core tools, annotations and audit

**Files:**
- Modify: `src/odoo_mcp/core/tools.py`
- Test: `tests/unit/test_core_tools_write.py`

**Interfaces:**
- Consumes: Task 5 helper/runner, `audit_write`, `_CREATE`/`_UPDATE`/`_DESTRUCTIVE` annotations (same flags as existing inventory file: create `idempotent_hint=False, destructive_hint=False`; update `idempotent_hint=True, destructive_hint=False`; destructive `idempotent_hint=False, destructive_hint=True`; all `read_only_hint=False, open_world_hint=False`).
- Produces: when `read_only=False`, `register_core_tools` also registers:
  - `create_records(ctx, model: str, vals_list: list[dict[str, Any]] (1..MAX_BATCH_SIZE)) -> list[int]` (`_CREATE`)
  - `update_records(ctx, model: str, ids: list[int] (1..MAX_BATCH_SIZE), vals: dict[str, Any]) -> bool` (`_UPDATE`)
  - `delete_records(ctx, model: str, ids: list[int] (1..MAX_BATCH_SIZE)) -> bool` (`_DESTRUCTIVE`)
  - `execute_action(ctx, model: str, method: str, ids: list[int] | None (1..MAX_BATCH_SIZE), params: dict[str, Any] | None = None) -> Any` (`_DESTRUCTIVE`)
- Audit wiring (via `_ToolAudit`):
  - success target: create `model:{model}`; update/delete `model:{model}:ids={",".join(map(str, ids))}`; execute_action `model:{model}:{method}`.
  - failure target: `model:{model}` if `model` is a `str` else `"unknown"`.
  - details (success and failure identical): create `{"model": model, "count": len(vals_list), "fields": sorted({key for vals in vals_list for key in vals})}`; update `{"model": model, "ids": ids, "fields": sorted(vals)}`; delete `{"model": model, "ids": ids}`; execute_action `{"model": model, "method": method, "ids": ids}`. Never include `vals`/`params` values.
- Docstrings for write tools exclude `ctx:`; descriptions mention metadata-only audit/confirm behavior not required.

- [ ] **Step 1: Write failing tests in `tests/unit/test_core_tools_write.py`**

At the top of the file import `json`, `logging`, `AsyncMock`, `SimpleNamespace`, `Client`, `MCPServer`, `PolicyError`, and `READ_TOOL_NAMES`/`WRITE_TOOL_NAMES` from `odoo_mcp.core.tools`; define `ALL_TOOL_NAMES = READ_TOOL_NAMES | WRITE_TOOL_NAMES` and mirror the `make_server` helper from Task 5 with `SimpleNamespace(**{name: AsyncMock() for name in ALL_TOOL_NAMES})`. Tests:

```python
async def test_writable_registers_all_eleven_tools_and_annotations():
    stub = SimpleNamespace(**{name: AsyncMock() for name in ALL_TOOL_NAMES})
    server = make_server(stub, read_only=False)
    async with Client(server) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
    assert set(tools) == READ_TOOL_NAMES | WRITE_TOOL_NAMES
    assert tools["create_records"].annotations.idempotent_hint is False
    assert tools["create_records"].annotations.destructive_hint is False
    assert tools["update_records"].annotations.idempotent_hint is True
    assert tools["update_records"].annotations.destructive_hint is False
    for name in ("delete_records", "execute_action"):
        assert tools[name].annotations.destructive_hint is True
        assert tools[name].annotations.idempotent_hint is False
        assert tools[name].annotations.read_only_hint is False
    for name in ("create_records", "update_records", "delete_records", "execute_action"):
        assert "ctx:" not in (tools[name].description or "")
        props = tools[name].input_schema.get("properties", {})
        assert "ctx" not in props
        if "ids" in props:
            assert props["ids"]["minItems"] == 1 and props["ids"]["maxItems"] == 100
    vals = tools["create_records"].input_schema["properties"]["vals_list"]
    assert vals["minItems"] == 1 and vals["maxItems"] == 100
    assert tools["execute_action"].input_schema["required"] == ["model", "method"]


async def test_write_tools_forward_arguments():
    stub = SimpleNamespace(**{name: AsyncMock() for name in ALL_TOOL_NAMES})
    stub.create_records.return_value = [7]
    stub.update_records.return_value = True
    stub.delete_records.return_value = True
    stub.execute_action.return_value = {"ok": True}
    server = make_server(stub, read_only=False)
    async with Client(server) as client:
        assert (await client.call_tool("create_records", {
            "model": "product.product", "vals_list": [{"name": "A"}]})).is_error is False
        await client.call_tool("update_records", {
            "model": "product.product", "ids": [7], "vals": {"name": "B"}})
        await client.call_tool("delete_records", {
            "model": "product.product", "ids": [7]})
        await client.call_tool("execute_action", {
            "model": "stock.picking", "method": "action_confirm", "ids": [1],
            "params": {"force": True}})
    stub.create_records.assert_awaited_once_with(
        model="product.product", vals_list=[{"name": "A"}])
    stub.update_records.assert_awaited_once_with(
        model="product.product", ids=[7], vals={"name": "B"})
    stub.delete_records.assert_awaited_once_with(
        model="product.product", ids=[7])
    stub.execute_action.assert_awaited_once_with(
        model="stock.picking", method="action_confirm", ids=[1],
        params={"force": True})


async def test_write_audit_logs_metadata_not_values(caplog):
    stub = SimpleNamespace(**{name: AsyncMock() for name in ALL_TOOL_NAMES})
    stub.create_records.return_value = [7]
    stub.execute_action.return_value = True
    server = make_server(stub, read_only=False)
    with caplog.at_level(logging.INFO, logger="odoo_mcp.audit"):
        async with Client(server) as client:
            await client.call_tool("create_records", {
                "model": "product.product",
                "vals_list": [{"name": "TOP-SECRET", "list_price": 1}]})
            await client.call_tool("execute_action", {
                "model": "stock.picking", "method": "action_confirm",
                "ids": [3], "params": {"note": "TOP-SECRET"}})
    records = [r.getMessage() for r in caplog.records if r.name == "odoo_mcp.audit"]
    joined = "\n".join(records)
    assert "TOP-SECRET" not in joined
    create_record = json.loads(
        next(r for r in records if '"create_records"' in r).removeprefix("audit "))
    assert create_record["target"] == "model:product.product"
    assert create_record["details"] == {
        "model": "product.product", "count": 1, "fields": ["list_price", "name"]}
    assert '"fields": ["list_price", "name"]' in joined


async def test_write_audit_records_failures_with_safe_target(caplog):
    stub = SimpleNamespace(**{name: AsyncMock() for name in ALL_TOOL_NAMES})
    stub.delete_records.side_effect = PolicyError("Model 'res.users' is not allowed")
    server = make_server(stub, read_only=False)
    with caplog.at_level(logging.INFO, logger="odoo_mcp.audit"):
        async with Client(server) as client:
            result = await client.call_tool("delete_records", {
                "model": "res.users", "ids": [1]})
    assert result.is_error is True
    record = json.loads(next(
        r.getMessage() for r in caplog.records
        if r.name == "odoo_mcp.audit" and '"delete_records"' in r.getMessage()
    ).removeprefix("audit "))
    assert record["success"] is False
    assert record["target"] == "model:res.users"
    assert record["error"] == "Model 'res.users' is not allowed"
    assert "vals" not in record["details"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/unit/test_core_tools_write.py -q`
Expected: import/collection OK but writable registration missing write tools (assertion failures).

- [ ] **Step 3: Implement write tools in `core/tools.py`**

Add `_CREATE`, `_UPDATE`, `_DESTRUCTIVE`, the four tools under `if not read_only:`, with `run_tool_call(..., audit=...)` and exact audit targets/details. Ensure `json` audit strings are produced by existing `audit_write` (`logger.info("audit %s", json.dumps(...))`).

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/unit/test_core_tools_write.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src/odoo_mcp/core/tools.py tests/unit/test_core_tools_write.py
git commit -m "feat: register audited generic write core tools"
```

---

### Task 7: Wire server middleware, remove Inventory domain

**Files:**
- Modify: `src/odoo_mcp/runtime.py`, `src/odoo_mcp/server.py`, `src/odoo_mcp/core/tools.py` (typing `Context[AppState]`), `pyproject.toml`, `tests/unit/test_server.py`
- Delete: `src/odoo_mcp/domains/inventory/` (`__init__.py`, `models.py`, `service.py`, `tools.py`), `tests/unit/test_inventory_*.py` (all 7 files)
- Test: `tests/unit/test_server.py`

**Interfaces:**
- `runtime.py`: `class AppState` with `service: OdooService` (import from `odoo_mcp.core.service`).
- `server.py`: `create_server(settings, *, client=None)` builds `OdooService(active)` in lifespan, `MCPServer(..., middleware=[ToolPolicyMiddleware(read_only=settings.odoo_mcp_read_only, write_tools=CORE_WRITE_TOOL_NAMES)])`, `register_core_tools(mcp, read_only=...)`.
- Instructions: English, mention `list_models`/`get_model_schema` discovery, `search_records`/`get_records` reads, and keep read-only / write-enabled suffix text containing `"read-only"` / `"write tools are enabled"` plus `"Write tools are not registered in read-only mode"`.
- `pyproject.toml`: remove `"src/odoo_mcp/domains/inventory/tools.py" = ["D417"]`; keep core tools ignore.

- [ ] **Step 1: Update `tests/unit/test_server.py`**

Replace `READ_TOOL_NAMES` with the 7 core names and `WRITE_TOOL_NAMES` with the 4 write names; update `test_create_server_registers_tools_by_mode` to assert 7 read-only / 11 writable. Replace `paper_handler`/`test_create_server_uses_injected_client_for_tool_calls` with a handler for `search_records` on `product.product` (`search_count` -> 1, `search_read` -> `[{"id": 1, "display_name": "Paper"}]`), call `search_records` with `{"model": "product.product"}`, assert structured `total == 1`, `items[0]["display_name"] == "Paper"`, and fake calls include `search_count` and `search_read`. Add:

```python
async def test_server_middleware_blocks_denied_execute_action():
    fake = FakeOdooClient(lambda call: (_ for _ in ()).throw(AssertionError("called")))
    settings = make_settings(odoo_mcp_read_only=False)
    server = create_server(settings, client=fake)
    async with Client(server) as client:
        denied = await client.call_tool(
            "execute_action",
            {"model": "product.product", "method": "write", "ids": [1],
             "params": {"vals": {"name": "X"}}},
        )
        denied_model = await client.call_tool(
            "search_records", {"model": "ir.model"})
    assert denied.is_error is True
    assert "execute_action" in "".join(c.text for c in denied.content if c.type == "text")
    assert denied_model.is_error is True
    assert fake.calls == []
```

Keep ownership and CLI tests unchanged.

- [ ] **Step 2: Run new server tests to verify they fail**

Run: `uv run pytest tests/unit/test_server.py -q`
Expected: failures for missing core tool names / middleware.

- [ ] **Step 3: Wire runtime/server, delete inventory code and tests, clean pyproject**

Update `runtime.py`, `server.py`, tighten `core/tools.py` `run_tool_call`/tool ctx annotations to `Context[AppState]` and import `AppState` from `odoo_mcp.runtime`. Delete the inventory domain package and inventory unit tests. Remove the inventory per-file ruff ignore. Keep `domains/__init__.py`.

- [ ] **Step 4: Run full unit suite, ruff, mypy**

Run: `uv run pytest -q`; `uv run ruff check .`; `uv run ruff format --check .`; `uv run mypy src`
Expected: all unit tests pass (integration tests skip without env), ruff/format/mypy clean.

- [ ] **Step 5: Commit**

```bash
git add -A src/odoo_mcp tests/unit pyproject.toml
git commit -m "refactor: wire core tools and policy middleware, remove inventory domain"
```

---

### Task 8: Core integration tests against seeded Odoo 19

**Files:**
- Delete: `tests/integration/test_inventory_integration.py`
- Create: `tests/integration/test_core_integration.py`

**Interfaces:**
- Consumes: existing `tests/integration/conftest.py` (`live_client` fixture, `ODOO_TEST_*` opt-in, `odoo_mcp_read_only=False`) — unchanged.
- Produces: integration tests calling only core tool names.

Tests to write (each `@pytest.mark.integration`, helper `ok`/`err` like old file, unique `RUN = uuid.uuid4().hex[:8]`):
1. `test_read_smoke_against_seeded_data`: `list_models(query="product.product")` includes model; `get_model_schema("product.product", attributes=["type","string"])` has `x_warranty_months`; `search_records("product.product", domain=[["name","ilike","Latitude"]], fields=["name","tracking","x_warranty_months"])` finds item with warranty 24; `search_records("stock.lot", domain=[["name","ilike","LOT-INK-2601"]], fields=["name","product_id","expiration_date"])` non-empty with `expiration_date`; `search_records("stock.quant", fields=["product_id","location_id","quantity"], limit=5)` returns list; `count_records("product.product") >= 1`; `get_records("product.product", [first_id], fields=["name"])`; `aggregate_records("stock.quant", groupby=["location_id"], aggregates=["quantity:sum"], limit=5)` returns non-empty list; `name_search_records("product.product", name="Latitude", limit=5)` returns id/name.
2. `test_policy_blocks_denied_models_and_reserved_actions`: `search_records` with model `ir.model` -> error contains `is not allowed`; `execute_action` model `product.product`, method `write` -> error contains `execute_action`; `get_model_schema` model `res.users` -> `is not allowed`; model `res.partner` with `count_records` succeeds (proves only exact/prefix denied).
3. `test_generic_crud_and_custom_field_lifecycle`: `create_records("product.product", [{"name": f"Core IT {RUN}", "type": "consu", "is_storable": True, "tracking": "none", "x_warranty_months": 12}])` -> positive id; `get_records(..., fields=["name","x_warranty_months"])` matches; `update_records(..., {"list_price": 2.5, "x_warranty_months": 24})` true; `search_records(..., domain=[["id","=",pid]], fields=["id","list_price","x_warranty_months"])` page total 1 and values; `execute_action("product.product", "default_get", params={"fields_list": ["type"]})` returns dict with `"type"`; `delete_records("product.product", [pid])` true; `count_records(..., domain=[["id","=",pid]]) == 0`. Clean up in `try/finally` with `delete_records` if pid created so failures do not leak records.

- [ ] **Step 1: Write failing tests and delete old integration file**

Run: `uv run pytest -m integration -q`
Expected: tests are skipped when `ODOO_TEST_*` are unset (not failures); collection succeeds.

- [ ] **Step 2: Verify against live seeded Odoo if env vars are available**

When `ODOO_TEST_URL`, `ODOO_TEST_API_KEY`, `ODOO_TEST_DATABASE` are set to the seeded dev stack, run:
`uv run pytest -m integration -v`
Expected: all integration tests pass. If env is unavailable, record that live verification was skipped and rely on Task 7 unit suite; do not commit secrets.

- [ ] **Step 3: Commit**

```bash
git add tests/integration
git commit -m "test: replace inventory integration tests with core tool tests"
```

---

### Task 9: Documentation and final gates

**Files:**
- Modify: `README.md`, `pyproject.toml` (`description = "MCP server for Odoo 19+"`)

Content requirements for `README.md`:
- Intro: general Odoo 19+ MCP server exposing generic core tools (not Inventory-specific); architecture mention `core/` + `domains/` for future domain-specific tools.
- Keep Quickstart, MCP client config, streamable HTTP, Configuration table, stderr/no-key logging, integration test instructions (`ODOO_TEST_*`, dev stack `dev/odoo19`, tests mutate dev DB).
- Replace Tool catalog with the 11 core tools table (parameters, defaults/bounds, return types, Odoo methods), notes: `model` is ORM model name; `fields=None` defaults to `["display_name"]`; `search_records(fields=["id"])` for ids; `get_model_schema.allfields` is `list[str]` filter; `execute_action` `params` is kwargs and must not contain `ids`; create returns `list[int]`; name_search returns `RecordRef`.
- Security section: read-only default hides 4 write tools; `ToolPolicyMiddleware` denies write tools in read-only mode even if invoked, blocks fixed denylist models (list exact prefixes/models), blocks reserved/private `execute_action` methods, validates canonical model/method; service re-checks policy; Odoo ACL is final layer; deny returns tool error; audit metadata only (no values); no allowlist env; adding a domain package does not require config changes.
- Remove inventory-specific sections (adjust_stock/create_transfer semantics, `describe_model` allowlist, `InventoryService` cache wording, product id notes) or rewrite them generically.
- Ensure no mention of removed tools remains (`search_products`, `get_product`, `search_lots`, `get_stock_levels`, `list_warehouses`, `search_locations`, `search_transfers`, `get_transfer`, `describe_model`, `create_product`, `update_product`, `adjust_stock`, `create_transfer`, `validate_transfer`).

- [ ] **Step 1: Rewrite README and update pyproject description**

- [ ] **Step 2: Run full gates**

Run: `uv run pytest -q`; `uv run ruff check .`; `uv run ruff format --check .`; `uv run mypy src`
Expected: all tests pass or skip (integration skip without env), ruff/format/mypy clean.

- [ ] **Step 3: Grep for stale inventory tool names and `ctx:`**

Run: `rg -n "search_products|get_product|search_lots|get_stock_levels|list_warehouses|search_locations|search_transfers|get_transfer|describe_model|create_product|update_product|adjust_stock|create_transfer|validate_transfer" src tests README.md`
Expected: no matches in `src/`, `README.md`; integration/unit tests updated (no old tool calls).
Run: `uv run python -c "from odoo_mcp.core.tools import READ_TOOL_NAMES; print(len(READ_TOOL_NAMES))"` -> `7`.

- [ ] **Step 4: Commit**

```bash
git add README.md pyproject.toml
git commit -m "docs: document generic core tools and policy middleware"
```
