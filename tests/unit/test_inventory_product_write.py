from unittest.mock import AsyncMock

import pytest
from conftest import FakeOdooClient

from odoo_mcp.core.errors import OdooNotFoundError, OperationError
from odoo_mcp.domains.inventory.models import ProductDetail
from odoo_mcp.domains.inventory.service import InventoryService


def product_write_metadata():
    return {
        "id": {"type": "integer", "string": "ID", "readonly": True, "store": True},
        "name": {
            "type": "char",
            "string": "Name",
            "readonly": False,
            "store": True,
        },
        "type": {
            "type": "selection",
            "string": "Type",
            "readonly": False,
            "store": True,
            "selection": [["consu", "Consumable"], ["service", "Service"]],
        },
        "default_code": {
            "type": "char",
            "string": "Internal Reference",
            "readonly": False,
            "store": True,
        },
        "list_price": {
            "type": "float",
            "string": "Sales Price",
            "readonly": False,
            "store": True,
        },
        "x_warranty_months": {
            "type": "integer",
            "string": "Warranty Months",
            "readonly": False,
            "store": True,
        },
        "x_readonly": {
            "type": "char",
            "string": "Readonly",
            "readonly": True,
            "store": True,
        },
        "x_unstored": {
            "type": "char",
            "string": "Unstored",
            "readonly": False,
            "store": False,
        },
        "x_lines": {
            "type": "one2many",
            "string": "Lines",
            "relation": "x.line",
            "readonly": False,
            "store": True,
        },
        "x_partner": {
            "type": "many2one",
            "string": "Partner",
            "relation": "res.partner",
            "readonly": False,
            "store": True,
        },
        "x_tag": {
            "type": "selection",
            "string": "Tag",
            "readonly": False,
            "store": True,
            "selection": [["a", "A"], ["b", "B"]],
        },
        "x_flag": {
            "type": "boolean",
            "string": "Flag",
            "readonly": False,
            "store": True,
        },
        "x_note": {
            "type": "char",
            "string": "Note",
            "readonly": False,
            "store": True,
        },
    }


def find_calls(client, model, method):
    return [
        call for call in client.calls if call.model == model and call.method == method
    ]


def make_create_handler(metadata=None, uom_rows=None):
    def handler(call):
        if call.model == "ir.model.data" and call.method == "search_read":
            return [{"res_id": 1}] if uom_rows is None else uom_rows
        if call.method == "fields_get":
            return metadata if metadata is not None else {}
        if call.model == "product.template" and call.method == "create":
            return [11]
        if call.model == "product.template" and call.method == "read":
            return [{"product_variant_id": [21, "Laptop"]}]
        if call.model == "product.product" and call.method == "write":
            return True
        if call.model == "product.template" and call.method == "write":
            return True
        if call.model == "product.product" and call.method == "read":
            return [{"id": 21, "product_tmpl_id": [11, "Laptop"]}]
        raise AssertionError(f"unexpected call {call.model}.{call.method}")

    return handler


def make_service_with_sentinel(monkeypatch, handler):
    client = FakeOdooClient(handler)
    service = InventoryService(client)
    sentinel_detail = ProductDetail(id=21, name="Laptop")
    get_product_mock = AsyncMock(return_value=sentinel_detail)
    monkeypatch.setattr(service, "get_product", get_product_mock)
    return service, client, sentinel_detail, get_product_mock


async def test_create_product_untracked_creates_template_and_returns_detail(
    monkeypatch,
):
    service, client, sentinel_detail, get_product_mock = make_service_with_sentinel(
        monkeypatch, make_create_handler()
    )

    result = await service.create_product(name="Laptop")

    assert result is sentinel_detail
    get_product_mock.assert_awaited_once_with(21, extra_fields=None)

    uom_calls = find_calls(client, "ir.model.data", "search_read")
    assert len(uom_calls) == 1
    assert uom_calls[0].params == {
        "domain": [
            ("module", "=", "uom"),
            ("name", "=", "product_uom_unit"),
            ("model", "=", "uom.uom"),
        ],
        "fields": ["res_id"],
        "limit": 1,
    }

    create_calls = find_calls(client, "product.template", "create")
    assert len(create_calls) == 1
    assert create_calls[0].params == {
        "vals_list": [
            {
                "name": "Laptop",
                "type": "consu",
                "is_storable": True,
                "tracking": "none",
                "uom_id": 1,
                "list_price": 0.0,
            }
        ]
    }

    read_calls = find_calls(client, "product.template", "read")
    assert len(read_calls) == 1
    assert read_calls[0].ids == [11]
    assert read_calls[0].params == {"fields": ["product_variant_id"]}

    assert find_calls(client, "product.product", "write") == []


