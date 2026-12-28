from unittest.mock import AsyncMock

import pytest
from conftest import FakeOdooClient
from pydantic import ValidationError

from odoo_mcp.core.errors import OdooNotFoundError, OperationError
from odoo_mcp.domains.inventory.models import TransferDetail, TransferLineInput
from odoo_mcp.domains.inventory.service import InventoryService


def find_calls(client, model, method):
    return [
        call for call in client.calls if call.model == model and call.method == method
    ]


def make_product(
    product_id=1,
    name="Paper",
    tracking="none",
    product_type="consu",
    is_storable=True,
    active=True,
    uom_ref=(1, "Units"),
):
    return {
        "id": product_id,
        "name": name,
        "type": product_type,
        "is_storable": is_storable,
        "tracking": tracking,
        "active": active,
        "uom_id": list(uom_ref) if uom_ref else False,
    }


def make_warehouse_row():
    return {
        "id": 1,
        "name": "Kho Hà Nội",
        "code": "WH",
        "lot_stock_id": [5, "WH/Stock"],
        "in_type_id": [10, "Receipts"],
        "out_type_id": [11, "Deliveries"],
        "int_type_id": [12, "Internal"],
        "company_id": [1, "Co"],
    }


def make_picking_type_row(picking_type_id):
    defaults = {
        10: ([4, "Vendors"], [5, "WH/Stock"], "incoming"),
        11: ([5, "WH/Stock"], [6, "Customers"], "outgoing"),
        12: ([5, "WH/Stock"], [5, "WH/Stock"], "internal"),
    }
    src_ref, dest_ref, code = defaults[picking_type_id]
    return {
        "id": picking_type_id,
        "name": f"Type {picking_type_id}",
        "code": code,
        "default_location_src_id": list(src_ref),
        "default_location_dest_id": list(dest_ref),
    }


def make_location_row(location_id):
    locations = {
        4: ("Vendors", "supplier"),
        5: ("WH/Stock", "internal"),
        6: ("Customers", "customer"),
        8: ("WH/Stock/Shelf A1", "internal"),
        9: ("WH/Stock/Shelf A2", "internal"),
        20: ("WH/Internal", "internal"),
        40: ("WH/Stock/Explicit Source", "internal"),
        50: ("WH/Stock/Explicit Dest", "internal"),
    }
    name, usage = locations[location_id]
    return {
        "id": location_id,
        "name": name.rsplit("/", 1)[-1],
        "complete_name": name,
        "usage": usage,
        "company_id": [1, "Co"],
    }


def make_handler(
    *,
    warehouse_row=None,
    warehouse_missing=False,
    picking_types=None,
    products=None,
    lot_read_by_id=None,
    lot_search_by_name=None,
    quant_rows=None,
    picking_state="assigned",
    move_rows=None,
    auto_move_line_rows=None,
):
    if products is None:
        products = {1: make_product()}
    if lot_read_by_id is None:
        lot_read_by_id = {
            9: {"id": 9, "name": "LOT-1", "product_id": [1, "Paper"]},
        }
    if lot_search_by_name is None:
        lot_search_by_name = {}
    if picking_types is None:
        picking_types = {}
    if move_rows is None:
        move_rows = []
    if auto_move_line_rows is None:
        auto_move_line_rows = []

    def handler(call):
        if call.model == "stock.warehouse" and call.method == "read":
            if warehouse_missing:
                return []
            row = warehouse_row if warehouse_row is not None else make_warehouse_row()
            return [row]
        if call.model == "stock.picking.type" and call.method == "read":
            rows = []
            for picking_type_id in call.ids or []:
                if picking_type_id in picking_types:
                    rows.append(picking_types[picking_type_id])
                else:
                    rows.append(make_picking_type_row(picking_type_id))
            return rows
        if call.model == "stock.location" and call.method == "read":
            return [
                make_location_row(location_id)
                for location_id in (call.ids or [])
                if location_id in (4, 5, 6, 8, 9, 20, 40, 50)
            ]
        if call.model == "product.product" and call.method == "read":
            return [
                products[product_id]
                for product_id in (call.ids or [])
                if product_id in products
            ]
        if call.model == "stock.lot" and call.method == "read":
            return [
                lot_read_by_id[lot_id]
                for lot_id in (call.ids or [])
                if lot_id in lot_read_by_id
            ]
        if call.model == "stock.lot" and call.method == "search_read":
            lot_name = None
            for item in call.params.get("domain", []):
                if isinstance(item, tuple) and len(item) == 3 and item[0] == "name":
                    lot_name = item[2]
            return lot_search_by_name.get(lot_name, [])
        if call.model == "stock.quant" and call.method == "search_read":
            return quant_rows if quant_rows is not None else []
        if call.model == "stock.picking" and call.method == "create":
            return [55]
        if call.model == "stock.picking" and call.method == "action_confirm":
            return True
        if call.model == "stock.picking" and call.method == "action_assign":
            return True
        if call.model == "stock.picking" and call.method == "read":
            picking_id = (call.ids or [55])[0]
            return [{"id": picking_id, "state": picking_state}]
        if call.model == "stock.move" and call.method == "search_read":
            return move_rows
        if call.model == "stock.move.line" and call.method == "search_read":
            return auto_move_line_rows
        if call.model == "stock.move.line" and call.method == "unlink":
            return True
        if call.model == "stock.move.line" and call.method == "create":
            vals_list = call.params.get("vals_list", [])
            return [900 + index for index in range(len(vals_list))]
        raise AssertionError(f"unexpected call {call.model}.{call.method}")

    return handler


