from unittest.mock import AsyncMock

import pytest
from conftest import FakeOdooClient

from odoo_mcp.core.errors import OdooNotFoundError, OperationError
from odoo_mcp.domains.inventory.models import TransferDetail
from odoo_mcp.domains.inventory.service import InventoryService


def find_calls(client, model, method):
    return [
        call for call in client.calls if call.model == model and call.method == method
    ]


def make_success_moves():
    return [
        {
            "id": 11,
            "product_id": [1, "Paper"],
            "product_uom_qty": 5,
            "quantity": 5,
        },
        {
            "id": 12,
            "product_id": [2, "Ink"],
            "product_uom_qty": 2,
            "quantity": 2,
        },
    ]


def make_success_products():
    return {
        1: {"id": 1, "name": "Paper", "tracking": "none"},
        2: {"id": 2, "name": "Ink", "tracking": "lot"},
    }


def make_success_lines():
    return [
        {
            "id": 101,
            "product_id": [1, "Paper"],
            "lot_id": False,
            "lot_name": False,
            "quantity": 5,
        },
        {
            "id": 102,
            "product_id": [2, "Ink"],
            "lot_id": [9, "LOT-1"],
            "lot_name": False,
            "quantity": 2,
        },
    ]


def make_handler(
    *,
    first_state="assigned",
    final_state="done",
    moves=None,
    products=None,
    lines=None,
    button_validate_result=True,
    picking_missing=False,
):
    if moves is None:
        moves = make_success_moves()
    if products is None:
        products = make_success_products()
    if lines is None:
        lines = make_success_lines()

    def handler(call):
        if call.model == "stock.picking" and call.method == "read":
            if picking_missing:
                return []
            fields = call.params.get("fields", [])
            if "name" in fields:
                return [{"id": 55, "name": "WH/IN/00055", "state": first_state}]
            return [{"id": 55, "state": final_state}]
        if call.model == "stock.move" and call.method == "search_read":
            return moves
        if call.model == "product.product" and call.method == "read":
            return [
                products[product_id]
                for product_id in (call.ids or [])
                if product_id in products
            ]
        if call.model == "stock.move.line" and call.method == "search_read":
            return lines
        if call.model == "stock.picking" and call.method == "button_validate":
            return button_validate_result
        raise AssertionError(f"unexpected call {call.model}.{call.method}")

    return handler


def make_service(handler, monkeypatch):
    client = FakeOdooClient(handler)
    service = InventoryService(client)
    sentinel_detail = TransferDetail(id=55, name="WH/IN/00055")
    get_transfer_mock = AsyncMock(return_value=sentinel_detail)
    monkeypatch.setattr(service, "get_transfer", get_transfer_mock)
    return service, client, sentinel_detail, get_transfer_mock


async def test_validate_transfer_success(monkeypatch):
    service, client, sentinel_detail, get_transfer_mock = make_service(
        make_handler(), monkeypatch
    )

    result = await service.validate_transfer(55)

    assert result is sentinel_detail
    get_transfer_mock.assert_awaited_once_with(55)

    assert [(call.model, call.method) for call in client.calls] == [
        ("stock.picking", "read"),
        ("stock.move", "search_read"),
        ("product.product", "read"),
        ("stock.move.line", "search_read"),
        ("stock.picking", "button_validate"),
        ("stock.picking", "read"),
    ]

    picking_read_calls = find_calls(client, "stock.picking", "read")
    assert len(picking_read_calls) == 2
    assert picking_read_calls[0].ids == [55]
    assert picking_read_calls[0].params == {"fields": ["id", "name", "state"]}
    assert picking_read_calls[1].ids == [55]
    assert picking_read_calls[1].params == {"fields": ["state"]}

    move_calls = find_calls(client, "stock.move", "search_read")
    assert len(move_calls) == 1
    assert move_calls[0].params == {
        "domain": [("picking_id", "=", 55)],
        "fields": ["id", "product_id", "product_uom_qty", "quantity"],
        "order": "id",
    }

    product_calls = find_calls(client, "product.product", "read")
    assert len(product_calls) == 1
    assert product_calls[0].ids == [1, 2]
    assert product_calls[0].params == {"fields": ["id", "name", "tracking"]}

    line_calls = find_calls(client, "stock.move.line", "search_read")
    assert len(line_calls) == 1
    assert line_calls[0].params == {
        "domain": [("picking_id", "=", 55)],
        "fields": ["id", "product_id", "lot_id", "lot_name", "quantity"],
        "order": "id",
    }

    validate_calls = find_calls(client, "stock.picking", "button_validate")
    assert len(validate_calls) == 1
    assert validate_calls[0].ids == [55]
    assert validate_calls[0].params == {}


async def test_validate_transfer_accepts_pending_lot_name(monkeypatch):
    handler = make_handler(
        moves=[
            {
                "id": 12,
                "product_id": [2, "Ink"],
                "product_uom_qty": 1,
                "quantity": 1,
            },
        ],
        lines=[
            {
                "id": 102,
                "product_id": [2, "Ink"],
                "lot_id": False,
                "lot_name": "LOT-NEW",
                "quantity": 1,
            },
        ],
    )
    service, client, sentinel_detail, get_transfer_mock = make_service(
        handler, monkeypatch
    )

    result = await service.validate_transfer(55)

    assert result is sentinel_detail
    get_transfer_mock.assert_awaited_once_with(55)
    assert len(find_calls(client, "stock.picking", "button_validate")) == 1


