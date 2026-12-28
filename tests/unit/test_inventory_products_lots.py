import pytest
from conftest import FakeOdooClient

from odoo_mcp.core.errors import OdooNotFoundError, OperationError
from odoo_mcp.core.schemas import RecordRef
from odoo_mcp.domains.inventory.models import LotSummary, ProductDetail, ProductSummary
from odoo_mcp.domains.inventory.service import InventoryService


def product_metadata(include_free_qty=True, include_extra=True):
    metadata = {
        "id": {"type": "integer", "string": "ID"},
        "name": {"type": "char", "string": "Name", "required": True, "store": True},
        "default_code": {"type": "char", "string": "Internal Reference"},
        "type": {"type": "selection", "string": "Type"},
        "is_storable": {"type": "boolean", "string": "Storable"},
        "tracking": {"type": "selection", "string": "Tracking"},
        "list_price": {"type": "float", "string": "Sales Price"},
        "qty_available": {"type": "float", "string": "On Hand"},
        "uom_id": {"type": "many2one", "string": "Unit", "relation": "uom.uom"},
        "description": {"type": "html", "string": "Description"},
        "barcode": {"type": "char", "string": "Barcode"},
        "active": {"type": "boolean", "string": "Active"},
    }
    if include_free_qty:
        metadata["free_qty"] = {"type": "float", "string": "Forecasted"}
    if include_extra:
        metadata["x_warranty_months"] = {
            "type": "integer",
            "string": "Warranty Months",
        }
        metadata["categ_id"] = {
            "type": "many2one",
            "string": "Category",
            "relation": "product.category",
        }
    return metadata


def find_calls(client, method):
    return [call for call in client.calls if call.method == method]


async def test_describe_model_caches_and_filters():
    metadata = {
        "name": {
            "type": "char",
            "string": "Name",
            "readonly": False,
            "required": True,
            "store": True,
        },
        "state": {
            "type": "selection",
            "string": "State",
            "selection": [["draft", "Draft"], ["done", "Done"]],
        },
        "x_warranty_months": {
            "type": "integer",
            "string": "Warranty Months",
            "readonly": False,
            "store": True,
        },
    }

    def handler(call):
        if call.method == "fields_get":
            return metadata
        raise AssertionError(f"unexpected method {call.method}")

    client = FakeOdooClient(handler)
    service = InventoryService(client)

    description = await service.describe_model("product.product")
    await service.describe_model("product.product")
    filtered = await service.describe_model("product.product", query="WARR")

    names = [field.name for field in description.fields]
    assert names == sorted(names)
    assert names == ["name", "state", "x_warranty_months"]
    state = next(field for field in description.fields if field.name == "state")
    assert state.selection == [("draft", "Draft"), ("done", "Done")]
    assert [field.name for field in filtered.fields] == ["x_warranty_months"]

    fields_get_calls = find_calls(client, "fields_get")
    assert len(fields_get_calls) == 1
    assert fields_get_calls[0].params["attributes"] == [
        "string",
        "type",
        "relation",
        "readonly",
        "required",
        "store",
        "selection",
    ]

    with pytest.raises(OperationError, match="not allowed"):
        await service.describe_model("res.partner")