def make_service(handler, monkeypatch):
    client = FakeOdooClient(handler)
    service = InventoryService(client)
    sentinel_detail = TransferDetail(id=55, name="WH/IN/00055")
    get_transfer_mock = AsyncMock(return_value=sentinel_detail)
    monkeypatch.setattr(service, "get_transfer", get_transfer_mock)
    return service, client, sentinel_detail, get_transfer_mock


async def test_untracked_incoming_sums_duplicate_product_lines(monkeypatch):
    service, client, sentinel_detail, get_transfer_mock = make_service(
        make_handler(), monkeypatch
    )

    result = await service.create_transfer(
        transfer_type="incoming",
        warehouse_id=1,
        lines=[
            TransferLineInput(product_id=1, quantity=2),
            TransferLineInput(product_id=1, quantity=3),
        ],
        origin="PO-X",
    )

    assert result is sentinel_detail
    get_transfer_mock.assert_awaited_once_with(55)

    warehouse_calls = find_calls(client, "stock.warehouse", "read")
    assert len(warehouse_calls) == 1
    assert warehouse_calls[0].ids == [1]
    assert warehouse_calls[0].params == {
        "fields": [
            "id",
            "name",
            "code",
            "lot_stock_id",
            "in_type_id",
            "out_type_id",
            "int_type_id",
            "company_id",
        ]
    }

    picking_type_calls = find_calls(client, "stock.picking.type", "read")
    assert len(picking_type_calls) == 1
    assert picking_type_calls[0].ids == [10]
    assert picking_type_calls[0].params == {
        "fields": [
            "id",
            "name",
            "code",
            "default_location_src_id",
            "default_location_dest_id",
        ]
    }

    location_calls = find_calls(client, "stock.location", "read")
    assert len(location_calls) == 1
    assert location_calls[0].ids == [4, 5]
    assert location_calls[0].params == {
        "fields": ["id", "name", "complete_name", "usage", "company_id"]
    }

    product_calls = find_calls(client, "product.product", "read")
    assert len(product_calls) == 1
    assert product_calls[0].ids == [1]
    assert product_calls[0].params == {
        "fields": [
            "id",
            "name",
            "type",
            "is_storable",
            "tracking",
            "active",
            "uom_id",
        ]
    }

    picking_create_calls = find_calls(client, "stock.picking", "create")
    assert len(picking_create_calls) == 1
    assert picking_create_calls[0].ids is None
    assert picking_create_calls[0].params == {
        "vals_list": [
            {
                "picking_type_id": 10,
                "location_id": 4,
                "location_dest_id": 5,
                "origin": "PO-X",
                "note": False,
                "move_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": 1,
                            "product_uom_qty": 5.0,
                            "location_id": 4,
                            "location_dest_id": 5,
                        },
                    )
                ],
            }
        ]
    }

    confirm_calls = find_calls(client, "stock.picking", "action_confirm")
    assert len(confirm_calls) == 1
    assert confirm_calls[0].ids == [55]
    assert confirm_calls[0].params == {}

    state_calls = find_calls(client, "stock.picking", "read")
    assert len(state_calls) == 1
    assert state_calls[0].ids == [55]
    assert state_calls[0].params == {"fields": ["state"]}

    assert find_calls(client, "stock.picking", "action_assign") == []
    assert [
        call for call in client.calls if call.model in {"stock.move", "stock.move.line"}
    ] == []
    assert find_calls(client, "stock.lot", "read") == []
    assert find_calls(client, "stock.lot", "search_read") == []
    assert find_calls(client, "stock.quant", "search_read") == []


