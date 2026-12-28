import pytest
from conftest import FakeOdooClient

from odoo_mcp.core.errors import OdooNotFoundError, OperationError
from odoo_mcp.core.schemas import RecordRef
from odoo_mcp.domains.inventory.models import (
    Location,
    StockLevel,
    TransferDetail,
    TransferSummary,
    Warehouse,
)
from odoo_mcp.domains.inventory.service import InventoryService


def find_calls(client, method, model=None):
    return [
        call
        for call in client.calls
        if call.method == method and (model is None or call.model == model)
    ]


def quant_metadata(include_extra=False):
    metadata = {
        "id": {"type": "integer", "string": "ID"},
        "product_id": {
            "type": "many2one",
            "string": "Product",
            "relation": "product.product",
        },
        "location_id": {
            "type": "many2one",
            "string": "Location",
            "relation": "stock.location",
        },
        "lot_id": {
            "type": "many2one",
            "string": "Lot",
            "relation": "stock.lot",
        },
        "quantity": {"type": "float", "string": "Quantity"},
        "reserved_quantity": {"type": "float", "string": "Reserved Quantity"},
    }
    if include_extra:
        metadata["inventory_quantity"] = {
            "type": "float",
            "string": "Inventory Quantity",
        }
    return metadata


def location_metadata():
    return {
        "id": {"type": "integer", "string": "ID"},
        "name": {"type": "char", "string": "Name"},
        "complete_name": {"type": "char", "string": "Complete Name"},
        "usage": {"type": "selection", "string": "Usage"},
        "location_id": {
            "type": "many2one",
            "string": "Parent Location",
            "relation": "stock.location",
        },
        "warehouse_id": {
            "type": "many2one",
            "string": "Warehouse",
            "relation": "stock.warehouse",
        },
        "barcode": {"type": "char", "string": "Barcode"},
    }


def picking_metadata(include_note=True, include_extra=True):
    metadata = {
        "id": {"type": "integer", "string": "ID"},
        "name": {"type": "char", "string": "Reference"},
        "state": {"type": "selection", "string": "Status"},
        "origin": {"type": "char", "string": "Origin"},
        "partner_id": {
            "type": "many2one",
            "string": "Partner",
            "relation": "res.partner",
        },
        "picking_type_id": {
            "type": "many2one",
            "string": "Operation Type",
            "relation": "stock.picking.type",
        },
        "location_id": {
            "type": "many2one",
            "string": "Source Location",
            "relation": "stock.location",
        },
        "location_dest_id": {
            "type": "many2one",
            "string": "Destination Location",
            "relation": "stock.location",
        },
        "scheduled_date": {"type": "datetime", "string": "Scheduled Date"},
        "date_done": {"type": "datetime", "string": "Date Done"},
    }
    if include_note:
        metadata["note"] = {"type": "html", "string": "Notes"}
    if include_extra:
        metadata["x_priority"] = {"type": "integer", "string": "Priority"}
    return metadata


def move_metadata(include_picked=True):
    metadata = {
        "id": {"type": "integer", "string": "ID"},
        "product_id": {
            "type": "many2one",
            "string": "Product",
            "relation": "product.product",
        },
        "product_uom_qty": {"type": "float", "string": "Demand"},
        "quantity": {"type": "float", "string": "Quantity"},
        "state": {"type": "selection", "string": "Status"},
        "location_id": {
            "type": "many2one",
            "string": "From",
            "relation": "stock.location",
        },
        "location_dest_id": {
            "type": "many2one",
            "string": "To",
            "relation": "stock.location",
        },
        "picking_id": {
            "type": "many2one",
            "string": "Picking",
            "relation": "stock.picking",
        },
    }
    if include_picked:
        metadata["picked"] = {"type": "boolean", "string": "Picked"}
    return metadata


def move_line_metadata():
    return {
        "id": {"type": "integer", "string": "ID"},
        "product_id": {
            "type": "many2one",
            "string": "Product",
            "relation": "product.product",
        },
        "lot_id": {
            "type": "many2one",
            "string": "Lot",
            "relation": "stock.lot",
        },
        "lot_name": {"type": "char", "string": "Lot/Serial Number"},
        "quantity": {"type": "float", "string": "Quantity"},
        "picked": {"type": "boolean", "string": "Picked"},
        "location_id": {
            "type": "many2one",
            "string": "From",
            "relation": "stock.location",
        },
        "location_dest_id": {
            "type": "many2one",
            "string": "To",
            "relation": "stock.location",
        },
        "picking_id": {
            "type": "many2one",
            "string": "Picking",
            "relation": "stock.picking",
        },
    }