async def test_create_product_service_and_tracking_rules(monkeypatch):
    service, client, sentinel_detail, get_product_mock = make_service_with_sentinel(
        monkeypatch, make_create_handler()
    )

    result = await service.create_product(
        name="Consulting",
        product_type="service",
        is_storable=True,
        tracking="none",
        uom_id=2,
    )

    assert result is sentinel_detail
    create_calls = find_calls(client, "product.template", "create")
    assert len(create_calls) == 1
    assert create_calls[0].params == {
        "vals_list": [
            {
                "name": "Consulting",
                "type": "service",
                "is_storable": False,
                "tracking": "none",
                "uom_id": 2,
                "list_price": 0.0,
            }
        ]
    }

    service_tracking_service, service_tracking_client, _, _ = (
        make_service_with_sentinel(monkeypatch, make_create_handler())
    )
    with pytest.raises(OperationError):
        await service_tracking_service.create_product(
            name="Bad",
            product_type="service",
            tracking="lot",
        )
    assert find_calls(service_tracking_client, "product.template", "create") == []

    non_storable_service, non_storable_client, _, _ = make_service_with_sentinel(
        monkeypatch, make_create_handler()
    )
    with pytest.raises(OperationError, match="Tracking requires a storable product"):
        await non_storable_service.create_product(
            name="Bad",
            product_type="consu",
            is_storable=False,
            tracking="lot",
        )
    assert find_calls(non_storable_client, "product.template", "create") == []

    invalid_type_service, invalid_type_client, _, _ = make_service_with_sentinel(
        monkeypatch, make_create_handler()
    )
    with pytest.raises(OperationError):
        await invalid_type_service.create_product(
            name="Bad",
            product_type="combo",
        )
    assert find_calls(invalid_type_client, "product.template", "create") == []

    invalid_tracking_service, invalid_tracking_client, _, _ = (
        make_service_with_sentinel(monkeypatch, make_create_handler())
    )
    with pytest.raises(OperationError):
        await invalid_tracking_service.create_product(
            name="Bad",
            tracking="batch",
        )
    assert find_calls(invalid_tracking_client, "product.template", "create") == []


async def test_create_product_sku_uom_and_extra_values(monkeypatch):
    metadata = {
        "x_warranty_months": {
            "type": "integer",
            "string": "Warranty Months",
            "readonly": False,
            "store": True,
        }
    }
    service, client, sentinel_detail, get_product_mock = make_service_with_sentinel(
        monkeypatch, make_create_handler(metadata=metadata)
    )

    result = await service.create_product(
        name="Laptop",
        sku="LAP-9",
        uom_id=3,
        extra_values={"x_warranty_months": 24},
    )

    assert result is sentinel_detail
    assert find_calls(client, "ir.model.data", "search_read") == []

    fields_get_calls = find_calls(client, "product.product", "fields_get")
    assert len(fields_get_calls) == 1

    create_calls = find_calls(client, "product.template", "create")
    assert len(create_calls) == 1
    assert create_calls[0].params == {
        "vals_list": [
            {
                "name": "Laptop",
                "type": "consu",
                "is_storable": True,
                "tracking": "none",
                "uom_id": 3,
                "list_price": 0.0,
                "default_code": "LAP-9",
            }
        ]
    }

    variant_write_calls = find_calls(client, "product.product", "write")
    assert len(variant_write_calls) == 1
    assert variant_write_calls[0].ids == [21]
    assert variant_write_calls[0].params == {"vals": {"x_warranty_months": 24}}

    get_product_mock.assert_awaited_once_with(21, extra_fields=["x_warranty_months"])


async def test_create_product_extra_values_validation(monkeypatch):
    accepted_cases = [
        (
            {
                "x_warranty_months": 24,
                "x_partner": 5,
                "x_tag": "a",
                "x_flag": True,
                "x_note": "hi",
            },
            {
                "x_warranty_months": 24,
                "x_partner": 5,
                "x_tag": "a",
                "x_flag": True,
                "x_note": "hi",
            },
        ),
        ({"x_partner": None}, {"x_partner": False}),
    ]
    for extra_values, expected_vals in accepted_cases:
        service, client, sentinel_detail, get_product_mock = make_service_with_sentinel(
            monkeypatch,
            make_create_handler(metadata=product_write_metadata()),
        )

        result = await service.create_product(
            name="Laptop",
            uom_id=1,
            extra_values=extra_values,
        )

        assert result is sentinel_detail
        variant_write_calls = find_calls(client, "product.product", "write")
        assert len(variant_write_calls) == 1
        assert variant_write_calls[0].ids == [21]
        assert variant_write_calls[0].params == {"vals": expected_vals}
        get_product_mock.assert_awaited_once_with(21, extra_fields=list(expected_vals))

    invalid_cases = [
        {"type": "service"},
        {"name": "X"},
        {"nope": 1},
        {"x_readonly": "x"},
        {"x_unstored": "x"},
        {"x_lines": [1]},
        {"x_partner": "5"},
        {"x_partner": True},
        {"x_tag": "c"},
    ]
    for extra_values in invalid_cases:
        service, client, _, _ = make_service_with_sentinel(
            monkeypatch,
            make_create_handler(metadata=product_write_metadata()),
        )

        with pytest.raises(OperationError):
            await service.create_product(
                name="Laptop",
                uom_id=1,
                extra_values=extra_values,
            )

        assert find_calls(client, "product.template", "create") == []
        assert find_calls(client, "product.product", "write") == []


