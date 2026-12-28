import json
import logging
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock

from conftest import FakeOdooClient
from mcp import Client
from mcp.server import MCPServer

from odoo_mcp.core.errors import OdooAuthError, OdooServerError, OperationError
from odoo_mcp.core.schemas import Page, RecordRef
from odoo_mcp.domains.inventory.models import (
    ProductDetail,
    ProductSummary,
    StockLevel,
    TransferDetail,
    TransferLineInput,
    Warehouse,
)
from odoo_mcp.domains.inventory.service import InventoryService
from odoo_mcp.domains.inventory.tools import register_tools
from odoo_mcp.runtime import AppState

READ_TOOL_NAMES = {
    "search_products",
    "get_product",
    "search_lots",
    "get_stock_levels",
    "list_warehouses",
    "search_locations",
    "search_transfers",
    "get_transfer",
    "describe_model",
}

WRITE_TOOL_NAMES = {
    "create_product",
    "update_product",
    "adjust_stock",
    "create_transfer",
    "validate_transfer",
}


class StubService:
    """Stub inventory service with AsyncMock methods."""

    def __init__(self):
        """Create AsyncMock attributes for every service method."""
        self.search_products = AsyncMock()
        self.get_product = AsyncMock()
        self.search_lots = AsyncMock()
        self.get_stock_levels = AsyncMock()
        self.list_warehouses = AsyncMock()
        self.search_locations = AsyncMock()
        self.search_transfers = AsyncMock()
        self.get_transfer = AsyncMock()
        self.describe_model = AsyncMock()
        self.create_product = AsyncMock()
        self.update_product = AsyncMock()
        self.adjust_stock = AsyncMock()
        self.create_transfer = AsyncMock()
        self.validate_transfer = AsyncMock()


def make_server(service, *, read_only=True):
    """Create an MCP server with the stub service in its lifespan."""

    @asynccontextmanager
    async def lifespan(_server):
        yield AppState(service=service)

    mcp = MCPServer("test", lifespan=lifespan)
    register_tools(mcp, read_only=read_only)
    return mcp


def result_text(result):
    """Return the joined text content of a tool result."""
    texts = []
    for item in result.content or []:
        text = getattr(item, "text", None)
        if isinstance(text, str):
            texts.append(text)
    return "\n".join(texts)


def audit_payloads(caplog):
    """Return parsed JSON payloads from audit log records."""
    payloads = []
    for record in caplog.records:
        if record.name != "odoo_mcp.audit":
            continue
        message = record.getMessage()
        payloads.append(json.loads(message.removeprefix("audit ")))
    return payloads


async def test_read_only_mode_hides_write_tools_and_sets_annotations():
    """Write tools are hidden read-only and annotations are correct."""
    service = StubService()

    read_only_server = make_server(service, read_only=True)
    async with Client(read_only_server) as client:
        listed = await client.list_tools()
    tools = listed.tools
    assert {tool.name for tool in tools} == READ_TOOL_NAMES
    for tool in tools:
        assert tool.annotations is not None
        assert tool.annotations.read_only_hint is True
        assert tool.annotations.destructive_hint is False
        assert tool.annotations.idempotent_hint is True
        assert tool.annotations.open_world_hint is False
        assert tool.description
        assert "ctx:" not in tool.description
        assert "ctx" not in tool.input_schema.get("properties", {})

    writable_server = make_server(service, read_only=False)
    async with Client(writable_server) as client:
        listed = await client.list_tools()
    tools = listed.tools
    assert {tool.name for tool in tools} == READ_TOOL_NAMES | WRITE_TOOL_NAMES
    by_name = {tool.name: tool for tool in tools}
    for name in ("adjust_stock", "validate_transfer"):
        assert by_name[name].annotations is not None
        assert by_name[name].annotations.read_only_hint is False
        assert by_name[name].annotations.destructive_hint is True
        assert by_name[name].annotations.idempotent_hint is False
        assert by_name[name].annotations.open_world_hint is False
    for name in ("create_product", "create_transfer"):
        assert by_name[name].annotations is not None
        assert by_name[name].annotations.read_only_hint is False
        assert by_name[name].annotations.destructive_hint is False
        assert by_name[name].annotations.idempotent_hint is False
        assert by_name[name].annotations.open_world_hint is False
    assert by_name["update_product"].annotations is not None
    assert by_name["update_product"].annotations.read_only_hint is False
    assert by_name["update_product"].annotations.destructive_hint is False
    assert by_name["update_product"].annotations.idempotent_hint is True
    assert by_name["update_product"].annotations.open_world_hint is False
    for tool in tools:
        assert tool.description
        assert "ctx:" not in tool.description
        assert "ctx" not in tool.input_schema.get("properties", {})
    for stub in vars(service).values():
        stub.assert_not_awaited()