async def test_get_stock_levels_groups_by_product_location_lot():
    rows = [
        {
            "id": 1,
            "product_id": [1, "Widget"],
            "location_id": [5, "WH/Stock"],
            "lot_id": False,
            "quantity": 10,
            "reserved_quantity": 2,
        },
        {
            "id": 2,
            "product_id": [1, "Widget"],
            "location_id": [5, "WH/Stock"],
            "lot_id": False,
            "quantity": 5,
            "reserved_quantity": 1,
        },
        {
            "id": 3,
            "product_id": [1, "Widget"],
            "location_id": [5, "WH/Stock"],
            "lot_id": [9, "LOT-1"],
            "quantity": 4,
            "reserved_quantity": 0,
        },
        {
            "id": 4,
            "product_id": [1, "Widget"],
            "location_id": [6, "WH/Stock/Shelf"],
            "lot_id": False,
            "quantity": 1,
            "reserved_quantity": 0,
        },
        {
            "id": 5,
            "product_id": [1, "Widget"],
            "location_id": [6, "WH/Stock/Shelf"],
            "lot_id": [9, "LOT-1"],
            "quantity": 0,
            "reserved_quantity": 0,
        },
    ]

    def handler(call):
        if call.model == "stock.quant" and call.method == "fields_get":
            return quant_metadata()
        if call.model == "stock.quant" and call.method == "search_read":
            return rows
        raise AssertionError(f"unexpected call {call.model} {call.method}")

    client = FakeOdooClient(handler)
    service = InventoryService(client)

    page = await service.get_stock_levels(limit=2, offset=0)

    read_calls = find_calls(client, "search_read", "stock.quant")
    assert len(read_calls) == 1
    assert read_calls[0].params["domain"] == [("location_id.usage", "=", "internal")]
    assert read_calls[0].params["order"] == "id"
    assert "limit" not in read_calls[0].params
    assert "offset" not in read_calls[0].params
    for core_field in [
        "id",
        "product_id",
        "location_id",
        "lot_id",
        "quantity",
        "reserved_quantity",
    ]:
        assert core_field in read_calls[0].params["fields"]

    assert page.total == 3
    assert page.limit == 2
    assert page.offset == 0
    assert len(page.items) == 2
    first = page.items[0]
    assert isinstance(first, StockLevel)
    assert first.product == RecordRef(id=1, name="Widget")
    assert first.location == RecordRef(id=5, name="WH/Stock")
    assert first.lot is None
    assert first.quantity == 15
    assert first.reserved_quantity == 3
    assert first.available_quantity == 12
    second = page.items[1]
    assert second.lot == RecordRef(id=9, name="LOT-1")
    assert second.quantity == 4
    assert second.reserved_quantity == 0
    assert second.available_quantity == 4

    page_with_zero = await service.get_stock_levels(
        limit=20, offset=0, include_zero=True
    )
    assert page_with_zero.total == 4
    assert len(page_with_zero.items) == 4
    assert any(
        item.quantity == 0 and item.reserved_quantity == 0
        for item in page_with_zero.items
    )