async def test_incoming_new_lot_name_uses_lot_name_on_move_line(monkeypatch):
    handler = make_handler(
        products={
            1: make_product(name="Ink", tracking="lot"),
        },
        move_rows=[{"id": 77, "product_id": [1, "Ink"]}],
        auto_move_line_rows=[{"id": 201}],
    )
    service, client, sentinel_detail, get_transfer_mock = make_service(
        handler, monkeypatch
    )

    result = await service.create_transfer(
        transfer_type="incoming",
        warehouse_id=1,
        lines=[TransferLineInput(product_id=1, quantity=5, lot_name="LOT-NEW")],
    )

    assert result is sentinel_detail
    get_transfer_mock.assert_awaited_once_with(55)

    lot_search_calls = find_calls(client, "stock.lot", "search_read")
    assert len(lot_search_calls) == 1
    assert lot_search_calls[0].params == {
        "domain": [("name", "=", "LOT-NEW"), ("product_id", "=", 1)],
        "fields": ["id", "name", "product_id"],
        "limit": 1,
    }
    assert find_calls(client, "stock.quant", "search_read") == []

    move_search_calls = find_calls(client, "stock.move", "search_read")
    assert len(move_search_calls) == 1
    assert move_search_calls[0].params == {
        "domain": [("picking_id", "=", 55), ("product_id", "in", [1])],
        "fields": ["id", "product_id"],
        "order": "id",
    }

    auto_line_calls = find_calls(client, "stock.move.line", "search_read")
    assert len(auto_line_calls) == 1
    assert auto_line_calls[0].params == {
        "domain": [("move_id", "in", [77])],
        "fields": ["id"],
    }

    unlink_calls = find_calls(client, "stock.move.line", "unlink")
    assert len(unlink_calls) == 1
    assert unlink_calls[0].ids == [201]

    move_line_create_calls = find_calls(client, "stock.move.line", "create")
    assert len(move_line_create_calls) == 1
    assert move_line_create_calls[0].params == {
        "vals_list": [
            {
                "move_id": 77,
                "picking_id": 55,
                "product_id": 1,
                "product_uom_id": 1,
                "quantity": 5.0,
                "lot_name": "LOT-NEW",
                "location_id": 4,
                "location_dest_id": 5,
                "company_id": 1,
            }
        ]
    }
    assert "lot_id" not in move_line_create_calls[0].params["vals_list"][0]


async def test_incoming_existing_lot_name_resolves_lot_id(monkeypatch):
    handler = make_handler(
        products={1: make_product(name="Ink", tracking="lot")},
        lot_search_by_name={
            "LOT-OLD": [{"id": 9, "name": "LOT-OLD", "product_id": [1, "Ink"]}],
        },
        move_rows=[{"id": 77, "product_id": [1, "Ink"]}],
        auto_move_line_rows=[{"id": 201}],
    )
    service, client, _, _ = make_service(handler, monkeypatch)

    await service.create_transfer(
        transfer_type="incoming",
        warehouse_id=1,
        lines=[TransferLineInput(product_id=1, quantity=5, lot_name="LOT-OLD")],
    )

    move_line_create_calls = find_calls(client, "stock.move.line", "create")
    assert len(move_line_create_calls) == 1
    assert move_line_create_calls[0].params == {
        "vals_list": [
            {
                "move_id": 77,
                "picking_id": 55,
                "product_id": 1,
                "product_uom_id": 1,
                "quantity": 5.0,
                "lot_id": 9,
                "location_id": 4,
                "location_dest_id": 5,
                "company_id": 1,
            }
        ]
    }
    assert "lot_name" not in move_line_create_calls[0].params["vals_list"][0]