async def test_read_tool_returns_structured_content_and_forwards_arguments():
    """Read tools return structured content and forward arguments."""
    service = StubService()
    service.search_products.return_value = Page[ProductSummary](
        items=[ProductSummary(id=1, name="Paper")],
        total=25,
        limit=2,
        offset=4,
    )
    service.list_warehouses.return_value = [
        Warehouse(id=1, name="Main Warehouse", code="MAIN")
    ]
    mcp = make_server(service)

    async with Client(mcp) as client:
        result = await client.call_tool(
            "search_products",
            {
                "query": "Paper",
                "tracking": "none",
                "include_archived": False,
                "limit": 2,
                "offset": 4,
                "extra_fields": ["x_warranty_months"],
            },
        )
        warehouses_result = await client.call_tool("list_warehouses", {})

    assert result.is_error is False
    structured = result.structured_content
    assert structured["total"] == 25
    assert structured["limit"] == 2
    assert structured["offset"] == 4
    assert structured["items"][0]["id"] == 1
    assert structured["items"][0]["name"] == "Paper"
    assert structured["items"][0]["extra"] == {}
    service.search_products.assert_awaited_once_with(
        query="Paper",
        tracking="none",
        include_archived=False,
        limit=2,
        offset=4,
        extra_fields=["x_warranty_months"],
    )
    assert warehouses_result.is_error is False
    assert warehouses_result.structured_content["result"][0]["id"] == 1
    assert warehouses_result.structured_content["result"][0]["code"] == "MAIN"
    service.list_warehouses.assert_awaited_once_with()


async def test_domain_errors_become_tool_errors():
    """Domain errors become ToolError results without tracebacks."""
    service = StubService()
    service.get_product.side_effect = OperationError(
        "Unknown field 'nope' on model 'product.product'"
    )
    service.search_products.side_effect = OdooAuthError("Invalid API key")
    mcp = make_server(service)

    async with Client(mcp) as client:
        product_result = await client.call_tool("get_product", {"product_id": 1})
        search_result = await client.call_tool("search_products", {})

    assert product_result.is_error is True
    assert "Unknown field 'nope'" in result_text(product_result)
    assert search_result.is_error is True
    search_text = result_text(search_result)
    assert "Invalid API key" in search_text
    assert "Traceback" not in search_text
    assert "debug" not in search_text


async def test_tool_input_bounds_are_enforced():
    """Invalid tool inputs are rejected before reaching the service."""
    service = StubService()
    mcp = make_server(service, read_only=False)

    cases = [
        ("search_products", {"limit": 101}, "limit", service.search_products),
        ("search_products", {"offset": -1}, "offset", service.search_products),
        ("get_product", {"product_id": 0}, "product_id", service.get_product),
        ("get_stock_levels", {"lot_id": 0}, "lot_id", service.get_stock_levels),
        (
            "create_transfer",
            {"transfer_type": "incoming", "warehouse_id": 1, "lines": []},
            "lines",
            service.create_transfer,
        ),
        (
            "adjust_stock",
            {"product_id": 1, "location_id": 5, "quantity": -1},
            "quantity",
            service.adjust_stock,
        ),
    ]

    async with Client(mcp) as client:
        for tool_name, arguments, field_name, stub in cases:
            result = await client.call_tool(tool_name, arguments)
            assert result.is_error is True, tool_name
            assert field_name in result_text(result), tool_name
            stub.assert_not_awaited()