async def test_get_stock_levels_filters_and_explicit_location():
    rows = [
        {
            "id": 1,
            "product_id": [1, "Widget"],
            "location_id": [8, "WH/Stock/Shelf"],
            "lot_id": [9, "LOT-1"],
            "quantity": 3,
            "reserved_quantity": 1,
            "inventory_quantity": 99,
        },
        {
            "id": 2,
            "product_id": [1, "Widget"],
            "location_id": [8, "WH/Stock/Shelf"],
            "lot_id": [9, "LOT-1"],
            "quantity": 2,
            "reserved_quantity": 0,
            "inventory_quantity": 111,
        },
    ]

    def explicit_handler(call):
        if call.model == "stock.quant" and call.method == "fields_get":
            return quant_metadata(include_extra=True)
        if call.model == "stock.quant" and call.method == "search_read":
            return rows
        raise AssertionError(f"unexpected call {call.model} {call.method}")

    explicit_client = FakeOdooClient(explicit_handler)
    explicit_service = InventoryService(explicit_client)

    page = await explicit_service.get_stock_levels(
        product_id=1,
        lot_id=9,
        location_id=8,
        extra_fields=["inventory_quantity"],
    )

    read_calls = find_calls(explicit_client, "search_read", "stock.quant")
    assert read_calls[0].params["domain"] == [
        ("product_id", "=", 1),
        ("lot_id", "=", 9),
        ("location_id", "child_of", 8),
    ]
    assert "inventory_quantity" in read_calls[0].params["fields"]
    assert page.total == 1
    assert page.items[0].quantity == 5
    assert page.items[0].reserved_quantity == 1
    assert page.items[0].available_quantity == 4
    assert page.items[0].extra == {"inventory_quantity": 99}

    def warehouse_handler(call):
        if call.model == "stock.quant" and call.method == "fields_get":
            return quant_metadata()
        if call.model == "stock.warehouse" and call.method == "read":
            return [{"id": 7, "lot_stock_id": [5, "WH/Stock"]}]
        if call.model == "stock.quant" and call.method == "search_read":
            return []
        raise AssertionError(f"unexpected call {call.model} {call.method}")

    warehouse_client = FakeOdooClient(warehouse_handler)
    warehouse_service = InventoryService(warehouse_client)

    await warehouse_service.get_stock_levels(warehouse_id=7)

    warehouse_read_calls = find_calls(warehouse_client, "read", "stock.warehouse")
    assert len(warehouse_read_calls) == 1
    assert warehouse_read_calls[0].ids == [7]
    assert warehouse_read_calls[0].params["fields"] == ["id", "lot_stock_id"]
    warehouse_quant_reads = find_calls(warehouse_client, "search_read", "stock.quant")
    assert warehouse_quant_reads[0].params["domain"] == [
        ("location_id", "child_of", 5),
        ("location_id.usage", "=", "internal"),
    ]

    def missing_handler(call):
        if call.model == "stock.quant" and call.method == "fields_get":
            return quant_metadata()
        if call.model == "stock.warehouse" and call.method == "read":
            return []
        raise AssertionError(f"unexpected call {call.model} {call.method}")

    missing_client = FakeOdooClient(missing_handler)
    missing_service = InventoryService(missing_client)

    with pytest.raises(OdooNotFoundError):
        await missing_service.get_stock_levels(warehouse_id=999)

    assert find_calls(missing_client, "search_read", "stock.quant") == []

    def no_stock_location_handler(call):
        if call.model == "stock.quant" and call.method == "fields_get":
            return quant_metadata()
        if call.model == "stock.warehouse" and call.method == "read":
            return [{"id": 7, "lot_stock_id": False}]
        raise AssertionError(f"unexpected call {call.model} {call.method}")

    no_location_client = FakeOdooClient(no_stock_location_handler)
    no_location_service = InventoryService(no_location_client)

    with pytest.raises(OperationError) as info:
        await no_location_service.get_stock_levels(warehouse_id=7)
    assert "no stock location" in str(info.value)
    assert "lot_stock_id" in str(info.value)
    assert find_calls(no_location_client, "search_read", "stock.quant") == []