async def test_search_products_filters_pagination_and_extra_fields():
    rows = [
        {
            "id": 1,
            "name": "Laptop",
            "default_code": "LAP-1",
            "type": "consu",
            "is_storable": True,
            "tracking": "serial",
            "list_price": 100.0,
            "qty_available": 3.0,
            "free_qty": 2.0,
            "uom_id": [1, "Units"],
            "x_warranty_months": 24,
            "categ_id": [3, "All"],
        },
        {
            "id": 2,
            "name": "Laptop Stand",
            "default_code": "LAP-2",
            "type": "consu",
            "is_storable": True,
            "tracking": "serial",
            "list_price": 50.0,
            "qty_available": 5.0,
            "free_qty": 4.0,
            "uom_id": [1, "Units"],
            "x_warranty_months": 12,
            "categ_id": [3, "All"],
        },
    ]

    def handler(call):
        if call.method == "fields_get":
            return product_metadata()
        if call.method == "search_count":
            return 25
        if call.method == "search_read":
            return rows
        raise AssertionError(f"unexpected method {call.method}")

    client = FakeOdooClient(handler)
    service = InventoryService(client)

    page = await service.search_products(
        query="Laptop",
        tracking="serial",
        include_archived=False,
        limit=2,
        offset=4,
        extra_fields=["x_warranty_months", "categ_id"],
    )

    expected_domain = [
        ("active", "=", True),
        "|",
        ("name", "ilike", "Laptop"),
        ("default_code", "ilike", "Laptop"),
        ("tracking", "=", "serial"),
    ]
    count_calls = find_calls(client, "search_count")
    read_calls = find_calls(client, "search_read")
    assert len(count_calls) == 1
    assert count_calls[0].params["domain"] == expected_domain
    assert len(read_calls) == 1
    assert read_calls[0].params["domain"] == expected_domain
    assert read_calls[0].params["limit"] == 2
    assert read_calls[0].params["offset"] == 4
    assert read_calls[0].params["order"] == "name, id"
    for core_field in [
        "id",
        "name",
        "default_code",
        "type",
        "is_storable",
        "tracking",
        "list_price",
        "qty_available",
        "free_qty",
        "uom_id",
        "x_warranty_months",
        "categ_id",
    ]:
        assert core_field in read_calls[0].params["fields"]

    assert page.total == 25
    assert page.limit == 2
    assert page.offset == 4
    assert len(page.items) == 2
    item = page.items[0]
    assert isinstance(item, ProductSummary)
    assert item.uom == RecordRef(id=1, name="Units")
    assert item.extra == {
        "x_warranty_months": 24,
        "categ_id": {"id": 3, "name": "All"},
    }


async def test_search_products_include_archived_omits_active_filter():
    def handler(call):
        if call.method == "fields_get":
            return product_metadata()
        if call.method == "search_count":
            return 0
        if call.method == "search_read":
            return []
        raise AssertionError(f"unexpected method {call.method}")

    client = FakeOdooClient(handler)
    service = InventoryService(client)

    page = await service.search_products(include_archived=True)

    assert page.items == []
    count_calls = find_calls(client, "search_count")
    read_calls = find_calls(client, "search_read")
    assert count_calls[0].params["domain"] == []
    assert read_calls[0].params["domain"] == []
    assert count_calls[0].context == {"active_test": False}
    assert read_calls[0].context == {"active_test": False}


async def test_search_products_rejects_unknown_extra_field():
    def handler(call):
        if call.method == "fields_get":
            return product_metadata()
        raise AssertionError(f"unexpected method {call.method}")

    client = FakeOdooClient(handler)
    service = InventoryService(client)

    with pytest.raises(OperationError, match="Unknown field 'nope'"):
        await service.search_products(extra_fields=["nope"])

    assert find_calls(client, "search_count") == []
    assert find_calls(client, "search_read") == []


async def test_search_products_missing_core_field_degrades():
    row = {
        "id": 1,
        "name": "Laptop",
        "default_code": "LAP-1",
        "type": "consu",
        "is_storable": True,
        "tracking": "serial",
        "list_price": 100.0,
        "qty_available": 3.0,
        "uom_id": [1, "Units"],
    }

    def handler(call):
        if call.method == "fields_get":
            return product_metadata(include_free_qty=False)
        if call.method == "search_count":
            return 1
        if call.method == "search_read":
            return [row]
        raise AssertionError(f"unexpected method {call.method}")

    client = FakeOdooClient(handler)
    service = InventoryService(client)

    page = await service.search_products()

    read_calls = find_calls(client, "search_read")
    assert "free_qty" not in read_calls[0].params["fields"]
    assert page.items[0].free_qty is None