async def test_incoming_lot_id_uses_lot_id_without_quant_search(monkeypatch):
    handler = make_handler(
        products={1: make_product(name="Ink", tracking="lot")},
        lot_read_by_id={
            9: {"id": 9, "name": "LOT-1", "product_id": [1, "Ink"]},
        },
        move_rows=[{"id": 77, "product_id": [1, "Ink"]}],
        auto_move_line_rows=[{"id": 201}],
    )
    service, client, _, _ = make_service(handler, monkeypatch)

    await service.create_transfer(
        transfer_type="incoming",
        warehouse_id=1,
        lines=[TransferLineInput(product_id=1, quantity=3, lot_id=9)],
    )

    lot_read_calls = find_calls(client, "stock.lot", "read")
    assert len(lot_read_calls) == 1
    assert lot_read_calls[0].ids == [9]
    assert lot_read_calls[0].params == {"fields": ["id", "name", "product_id"]}
    assert find_calls(client, "stock.quant", "search_read") == []

    move_line_create_calls = find_calls(client, "stock.move.line", "create")
    created_vals = move_line_create_calls[0].params["vals_list"][0]
    assert created_vals["lot_id"] == 9
    assert "lot_name" not in created_vals
    assert created_vals["location_id"] == 4
    assert created_vals["quantity"] == 3.0


async def test_incoming_serial_two_lines_one_move_two_move_lines(monkeypatch):
    handler = make_handler(
        products={1: make_product(name="Ink", tracking="serial")},
        move_rows=[{"id": 77, "product_id": [1, "Ink"]}],
        auto_move_line_rows=[{"id": 201}],
    )
    service, client, _, _ = make_service(handler, monkeypatch)

    await service.create_transfer(
        transfer_type="incoming",
        warehouse_id=1,
        lines=[
            TransferLineInput(product_id=1, quantity=1, lot_name="SN-1"),
            TransferLineInput(product_id=1, quantity=1, lot_name="SN-2"),
        ],
    )

    picking_create_calls = find_calls(client, "stock.picking", "create")
    assert len(picking_create_calls) == 1
    assert picking_create_calls[0].params == {
        "vals_list": [
            {
                "picking_type_id": 10,
                "location_id": 4,
                "location_dest_id": 5,
                "origin": False,
                "note": False,
                "move_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": 1,
                            "product_uom_qty": 2.0,
                            "location_id": 4,
                            "location_dest_id": 5,
                        },
                    )
                ],
            }
        ]
    }

    move_line_create_calls = find_calls(client, "stock.move.line", "create")
    assert len(move_line_create_calls) == 1
    assert move_line_create_calls[0].params == {
        "vals_list": [
            {
                "move_id": 77,
                "picking_id": 55,
                "product_id": 1,
                "product_uom_id": 1,
                "quantity": 1.0,
                "lot_name": "SN-1",
                "location_id": 4,
                "location_dest_id": 5,
                "company_id": 1,
            },
            {
                "move_id": 77,
                "picking_id": 55,
                "product_id": 1,
                "product_uom_id": 1,
                "quantity": 1.0,
                "lot_name": "SN-2",
                "location_id": 4,
                "location_dest_id": 5,
                "company_id": 1,
            },
        ]
    }


async def test_incoming_serial_duplicate_lot_name_rejected_before_create(monkeypatch):
    service, client, _, get_transfer_mock = make_service(
        make_handler(products={1: make_product(name="Ink", tracking="serial")}),
        monkeypatch,
    )

    with pytest.raises(OperationError):
        await service.create_transfer(
            transfer_type="incoming",
            warehouse_id=1,
            lines=[
                TransferLineInput(product_id=1, quantity=1, lot_name="SN-1"),
                TransferLineInput(product_id=1, quantity=1, lot_name="SN-1"),
            ],
        )

    assert find_calls(client, "stock.picking", "create") == []
    assert find_calls(client, "stock.move.line", "create") == []
    get_transfer_mock.assert_not_awaited()