async def test_list_warehouses():
    rows = [
        {
            "id": 1,
            "name": "Main Warehouse",
            "code": "WH",
            "lot_stock_id": [5, "WH/Stock"],
        },
        {
            "id": 2,
            "name": "Central Warehouse",
            "code": "DN",
            "lot_stock_id": [20, "DN/Stock"],
        },
    ]

    def warehouse_metadata(include_code=True):
        metadata = {
            "id": {"type": "integer", "string": "ID"},
            "name": {"type": "char", "string": "Name"},
            "lot_stock_id": {
                "type": "many2one",
                "string": "Stock Location",
                "relation": "stock.location",
            },
        }
        if include_code:
            metadata["code"] = {"type": "char", "string": "Short Name"}
        return metadata

    def handler(call):
        if call.model == "stock.warehouse" and call.method == "fields_get":
            return warehouse_metadata()
        if call.model == "stock.warehouse" and call.method == "search_read":
            return rows
        raise AssertionError(f"unexpected call {call.model} {call.method}")

    client = FakeOdooClient(handler)
    service = InventoryService(client)

    warehouses = await service.list_warehouses()

    read_calls = find_calls(client, "search_read", "stock.warehouse")
    assert len(read_calls) == 1
    assert read_calls[0].params["fields"] == ["id", "name", "code", "lot_stock_id"]
    assert read_calls[0].params["order"] == "id"
    assert len(warehouses) == 2
    first = warehouses[0]
    assert isinstance(first, Warehouse)
    assert first.id == 1
    assert first.name == "Main Warehouse"
    assert first.code == "WH"
    assert first.stock_location == RecordRef(id=5, name="WH/Stock")

    def degraded_handler(call):
        if call.model == "stock.warehouse" and call.method == "fields_get":
            return warehouse_metadata(include_code=False)
        if call.model == "stock.warehouse" and call.method == "search_read":
            return [
                {"id": 1, "name": "Main Warehouse", "lot_stock_id": [5, "WH/Stock"]}
            ]
        raise AssertionError(f"unexpected call {call.model} {call.method}")

    degraded_client = FakeOdooClient(degraded_handler)
    degraded = await InventoryService(degraded_client).list_warehouses()
    degraded_reads = find_calls(degraded_client, "search_read", "stock.warehouse")
    assert degraded_reads[0].params["fields"] == ["id", "name", "lot_stock_id"]
    assert degraded == [
        Warehouse(
            id=1,
            name="Main Warehouse",
            code=None,
            stock_location=RecordRef(id=5, name="WH/Stock"),
        )
    ]


async def test_search_locations_filters():
    row = {
        "id": 11,
        "name": "Kệ A1",
        "complete_name": "WH/Stock/Kệ A1",
        "usage": "internal",
        "location_id": [5, "WH/Stock"],
        "warehouse_id": [7, "Main Warehouse"],
        "barcode": "LOC-A1",
    }

    def handler(call):
        if call.model == "stock.location" and call.method == "fields_get":
            return location_metadata()
        if call.model == "stock.location" and call.method == "search_count":
            return 1
        if call.model == "stock.location" and call.method == "search_read":
            return [row]
        raise AssertionError(f"unexpected call {call.model} {call.method}")

    client = FakeOdooClient(handler)
    service = InventoryService(client)

    page = await service.search_locations(
        warehouse_id=7,
        usage="internal",
        query="Kệ",
        limit=10,
        offset=0,
        extra_fields=["barcode"],
    )

    expected_domain = [
        ("warehouse_id", "=", 7),
        ("usage", "=", "internal"),
        "|",
        ("name", "ilike", "Kệ"),
        ("complete_name", "ilike", "Kệ"),
    ]
    count_calls = find_calls(client, "search_count", "stock.location")
    read_calls = find_calls(client, "search_read", "stock.location")
    assert len(count_calls) == 1
    assert count_calls[0].params["domain"] == expected_domain
    assert len(read_calls) == 1
    assert read_calls[0].params["domain"] == expected_domain
    assert read_calls[0].params["order"] == "complete_name, id"
    assert read_calls[0].params["limit"] == 10
    assert read_calls[0].params["offset"] == 0
    for core_field in [
        "id",
        "name",
        "complete_name",
        "usage",
        "location_id",
        "warehouse_id",
        "barcode",
    ]:
        assert core_field in read_calls[0].params["fields"]

    assert page.total == 1
    assert page.limit == 10
    assert page.offset == 0
    item = page.items[0]
    assert isinstance(item, Location)
    assert item.id == 11
    assert item.name == "Kệ A1"
    assert item.complete_name == "WH/Stock/Kệ A1"
    assert item.usage == "internal"
    assert item.location == RecordRef(id=5, name="WH/Stock")
    assert item.warehouse == RecordRef(id=7, name="Main Warehouse")
    assert item.extra == {"barcode": "LOC-A1"}