async def test_get_product_returns_detail_and_extra():
    row = {
        "id": 21,
        "name": "Laptop",
        "default_code": "LAP-1",
        "type": "consu",
        "is_storable": True,
        "tracking": "serial",
        "list_price": 100.0,
        "qty_available": 3.0,
        "free_qty": 2.0,
        "uom_id": [1, "Units"],
        "description": "<p>d</p>",
        "barcode": "123",
        "active": True,
        "x_warranty_months": 24,
    }

    def handler(call):
        if call.method == "fields_get":
            return product_metadata()
        if call.method == "read":
            return [row]
        raise AssertionError(f"unexpected method {call.method}")

    client = FakeOdooClient(handler)
    service = InventoryService(client)

    result = await service.get_product(21, extra_fields=["x_warranty_months"])

    read_calls = find_calls(client, "read")
    assert len(read_calls) == 1
    assert read_calls[0].ids == [21]
    for expected_field in [
        "id",
        "name",
        "default_code",
        "type",
        "is_storable",
        "tracking",
        "list_price",
        "qty_available",
        "free_qty",
        "uom_id",
        "description",
        "barcode",
        "active",
        "x_warranty_months",
    ]:
        assert expected_field in read_calls[0].params["fields"]
    assert isinstance(result, ProductDetail)
    assert result.id == 21
    assert result.name == "Laptop"
    assert result.sku == "LAP-1"
    assert result.type == "consu"
    assert result.is_storable is True
    assert result.tracking == "serial"
    assert result.list_price == 100.0
    assert result.qty_available == 3.0
    assert result.free_qty == 2.0
    assert result.uom == RecordRef(id=1, name="Units")
    assert result.description == "<p>d</p>"
    assert result.barcode == "123"
    assert result.active is True
    assert result.extra == {"x_warranty_months": 24}

    def empty_handler(call):
        if call.method == "fields_get":
            return product_metadata()
        if call.method == "read":
            return []
        raise AssertionError(f"unexpected method {call.method}")

    missing_service = InventoryService(FakeOdooClient(empty_handler))
    with pytest.raises(OdooNotFoundError):
        await missing_service.get_product(21)


async def test_search_lots_filters_and_maps():
    metadata = {
        "id": {"type": "integer", "string": "ID"},
        "name": {"type": "char", "string": "Name"},
        "product_id": {
            "type": "many2one",
            "string": "Product",
            "relation": "product.product",
        },
        "product_qty": {"type": "float", "string": "Quantity"},
        "ref": {"type": "char", "string": "Reference"},
        "expiration_date": {"type": "datetime", "string": "Expiration Date"},
    }
    row = {
        "id": 9,
        "name": "LOT-INK-2601",
        "product_id": [4, "[INK-HP-85A] Mực in HP 85A"],
        "product_qty": 28.0,
        "ref": "HĐ-2026-0015",
        "expiration_date": "2028-06-30 00:00:00",
    }

    def handler(call):
        if call.method == "fields_get":
            return metadata
        if call.method == "search_count":
            return 1
        if call.method == "search_read":
            return [row]
        raise AssertionError(f"unexpected method {call.method}")

    client = FakeOdooClient(handler)
    service = InventoryService(client)

    page = await service.search_lots(
        product_id=4,
        query="INK",
        extra_fields=["expiration_date"],
    )

    expected_domain = [
        ("product_id", "=", 4),
        "|",
        ("name", "ilike", "INK"),
        ("ref", "ilike", "INK"),
    ]
    count_calls = find_calls(client, "search_count")
    read_calls = find_calls(client, "search_read")
    assert count_calls[0].params["domain"] == expected_domain
    assert read_calls[0].params["domain"] == expected_domain
    assert read_calls[0].params["order"] == "name, id"
    for expected_field in [
        "id",
        "name",
        "product_id",
        "product_qty",
        "ref",
        "expiration_date",
    ]:
        assert expected_field in read_calls[0].params["fields"]

    assert page.total == 1
    item = page.items[0]
    assert isinstance(item, LotSummary)
    assert item.id == 9
    assert item.name == "LOT-INK-2601"
    assert item.product == RecordRef(id=4, name="[INK-HP-85A] Mực in HP 85A")
    assert item.product_qty == 28.0
    assert item.ref == "HĐ-2026-0015"
    assert item.extra == {"expiration_date": "2028-06-30 00:00:00"}