@pytest.mark.parametrize("state", ["draft", "confirmed", "done", "cancel"])
async def test_validate_transfer_rejects_non_assigned(state, monkeypatch):
    service, client, _, get_transfer_mock = make_service(
        make_handler(first_state=state), monkeypatch
    )

    with pytest.raises(OperationError) as exc_info:
        await service.validate_transfer(55)

    message = str(exc_info.value)
    assert "state" in message
    assert state in message
    assert find_calls(client, "stock.picking", "button_validate") == []
    assert find_calls(client, "stock.move", "search_read") == []
    get_transfer_mock.assert_not_awaited()


async def test_validate_transfer_rejects_shortage(monkeypatch):
    handler = make_handler(
        moves=[
            {
                "id": 11,
                "product_id": [1, "Paper"],
                "product_uom_qty": 5,
                "quantity": 4,
            },
        ],
        lines=[
            {
                "id": 101,
                "product_id": [1, "Paper"],
                "lot_id": False,
                "lot_name": False,
                "quantity": 4,
            },
        ],
    )
    service, client, _, get_transfer_mock = make_service(handler, monkeypatch)

    with pytest.raises(OperationError) as exc_info:
        await service.validate_transfer(55)

    message = str(exc_info.value)
    assert "Paper" in message
    assert "1" in message
    assert "5" in message
    assert "4" in message
    assert find_calls(client, "stock.picking", "button_validate") == []
    assert find_calls(client, "stock.move.line", "search_read") == []
    get_transfer_mock.assert_not_awaited()


async def test_validate_transfer_rejects_zero_moves(monkeypatch):
    service, client, _, get_transfer_mock = make_service(
        make_handler(moves=[]), monkeypatch
    )

    with pytest.raises(OperationError):
        await service.validate_transfer(55)

    assert find_calls(client, "stock.picking", "button_validate") == []
    get_transfer_mock.assert_not_awaited()


async def test_validate_transfer_rejects_zero_demand(monkeypatch):
    handler = make_handler(
        moves=[
            {
                "id": 11,
                "product_id": [1, "Paper"],
                "product_uom_qty": 0,
                "quantity": 0,
            },
        ],
    )
    service, client, _, get_transfer_mock = make_service(handler, monkeypatch)

    with pytest.raises(OperationError):
        await service.validate_transfer(55)

    assert find_calls(client, "stock.picking", "button_validate") == []
    get_transfer_mock.assert_not_awaited()


async def test_validate_transfer_rejects_tracked_line_missing_lot(monkeypatch):
    handler = make_handler(
        moves=[
            {
                "id": 12,
                "product_id": [2, "Ink"],
                "product_uom_qty": 1,
                "quantity": 1,
            },
        ],
        lines=[
            {
                "id": 102,
                "product_id": [2, "Ink"],
                "lot_id": False,
                "lot_name": False,
                "quantity": 1,
            },
        ],
    )
    service, client, _, get_transfer_mock = make_service(handler, monkeypatch)

    with pytest.raises(OperationError) as exc_info:
        await service.validate_transfer(55)

    message = str(exc_info.value).lower()
    assert "lot" in message or "serial" in message
    assert "2" in message
    assert "ink" in message
    assert find_calls(client, "stock.picking", "button_validate") == []
    get_transfer_mock.assert_not_awaited()


async def test_validate_transfer_wizard_dict_raises(monkeypatch):
    handler = make_handler(
        button_validate_result={
            "type": "ir.actions.act_window",
            "res_model": "stock.backorder.confirmation",
        },
    )
    service, client, _, get_transfer_mock = make_service(handler, monkeypatch)

    with pytest.raises(OperationError) as exc_info:
        await service.validate_transfer(55)

    message = str(exc_info.value)
    assert "stock.backorder.confirmation" in message
    assert "wizard" in message
    assert len(find_calls(client, "stock.picking", "button_validate")) == 1
    assert len(find_calls(client, "stock.picking", "read")) == 1
    get_transfer_mock.assert_not_awaited()


async def test_validate_transfer_state_not_done_after_validate(monkeypatch):
    service, client, _, get_transfer_mock = make_service(
        make_handler(final_state="assigned"), monkeypatch
    )

    with pytest.raises(OperationError) as exc_info:
        await service.validate_transfer(55)

    message = str(exc_info.value)
    assert "state" in message
    assert "assigned" in message
    assert len(find_calls(client, "stock.picking", "button_validate")) == 1
    get_transfer_mock.assert_not_awaited()


async def test_validate_transfer_picking_not_found(monkeypatch):
    service, client, _, get_transfer_mock = make_service(
        make_handler(picking_missing=True), monkeypatch
    )

    with pytest.raises(OdooNotFoundError):
        await service.validate_transfer(55)

    assert find_calls(client, "stock.picking", "button_validate") == []
    get_transfer_mock.assert_not_awaited()