async def test_search_transfers_filters():
    row = {
        "id": 55,
        "name": "WH/OUT/00002",
        "state": "assigned",
        "origin": "SO-2026-0051",
        "partner_id": [7, "Sao Mai"],
        "picking_type_id": [11, "Deliveries"],
        "location_id": [5, "WH/Stock"],
        "location_dest_id": [6, "Customers"],
        "scheduled_date": "2026-12-28 08:00:00",
        "date_done": False,
        "x_priority": 5,
    }

    def handler(call):
        if call.model == "stock.picking" and call.method == "fields_get":
            return picking_metadata()
        if call.model == "stock.picking" and call.method == "search_count":
            return 1
        if call.model == "stock.picking" and call.method == "search_read":
            return [row]
        raise AssertionError(f"unexpected call {call.model} {call.method}")

    client = FakeOdooClient(handler)
    service = InventoryService(client)

    page = await service.search_transfers(
        state="assigned",
        query="SO-2026",
        limit=20,
        offset=0,
        extra_fields=["x_priority"],
    )

    expected_domain = [
        ("state", "=", "assigned"),
        "|",
        ("name", "ilike", "SO-2026"),
        ("origin", "ilike", "SO-2026"),
    ]
    count_calls = find_calls(client, "search_count", "stock.picking")
    read_calls = find_calls(client, "search_read", "stock.picking")
    assert len(count_calls) == 1
    assert count_calls[0].params["domain"] == expected_domain
    assert len(read_calls) == 1
    assert read_calls[0].params["domain"] == expected_domain
    assert read_calls[0].params["order"] == "id desc"
    assert read_calls[0].params["limit"] == 20
    assert read_calls[0].params["offset"] == 0
    for core_field in [
        "id",
        "name",
        "state",
        "origin",
        "partner_id",
        "picking_type_id",
        "location_id",
        "location_dest_id",
        "scheduled_date",
        "date_done",
        "x_priority",
    ]:
        assert core_field in read_calls[0].params["fields"]

    assert page.total == 1
    item = page.items[0]
    assert isinstance(item, TransferSummary)
    assert item.id == 55
    assert item.name == "WH/OUT/00002"
    assert item.state == "assigned"
    assert item.origin == "SO-2026-0051"
    assert item.partner == RecordRef(id=7, name="Sao Mai")
    assert item.picking_type == RecordRef(id=11, name="Deliveries")
    assert item.source_location == RecordRef(id=5, name="WH/Stock")
    assert item.destination_location == RecordRef(id=6, name="Customers")
    assert item.scheduled_date == "2026-12-28 08:00:00"
    assert item.date_done is None
    assert item.extra == {"x_priority": 5}