async def test_all_write_tools_forward_args_and_audit_success(caplog):
    """Write tools forward arguments and audit successful calls."""
    caplog.set_level(logging.INFO, logger="odoo_mcp.audit")
    service = StubService()
    service.create_product.return_value = ProductDetail(id=10, name="Notebook")
    service.update_product.return_value = ProductDetail(id=21, name="Renamed")
    service.adjust_stock.return_value = StockLevel(
        product=RecordRef(id=1, name="Paper"),
        location=RecordRef(id=5, name="WH/Stock"),
        quantity=7.0,
        reserved_quantity=0.0,
        available_quantity=7.0,
    )
    service.create_transfer.return_value = TransferDetail(id=55, name="WH/IN/00055")
    service.validate_transfer.return_value = TransferDetail(
        id=55, name="WH/IN/00055", state="done"
    )
    mcp = make_server(service, read_only=False)

    async with Client(mcp) as client:
        create_result = await client.call_tool(
            "create_product",
            {
                "name": "Notebook",
                "sku": "NB-1",
                "product_type": "consu",
                "is_storable": True,
                "tracking": "lot",
                "list_price": 12.5,
                "uom_id": 1,
                "extra_values": {"x_color": "blue"},
            },
        )
        update_result = await client.call_tool(
            "update_product",
            {
                "product_id": 21,
                "name": "Renamed",
                "sku": "NB-2",
                "list_price": 9.5,
                "description": "A renamed notebook",
                "extra_values": {"x_b": 2, "x_a": 1},
            },
        )
        adjust_result = await client.call_tool(
            "adjust_stock",
            {
                "product_id": 1,
                "location_id": 5,
                "quantity": 7,
                "lot_name": "LOT-1",
                "reason": "integration reason",
            },
        )
        create_transfer_result = await client.call_tool(
            "create_transfer",
            {
                "transfer_type": "incoming",
                "warehouse_id": 1,
                "lines": [
                    {"product_id": 1, "quantity": 2, "lot_id": 9},
                    {"product_id": 2, "quantity": 1, "lot_name": "LOT-2"},
                ],
                "source_location_id": 5,
                "destination_location_id": 6,
                "origin": "PO-1",
                "note": "Receive stock",
            },
        )
        validate_result = await client.call_tool(
            "validate_transfer", {"picking_id": 55}
        )

    for result in (
        create_result,
        update_result,
        adjust_result,
        create_transfer_result,
        validate_result,
    ):
        assert result.is_error is False

    service.create_product.assert_awaited_once_with(
        name="Notebook",
        sku="NB-1",
        product_type="consu",
        is_storable=True,
        tracking="lot",
        list_price=12.5,
        uom_id=1,
        extra_values={"x_color": "blue"},
    )
    service.update_product.assert_awaited_once_with(
        product_id=21,
        name="Renamed",
        sku="NB-2",
        list_price=9.5,
        description="A renamed notebook",
        extra_values={"x_b": 2, "x_a": 1},
    )
    service.adjust_stock.assert_awaited_once_with(
        product_id=1,
        location_id=5,
        quantity=7.0,
        lot_id=None,
        lot_name="LOT-1",
        reason="integration reason",
    )
    transfer_call = service.create_transfer.await_args
    assert transfer_call is not None
    transfer_kwargs = transfer_call.kwargs
    transferred_lines = transfer_kwargs["lines"]
    assert all(isinstance(line, TransferLineInput) for line in transferred_lines)
    assert transferred_lines == [
        TransferLineInput(product_id=1, quantity=2, lot_id=9),
        TransferLineInput(product_id=2, quantity=1, lot_name="LOT-2"),
    ]
    assert transfer_kwargs["transfer_type"] == "incoming"
    assert transfer_kwargs["warehouse_id"] == 1
    assert transfer_kwargs["source_location_id"] == 5
    assert transfer_kwargs["destination_location_id"] == 6
    assert transfer_kwargs["origin"] == "PO-1"
    assert transfer_kwargs["note"] == "Receive stock"
    service.validate_transfer.assert_awaited_once_with(picking_id=55)

    payloads = audit_payloads(caplog)
    assert [
        (payload["tool"], payload["target"], payload["success"]) for payload in payloads
    ] == [
        ("create_product", "product:10", True),
        ("update_product", "product:21", True),
        ("adjust_stock", "product:1 location:5", True),
        ("create_transfer", "picking:55", True),
        ("validate_transfer", "picking:55", True),
    ]
    by_tool = {payload["tool"]: payload for payload in payloads}
    assert by_tool["create_product"]["details"] == {
        "name": "Notebook",
        "sku": "NB-1",
        "tracking": "lot",
    }
    assert by_tool["update_product"]["details"] == {
        "name": "Renamed",
        "sku": "NB-2",
        "list_price": 9.5,
        "description": "A renamed notebook",
        "extra_value_fields": ["x_a", "x_b"],
    }
    assert by_tool["adjust_stock"]["details"] == {
        "quantity": 7.0,
        "lot_id": None,
        "lot_name": "LOT-1",
        "reason": "integration reason",
    }
    assert by_tool["create_transfer"]["details"] == {
        "transfer_type": "incoming",
        "warehouse_id": 1,
        "line_count": 2,
        "origin": "PO-1",
    }
    assert by_tool["validate_transfer"]["details"] == {"picking_id": 55}
    audit_messages = "\n".join(
        record.getMessage()
        for record in caplog.records
        if record.name == "odoo_mcp.audit"
    )
    assert '"reason": "integration reason"' in audit_messages