async def test_resolve_default_uom_missing(monkeypatch):
    service, client, _, _ = make_service_with_sentinel(
        monkeypatch, make_create_handler(uom_rows=[])
    )

    with pytest.raises(OperationError, match=r"uom\.product_uom_unit"):
        await service.create_product(name="Laptop")

    assert find_calls(client, "product.template", "create") == []


async def test_update_product_updates_template_and_variant(monkeypatch):
    service, client, sentinel_detail, get_product_mock = make_service_with_sentinel(
        monkeypatch,
        make_create_handler(metadata=product_write_metadata()),
    )

    result = await service.update_product(
        product_id=21,
        name="New",
        sku="SKU-2",
        list_price=12.5,
        description="<p>x</p>",
        extra_values={"x_warranty_months": 36},
    )

    assert result is sentinel_detail

    read_calls = find_calls(client, "product.product", "read")
    assert len(read_calls) == 1
    assert read_calls[0].ids == [21]
    assert read_calls[0].params == {"fields": ["id", "product_tmpl_id"]}

    template_write_calls = find_calls(client, "product.template", "write")
    assert len(template_write_calls) == 1
    assert template_write_calls[0].ids == [11]
    assert template_write_calls[0].params == {
        "vals": {
            "name": "New",
            "list_price": 12.5,
            "description": "<p>x</p>",
        }
    }

    variant_write_calls = find_calls(client, "product.product", "write")
    assert len(variant_write_calls) == 1
    assert variant_write_calls[0].ids == [21]
    assert variant_write_calls[0].params == {
        "vals": {"default_code": "SKU-2", "x_warranty_months": 36}
    }

    get_product_mock.assert_awaited_once_with(21, extra_fields=["x_warranty_months"])


async def test_update_product_partial_update(monkeypatch):
    sku_service, sku_client, sentinel_detail, sku_get_product_mock = (
        make_service_with_sentinel(
            monkeypatch,
            make_create_handler(metadata=product_write_metadata()),
        )
    )

    result = await sku_service.update_product(product_id=21, sku="ONLY")

    assert result is sentinel_detail
    sku_get_product_mock.assert_awaited_once_with(21, extra_fields=None)
    assert find_calls(sku_client, "product.template", "write") == []
    variant_write_calls = find_calls(sku_client, "product.product", "write")
    assert len(variant_write_calls) == 1
    assert variant_write_calls[0].ids == [21]
    assert variant_write_calls[0].params == {"vals": {"default_code": "ONLY"}}

    name_service, name_client, name_sentinel, name_get_product_mock = (
        make_service_with_sentinel(
            monkeypatch,
            make_create_handler(metadata=product_write_metadata()),
        )
    )

    result = await name_service.update_product(product_id=21, name="Only name")

    assert result is name_sentinel
    name_get_product_mock.assert_awaited_once_with(21, extra_fields=None)
    assert find_calls(name_client, "product.product", "write") == []
    template_write_calls = find_calls(name_client, "product.template", "write")
    assert len(template_write_calls) == 1
    assert template_write_calls[0].ids == [11]
    assert template_write_calls[0].params == {"vals": {"name": "Only name"}}

    def missing_handler(call):
        if call.model == "product.product" and call.method == "read":
            return []
        if call.method == "fields_get":
            return product_write_metadata()
        raise AssertionError(f"unexpected call {call.model}.{call.method}")

    missing_service, missing_client, _, _ = make_service_with_sentinel(
        monkeypatch, missing_handler
    )
    with pytest.raises(OdooNotFoundError):
        await missing_service.update_product(product_id=21, name="New")
    assert find_calls(missing_client, "product.template", "write") == []
    assert find_calls(missing_client, "product.product", "write") == []

    invalid_service, invalid_client, _, _ = make_service_with_sentinel(
        monkeypatch,
        make_create_handler(metadata=product_write_metadata()),
    )
    with pytest.raises(OperationError):
        await invalid_service.update_product(
            product_id=21,
            name="New",
            extra_values={"nope": 1},
        )
    assert find_calls(invalid_client, "product.template", "write") == []
    assert find_calls(invalid_client, "product.product", "write") == []