async def test_get_transfer_detail_with_lots():
    picking_row = {
        "id": 55,
        "name": "WH/OUT/00002",
        "state": "assigned",
        "origin": "SO-2026-0051",
        "partner_id": [7, "Sao Mai"],
        "picking_type_id": [11, "Deliveries"],
        "location_id": [5, "WH/Stock"],
        "location_dest_id": [6, "Customers"],
        "scheduled_date": "2026-12-28 08:00:00",
        "date_done": False,
        "note": "<p>wait</p>",
    }
    move_row = {
        "id": 101,
        "product_id": [4, "[INK-HP-85A] Mực in HP 85A"],
        "product_uom_qty": 5,
        "quantity": 5,
        "state": "assigned",
        "picked": True,
        "location_id": [5, "WH/Stock"],
        "location_dest_id": [6, "Customers"],
    }
    move_line_rows = [
        {
            "id": 201,
            "product_id": [4, "[INK-HP-85A] Mực in HP 85A"],
            "lot_id": [9, "LOT-INK-2601"],
            "lot_name": False,
            "quantity": 2,
            "picked": True,
            "location_id": [5, "WH/Stock"],
            "location_dest_id": [6, "Customers"],
        },
        {
            "id": 202,
            "product_id": [4, "[INK-HP-85A] Mực in HP 85A"],
            "lot_id": False,
            "lot_name": "LOT-NEW",
            "quantity": 3,
            "picked": False,
            "location_id": [5, "WH/Stock"],
            "location_dest_id": [6, "Customers"],
        },
    ]

    def make_handler(include_picked=True, picking_present=True):
        def handler(call):
            if call.method == "fields_get":
                if call.model == "stock.picking":
                    return picking_metadata()
                if call.model == "stock.move":
                    return move_metadata(include_picked=include_picked)
                if call.model == "stock.move.line":
                    return move_line_metadata()
                raise AssertionError(f"unexpected fields_get {call.model}")
            if call.model == "stock.picking" and call.method == "read":
                return [picking_row] if picking_present else []
            if call.model == "stock.move" and call.method == "search_read":
                if include_picked:
                    return [move_row]
                degraded_row = {k: v for k, v in move_row.items() if k != "picked"}
                return [degraded_row]
            if call.model == "stock.move.line" and call.method == "search_read":
                return move_line_rows
            raise AssertionError(f"unexpected call {call.model} {call.method}")

        return handler

    client = FakeOdooClient(make_handler())
    service = InventoryService(client)

    result = await service.get_transfer(55)

    picking_reads = find_calls(client, "read", "stock.picking")
    assert len(picking_reads) == 1
    assert picking_reads[0].ids == [55]
    for expected_field in [
        "id",
        "name",
        "state",
        "origin",
        "partner_id",
        "picking_type_id",
        "location_id",
        "location_dest_id",
        "scheduled_date",
        "date_done",
        "note",
    ]:
        assert expected_field in picking_reads[0].params["fields"]

    move_reads = find_calls(client, "search_read", "stock.move")
    assert len(move_reads) == 1
    assert move_reads[0].params["domain"] == [("picking_id", "=", 55)]
    assert move_reads[0].params["order"] == "id"
    for expected_field in [
        "id",
        "product_id",
        "product_uom_qty",
        "quantity",
        "state",
        "picked",
        "location_id",
        "location_dest_id",
    ]:
        assert expected_field in move_reads[0].params["fields"]

    line_reads = find_calls(client, "search_read", "stock.move.line")
    assert len(line_reads) == 1
    assert line_reads[0].params["domain"] == [("picking_id", "=", 55)]
    assert line_reads[0].params["order"] == "id"
    for expected_field in [
        "id",
        "product_id",
        "lot_id",
        "lot_name",
        "quantity",
        "picked",
        "location_id",
        "location_dest_id",
    ]:
        assert expected_field in line_reads[0].params["fields"]

    assert isinstance(result, TransferDetail)
    assert result.id == 55
    assert result.name == "WH/OUT/00002"
    assert result.state == "assigned"
    assert result.origin == "SO-2026-0051"
    assert result.partner == RecordRef(id=7, name="Sao Mai")
    assert result.picking_type == RecordRef(id=11, name="Deliveries")
    assert result.source_location == RecordRef(id=5, name="WH/Stock")
    assert result.destination_location == RecordRef(id=6, name="Customers")
    assert result.scheduled_date == "2026-12-28 08:00:00"
    assert result.date_done is None
    assert result.note == "<p>wait</p>"

    assert len(result.moves) == 1
    move = result.moves[0]
    assert move.id == 101
    assert move.product == RecordRef(id=4, name="[INK-HP-85A] Mực in HP 85A")
    assert move.product_uom_qty == 5
    assert move.quantity == 5
    assert move.state == "assigned"
    assert move.picked is True
    assert move.location == RecordRef(id=5, name="WH/Stock")
    assert move.location_dest == RecordRef(id=6, name="Customers")

    assert len(result.move_lines) == 2
    first_line = result.move_lines[0]
    assert first_line.id == 201
    assert first_line.product == RecordRef(id=4, name="[INK-HP-85A] Mực in HP 85A")
    assert first_line.lot == RecordRef(id=9, name="LOT-INK-2601")
    assert first_line.lot_name is None
    assert first_line.quantity == 2
    assert first_line.picked is True
    assert first_line.location == RecordRef(id=5, name="WH/Stock")
    assert first_line.location_dest == RecordRef(id=6, name="Customers")

    second_line = result.move_lines[1]
    assert second_line.id == 202
    assert second_line.lot is None
    assert second_line.lot_name == "LOT-NEW"
    assert second_line.quantity == 3
    assert second_line.picked is False

    missing_client = FakeOdooClient(make_handler(picking_present=False))
    missing_service = InventoryService(missing_client)
    with pytest.raises(OdooNotFoundError):
        await missing_service.get_transfer(55)

    degraded_client = FakeOdooClient(make_handler(include_picked=False))
    degraded_service = InventoryService(degraded_client)
    degraded = await degraded_service.get_transfer(55)

    degraded_move_reads = find_calls(degraded_client, "search_read", "stock.move")
    assert "picked" not in degraded_move_reads[0].params["fields"]
    assert degraded.moves[0].picked is False