async def test_write_tool_failure_is_audited_and_mapped(caplog):
    """Write failures are audited and mapped to ToolError results."""
    caplog.set_level(logging.INFO, logger="odoo_mcp.audit")
    service = StubService()
    service.adjust_stock.side_effect = OperationError("Insufficient available quantity")
    service.create_product.side_effect = OdooServerError("Boom")
    mcp = make_server(service, read_only=False)

    async with Client(mcp) as client:
        adjust_result = await client.call_tool(
            "adjust_stock",
            {"product_id": 1, "location_id": 5, "quantity": 7},
        )
        create_result = await client.call_tool("create_product", {"name": "Notebook"})

    assert adjust_result.is_error is True
    assert "Insufficient available quantity" in result_text(adjust_result)
    assert create_result.is_error is True
    assert "Boom" in result_text(create_result)

    payloads = audit_payloads(caplog)
    assert len(payloads) == 2
    adjust_payload = payloads[0]
    assert adjust_payload["tool"] == "adjust_stock"
    assert adjust_payload["target"] == "product:1 location:5"
    assert adjust_payload["success"] is False
    assert adjust_payload["error"] == "Insufficient available quantity"
    create_payload = payloads[1]
    assert create_payload["tool"] == "create_product"
    assert create_payload["target"] == "product:new"
    assert create_payload["success"] is False
    assert create_payload["error"] == "Boom"


async def test_write_tool_unexpected_error_is_audited_by_type(caplog):
    """Unexpected write errors audit the exception type and fail."""
    caplog.set_level(logging.INFO, logger="odoo_mcp.audit")
    service = StubService()
    service.adjust_stock.side_effect = RuntimeError("internal boom")
    service.create_transfer.side_effect = OperationError("No picking type")
    mcp = make_server(service, read_only=False)

    async with Client(mcp) as client:
        adjust_result = await client.call_tool(
            "adjust_stock",
            {"product_id": 1, "location_id": 5, "quantity": 7},
        )
        transfer_result = await client.call_tool(
            "create_transfer",
            {
                "transfer_type": "incoming",
                "warehouse_id": 3,
                "lines": [{"product_id": 1, "quantity": 1}],
            },
        )

    assert adjust_result.is_error is True
    assert transfer_result.is_error is True
    assert "No picking type" in result_text(transfer_result)

    payloads = audit_payloads(caplog)
    assert len(payloads) == 2
    assert payloads[0]["tool"] == "adjust_stock"
    assert payloads[0]["target"] == "product:1 location:5"
    assert payloads[0]["success"] is False
    assert payloads[0]["error"] == "RuntimeError"
    assert payloads[1]["tool"] == "create_transfer"
    assert payloads[1]["target"] == "warehouse:3"
    assert payloads[1]["success"] is False
    assert payloads[1]["error"] == "No picking type"


async def test_adjust_stock_never_sends_reason_to_odoo(caplog):
    """The adjustment reason reaches only the audit log, not Odoo."""
    caplog.set_level(logging.INFO, logger="odoo_mcp.audit")

    def handler(call):
        if call.model == "product.product" and call.method == "read":
            return [
                {
                    "id": 1,
                    "name": "Paper",
                    "type": "consu",
                    "is_storable": True,
                    "tracking": "none",
                }
            ]
        if call.model == "stock.location" and call.method == "read":
            return [
                {
                    "id": 5,
                    "name": "WH/Stock",
                    "complete_name": "WH/Stock",
                    "usage": "internal",
                    "company_id": [1, "Co"],
                }
            ]
        if call.model == "stock.quant" and call.method == "search_read":
            return []
        if call.model == "stock.quant" and call.method == "create":
            return [100]
        if call.model == "stock.quant" and call.method == "action_apply_inventory":
            return True
        if call.model == "stock.quant" and call.method == "read":
            return [
                {
                    "id": 100,
                    "product_id": [1, "Paper"],
                    "location_id": [5, "WH/Stock"],
                    "lot_id": False,
                    "quantity": 7,
                    "reserved_quantity": 0,
                    "available_quantity": 7,
                }
            ]
        raise AssertionError(f"unexpected call {call.model}.{call.method}")

    client = FakeOdooClient(handler)
    service = InventoryService(client)
    mcp = make_server(service, read_only=False)

    async with Client(mcp) as mcp_client:
        result = await mcp_client.call_tool(
            "adjust_stock",
            {
                "product_id": 1,
                "location_id": 5,
                "quantity": 7,
                "reason": "integration reason",
            },
        )

    assert result.is_error is False
    assert result.structured_content["quantity"] == 7.0
    assert "integration reason" not in repr(client.calls)
    for call in client.calls:
        assert "integration reason" not in repr(call.params)
    payloads = audit_payloads(caplog)
    assert len(payloads) == 1
    assert payloads[0]["details"]["reason"] == "integration reason"