async def test_duplicate_existing_lot_id_lines_rejected_before_create(monkeypatch):
    service, client, _, get_transfer_mock = make_service(
        make_handler(
            products={1: make_product(name="Ink", tracking="serial")},
            lot_read_by_id={
                9: {"id": 9, "name": "SN-1", "product_id": [1, "Ink"]},
            },
        ),
        monkeypatch,
    )

    with pytest.raises(OperationError):
        await service.create_transfer(
            transfer_type="incoming",
            warehouse_id=1,
            lines=[
                TransferLineInput(product_id=1, quantity=1, lot_id=9),
                TransferLineInput(product_id=1, quantity=1, lot_id=9),
            ],
        )

    assert find_calls(client, "stock.picking", "create") == []
    assert find_calls(client, "stock.move.line", "create") == []
    get_transfer_mock.assert_not_awaited()


async def test_duplicate_lot_across_id_and_resolved_name_rejected(monkeypatch):
    service, client, _, get_transfer_mock = make_service(
        make_handler(
            products={1: make_product(name="Ink", tracking="lot")},
            lot_read_by_id={
                9: {"id": 9, "name": "LOT-1", "product_id": [1, "Ink"]},
            },
            lot_search_by_name={
                "LOT-1": [{"id": 9, "name": "LOT-1", "product_id": [1, "Ink"]}],
            },
        ),
        monkeypatch,
    )

    with pytest.raises(OperationError):
        await service.create_transfer(
            transfer_type="incoming",
            warehouse_id=1,
            lines=[
                TransferLineInput(product_id=1, quantity=1, lot_id=9),
                TransferLineInput(product_id=1, quantity=1, lot_name="LOT-1"),
            ],
        )

    assert find_calls(client, "stock.picking", "create") == []
    get_transfer_mock.assert_not_awaited()


async def test_mixed_tracked_and_untracked_only_rewrites_tracked_lines(monkeypatch):
    handler = make_handler(
        products={
            1: make_product(),
            2: make_product(product_id=2, name="Ink", tracking="lot"),
        },
        move_rows=[{"id": 88, "product_id": [2, "Ink"]}],
        auto_move_line_rows=[{"id": 401}],
    )
    service, client, sentinel_detail, _ = make_service(handler, monkeypatch)

    result = await service.create_transfer(
        transfer_type="incoming",
        warehouse_id=1,
        lines=[
            TransferLineInput(product_id=1, quantity=2),
            TransferLineInput(product_id=2, quantity=3, lot_name="LOT-NEW"),
        ],
    )

    assert result is sentinel_detail

    product_calls = find_calls(client, "product.product", "read")
    assert product_calls[0].ids == [1, 2]

    picking_create_calls = find_calls(client, "stock.picking", "create")
    picking_vals = picking_create_calls[0].params["vals_list"][0]
    assert picking_vals["move_ids"] == [
        (
            0,
            0,
            {
                "product_id": 1,
                "product_uom_qty": 2.0,
                "location_id": 4,
                "location_dest_id": 5,
            },
        ),
        (
            0,
            0,
            {
                "product_id": 2,
                "product_uom_qty": 3.0,
                "location_id": 4,
                "location_dest_id": 5,
            },
        ),
    ]

    move_search_calls = find_calls(client, "stock.move", "search_read")
    assert move_search_calls[0].params["domain"] == [
        ("picking_id", "=", 55),
        ("product_id", "in", [2]),
    ]

    unlink_calls = find_calls(client, "stock.move.line", "unlink")
    assert unlink_calls[0].ids == [401]

    move_line_create_calls = find_calls(client, "stock.move.line", "create")
    assert move_line_create_calls[0].params == {
        "vals_list": [
            {
                "move_id": 88,
                "picking_id": 55,
                "product_id": 2,
                "product_uom_id": 1,
                "quantity": 3.0,
                "lot_name": "LOT-NEW",
                "location_id": 4,
                "location_dest_id": 5,
                "company_id": 1,
            }
        ]
    }


async def test_outgoing_allocates_child_location_quants(monkeypatch):
    handler = make_handler(
        products={1: make_product(name="Ink", tracking="lot")},
        lot_read_by_id={
            9: {"id": 9, "name": "LOT-1", "product_id": [1, "Ink"]},
        },
        quant_rows=[
            {
                "location_id": [8, "WH/Stock/Kệ A1"],
                "quantity": 10,
                "reserved_quantity": 4,
            }
        ],
        move_rows=[{"id": 80, "product_id": [1, "Ink"]}],
        auto_move_line_rows=[{"id": 301}],
    )
    service, client, _, _ = make_service(handler, monkeypatch)

    await service.create_transfer(
        transfer_type="outgoing",
        warehouse_id=1,
        lines=[TransferLineInput(product_id=1, quantity=5, lot_id=9)],
    )

    quant_search_calls = find_calls(client, "stock.quant", "search_read")
    assert len(quant_search_calls) == 1
    assert quant_search_calls[0].params == {
        "domain": [
            ("product_id", "=", 1),
            ("lot_id", "=", 9),
            ("location_id", "child_of", 5),
        ],
        "fields": ["location_id", "quantity", "reserved_quantity"],
    }

    location_calls = find_calls(client, "stock.location", "read")
    assert location_calls[0].ids == [5, 6]

    picking_create_calls = find_calls(client, "stock.picking", "create")
    assert picking_create_calls[0].params["vals_list"][0]["picking_type_id"] == 11
    assert picking_create_calls[0].params["vals_list"][0]["location_id"] == 5
    assert picking_create_calls[0].params["vals_list"][0]["location_dest_id"] == 6

    unlink_calls = find_calls(client, "stock.move.line", "unlink")
    assert unlink_calls[0].ids == [301]

    move_line_create_calls = find_calls(client, "stock.move.line", "create")
    assert move_line_create_calls[0].params == {
        "vals_list": [
            {
                "move_id": 80,
                "picking_id": 55,
                "product_id": 1,
                "product_uom_id": 1,
                "quantity": 5.0,
                "lot_id": 9,
                "location_id": 8,
                "location_dest_id": 6,
                "company_id": 1,
            }
        ]
    }


async def test_outgoing_splits_across_child_locations(monkeypatch):
    handler = make_handler(
        products={1: make_product(name="Ink", tracking="lot")},
        lot_read_by_id={
            9: {"id": 9, "name": "LOT-1", "product_id": [1, "Ink"]},
        },
        quant_rows=[
            {
                "location_id": [9, "WH/Stock/Shelf A2"],
                "quantity": 4,
                "reserved_quantity": 0,
            },
            {
                "location_id": [8, "WH/Stock/Shelf A1"],
                "quantity": 5,
                "reserved_quantity": 0,
            },
        ],
        move_rows=[{"id": 80, "product_id": [1, "Ink"]}],
        auto_move_line_rows=[{"id": 301}],
    )
    service, client, _, _ = make_service(handler, monkeypatch)

    await service.create_transfer(
        transfer_type="outgoing",
        warehouse_id=1,
        lines=[TransferLineInput(product_id=1, quantity=7, lot_id=9)],
    )

    move_line_create_calls = find_calls(client, "stock.move.line", "create")
    assert move_line_create_calls[0].params == {
        "vals_list": [
            {
                "move_id": 80,
                "picking_id": 55,
                "product_id": 1,
                "product_uom_id": 1,
                "quantity": 5.0,
                "lot_id": 9,
                "location_id": 8,
                "location_dest_id": 6,
                "company_id": 1,
            },
            {
                "move_id": 80,
                "picking_id": 55,
                "product_id": 1,
                "product_uom_id": 1,
                "quantity": 2.0,
                "lot_id": 9,
                "location_id": 9,
                "location_dest_id": 6,
                "company_id": 1,
            },
        ]
    }


async def test_internal_existing_lot_name_allocates_child_location(monkeypatch):
    internal_type = {
        "id": 12,
        "name": "Internal",
        "code": "internal",
        "default_location_src_id": [5, "WH/Stock"],
        "default_location_dest_id": [20, "WH/Internal"],
    }
    handler = make_handler(
        picking_types={12: internal_type},
        products={1: make_product(name="Ink", tracking="lot")},
        lot_search_by_name={
            "LOT-1": [{"id": 9, "name": "LOT-1", "product_id": [1, "Ink"]}],
        },
        quant_rows=[
            {
                "location_id": [8, "WH/Stock/Shelf A1"],
                "quantity": 6,
                "reserved_quantity": 1,
            },
        ],
        move_rows=[{"id": 81, "product_id": [1, "Ink"]}],
        auto_move_line_rows=[{"id": 302}],
    )
    service, client, _, _ = make_service(handler, monkeypatch)

    await service.create_transfer(
        transfer_type="internal",
        warehouse_id=1,
        lines=[TransferLineInput(product_id=1, quantity=5, lot_name="LOT-1")],
    )

    quant_search_calls = find_calls(client, "stock.quant", "search_read")
    assert quant_search_calls[0].params["domain"] == [
        ("product_id", "=", 1),
        ("lot_id", "=", 9),
        ("location_id", "child_of", 5),
    ]

    move_line_create_calls = find_calls(client, "stock.move.line", "create")
    created_vals = move_line_create_calls[0].params["vals_list"][0]
    assert created_vals["lot_id"] == 9
    assert "lot_name" not in created_vals
    assert created_vals["location_id"] == 8
    assert created_vals["location_dest_id"] == 20
    assert created_vals["quantity"] == 5.0


async def test_outgoing_insufficient_available_rejected_before_create(monkeypatch):
    handler = make_handler(
        products={1: make_product(name="Ink", tracking="lot")},
        lot_read_by_id={
            9: {"id": 9, "name": "LOT-1", "product_id": [1, "Ink"]},
        },
        quant_rows=[
            {
                "location_id": [8, "WH/Stock/Shelf A1"],
                "quantity": 5,
                "reserved_quantity": 1,
            },
        ],
    )
    service, client, _, get_transfer_mock = make_service(handler, monkeypatch)

    with pytest.raises(OperationError) as exc_info:
        await service.create_transfer(
            transfer_type="outgoing",
            warehouse_id=1,
            lines=[TransferLineInput(product_id=1, quantity=5, lot_id=9)],
        )

    message = str(exc_info.value)
    assert "1" in message
    assert "Ink" in message
    assert "9" in message
    assert "LOT-1" in message
    assert "5" in message
    assert "4" in message
    assert find_calls(client, "stock.picking", "create") == []
    assert find_calls(client, "stock.move.line", "create") == []
    get_transfer_mock.assert_not_awaited()


@pytest.mark.parametrize("uom_case", ["false", "missing"])
async def test_tracked_product_missing_uom_rejected_before_writing(
    uom_case, monkeypatch
):
    product = make_product(name="Ink", tracking="lot", uom_ref=None)
    if uom_case == "missing":
        del product["uom_id"]
    handler = make_handler(
        products={1: product},
        lot_read_by_id={
            9: {"id": 9, "name": "LOT-1", "product_id": [1, "Ink"]},
        },
        quant_rows=[
            {
                "location_id": [8, "WH/Stock/Shelf A1"],
                "quantity": 5,
                "reserved_quantity": 0,
            },
        ],
        move_rows=[{"id": 80, "product_id": [1, "Ink"]}],
        auto_move_line_rows=[{"id": 301}],
    )
    service, client, _, get_transfer_mock = make_service(handler, monkeypatch)

    with pytest.raises(OperationError, match=r"unit of measure|required field"):
        await service.create_transfer(
            transfer_type="outgoing",
            warehouse_id=1,
            lines=[TransferLineInput(product_id=1, quantity=1, lot_id=9)],
        )

    assert find_calls(client, "stock.quant", "search_read") == []
    assert find_calls(client, "stock.picking", "create") == []
    assert find_calls(client, "stock.move.line", "create") == []
    assert find_calls(client, "stock.move.line", "unlink") == []
    assert find_calls(client, "stock.move", "search_read") == []
    get_transfer_mock.assert_not_awaited()


@pytest.mark.parametrize(
    "case",
    [
        "untracked_with_lot_name",
        "tracked_lot_no_ref",
        "tracked_lot_both_refs",
        "serial_quantity_2",
        "outgoing_lot_name_unknown",
        "lot_id_other_product",
        "archived_product",
        "service_product",
        "source_equals_destination",
    ],
)
async def test_validates_lines_and_locations_before_writing(case, monkeypatch):
    transfer_type = "incoming"
    handler_kwargs = {}
    line_kwargs = {"product_id": 1, "quantity": 1}

    if case == "untracked_with_lot_name":
        line_kwargs["lot_name"] = "LOT-1"
    elif case == "tracked_lot_no_ref":
        handler_kwargs["products"] = {1: make_product(name="Ink", tracking="lot")}
    elif case == "tracked_lot_both_refs":
        handler_kwargs["products"] = {1: make_product(name="Ink", tracking="lot")}
        line_kwargs.update({"lot_id": 9, "lot_name": "LOT-1"})
    elif case == "serial_quantity_2":
        handler_kwargs["products"] = {1: make_product(name="Ink", tracking="serial")}
        line_kwargs.update({"quantity": 2, "lot_name": "SN-1"})
    elif case == "outgoing_lot_name_unknown":
        transfer_type = "outgoing"
        handler_kwargs["products"] = {1: make_product(name="Ink", tracking="lot")}
        line_kwargs["lot_name"] = "MISSING-LOT"
    elif case == "lot_id_other_product":
        handler_kwargs["products"] = {1: make_product(name="Ink", tracking="lot")}
        handler_kwargs["lot_read_by_id"] = {
            9: {"id": 9, "name": "LOT-1", "product_id": [2, "Other"]},
        }
        line_kwargs["lot_id"] = 9
    elif case == "archived_product":
        handler_kwargs["products"] = {1: make_product(active=False)}
    elif case == "service_product":
        handler_kwargs["products"] = {
            1: make_product(product_type="service", is_storable=False)
        }
    elif case == "source_equals_destination":
        transfer_type = "internal"

    service, client, _, get_transfer_mock = make_service(
        make_handler(**handler_kwargs), monkeypatch
    )

    with pytest.raises(OperationError):
        await service.create_transfer(
            transfer_type=transfer_type,
            warehouse_id=1,
            lines=[TransferLineInput(**line_kwargs)],
        )

    assert find_calls(client, "stock.picking", "create") == []
    assert find_calls(client, "stock.move.line", "create") == []
    get_transfer_mock.assert_not_awaited()


async def test_explicit_location_override_sends_those_in_picking_vals(monkeypatch):
    service, client, _, _ = make_service(make_handler(), monkeypatch)

    await service.create_transfer(
        transfer_type="incoming",
        warehouse_id=1,
        lines=[TransferLineInput(product_id=1, quantity=2)],
        source_location_id=40,
        destination_location_id=50,
    )

    location_calls = find_calls(client, "stock.location", "read")
    assert location_calls[0].ids == [40, 50]

    picking_create_calls = find_calls(client, "stock.picking", "create")
    assert picking_create_calls[0].params == {
        "vals_list": [
            {
                "picking_type_id": 10,
                "location_id": 40,
                "location_dest_id": 50,
                "origin": False,
                "note": False,
                "move_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": 1,
                            "product_uom_qty": 2.0,
                            "location_id": 40,
                            "location_dest_id": 50,
                        },
                    )
                ],
            }
        ]
    }


async def test_assign_called_when_confirm_leaves_confirmed(monkeypatch):
    service, client, sentinel_detail, _ = make_service(
        make_handler(picking_state="confirmed"), monkeypatch
    )

    result = await service.create_transfer(
        transfer_type="incoming",
        warehouse_id=1,
        lines=[TransferLineInput(product_id=1, quantity=2)],
    )

    assert result is sentinel_detail
    assign_calls = find_calls(client, "stock.picking", "action_assign")
    assert len(assign_calls) == 1
    assert assign_calls[0].ids == [55]
    assert assign_calls[0].params == {}
    confirm_calls = find_calls(client, "stock.picking", "action_confirm")
    assert len(confirm_calls) == 1
    assert confirm_calls[0].ids == [55]


async def test_invalid_transfer_type_rejected_before_any_call(monkeypatch):
    service, client, _, get_transfer_mock = make_service(make_handler(), monkeypatch)

    with pytest.raises(OperationError):
        await service.create_transfer(
            transfer_type="sideways",
            warehouse_id=1,
            lines=[TransferLineInput(product_id=1, quantity=1)],
        )

    assert client.calls == []
    get_transfer_mock.assert_not_awaited()


async def test_warehouse_missing_raises_not_found(monkeypatch):
    service, client, _, _ = make_service(
        make_handler(warehouse_missing=True), monkeypatch
    )

    with pytest.raises(OdooNotFoundError):
        await service.create_transfer(
            transfer_type="incoming",
            warehouse_id=99,
            lines=[TransferLineInput(product_id=1, quantity=1)],
        )

    assert find_calls(client, "stock.picking", "create") == []


@pytest.mark.parametrize("quantity", [0, -1])
def test_non_positive_quantity_rejected_by_schema(quantity):
    with pytest.raises(ValidationError):
        TransferLineInput(product_id=1, quantity=quantity)
